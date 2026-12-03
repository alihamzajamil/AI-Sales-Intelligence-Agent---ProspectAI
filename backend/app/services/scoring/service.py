import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.errors import (
    LLMNotConfiguredError,
    LLMOutputError,
    LLMRequestRejectedError,
    LLMUnavailableError,
)
from app.ai.guard import scan_fields
from app.ai.structured import LLMUsage, StructuredLLM
from app.core.errors import ConflictError, NotFoundError
from app.models import Lead, LeadScore, ScoringProfile, User
from app.models.enums import AIStatus, ScoringMethod
from app.repositories.companies import CompanyRepository
from app.repositories.leads import LeadRepository
from app.repositories.scoring import ScoringRepository
from app.schemas.scoring import BulkScoreRequest, BulkScoreResult, LeadScoreRead, ScoringConfig
from app.services.access import ensure_manager
from app.services.scoring.ai_assessment import (
    PROMPT_VERSION,
    HolisticScore,
    LeadAssessment,
    assessment_instructions,
    holistic_instructions,
    untrusted_fields,
)
from app.services.scoring.engine import AIOutcome, ScoreResult, score_holistic, score_lead
from app.services.scoring.facts import LeadFacts, facts_from_records

logger = structlog.get_logger(__name__)

# Provider-side failures degrade a hybrid score to rules-only (clearly labelled). Budget
# refusals are deliberately absent: a user over their AI quota gets a 429, not a quietly
# different kind of score.
_AI_FAILURES = (LLMNotConfiguredError, LLMUnavailableError, LLMRequestRejectedError, LLMOutputError)


@dataclass(frozen=True)
class Evaluation:
    result: ScoreResult
    usage: LLMUsage | None = None
    model: str | None = None


async def evaluate_facts(
    llm: StructuredLLM,
    facts: LeadFacts,
    product_description: str,
    config: ScoringConfig,
    method: ScoringMethod,
    *,
    user_id: uuid.UUID | None,
) -> Evaluation:
    """Score one lead's facts with any method. No database access, so the evaluation
    suite runs exactly the production scorer on its dataset."""
    fields = untrusted_fields(facts)
    # The injection scan is deterministic, so records are flagged even when no AI runs.
    flagged = scan_fields(fields).suspicious

    if method == ScoringMethod.RULES:
        ai = AIOutcome(status=AIStatus.NOT_USED, guard_flagged=flagged)
        return Evaluation(score_lead(facts, config, method=method, ai=ai))

    if method == ScoringMethod.AI:
        holistic = await llm.generate(
            task="lead_scoring.holistic",
            instructions=holistic_instructions(product_description, config),
            schema=HolisticScore,
            untrusted=fields,
            user_id=user_id,
        )
        return Evaluation(
            score_holistic(holistic.value, config, guard_flagged=flagged),
            usage=holistic.usage,
            model=holistic.model,
        )

    try:
        assessment = await llm.generate(
            task="lead_scoring.assessment",
            instructions=assessment_instructions(product_description, config),
            schema=LeadAssessment,
            untrusted=fields,
            user_id=user_id,
        )
    except _AI_FAILURES as exc:
        logger.warning("scoring_ai_fallback", error=exc.code)
        ai = AIOutcome(status=AIStatus.UNAVAILABLE, error=exc.code, guard_flagged=flagged)
        return Evaluation(score_lead(facts, config, method=method, ai=ai))

    ai = AIOutcome(
        status=AIStatus.OK,
        assessment=assessment.value,
        guard_flagged=flagged or assessment.guard.suspicious,
    )
    return Evaluation(
        score_lead(facts, config, method=method, ai=ai),
        usage=assessment.usage,
        model=assessment.model,
    )


class ScoringService:
    def __init__(self, session: AsyncSession, llm: StructuredLLM) -> None:
        self._session = session
        self._llm = llm
        self._scores = ScoringRepository(session)
        self._leads = LeadRepository(session)
        self._companies = CompanyRepository(session)

    async def score_lead(
        self,
        actor: User,
        lead_id: uuid.UUID,
        method: ScoringMethod,
        *,
        agent_run_id: uuid.UUID | None = None,
    ) -> LeadScoreRead:
        profile, config = await self._active_profile()
        lead = await self._leads.get(lead_id, for_update=True)
        if lead is None:
            raise NotFoundError("Lead not found.")
        company = await self._companies.get_with_insights(lead.company_id)
        assert company is not None  # guaranteed by the foreign key
        facts = facts_from_records(lead, company, company.insights)

        evaluation = await self.evaluate(facts, profile, config, method, user_id=actor.id)
        row = self._record(lead, profile, config, evaluation, actor_id=actor.id)
        row.agent_run_id = agent_run_id
        await self._session.commit()
        return LeadScoreRead.model_validate(row)

    async def evaluate(
        self,
        facts: LeadFacts,
        profile: ScoringProfile,
        config: ScoringConfig,
        method: ScoringMethod,
        *,
        user_id: uuid.UUID | None,
    ) -> Evaluation:
        """Score facts without persisting anything."""
        return await evaluate_facts(
            self._llm, facts, profile.product_description, config, method, user_id=user_id
        )

    async def bulk_score(self, actor: User, request: BulkScoreRequest) -> BulkScoreResult:
        """Rules-only scoring of many leads in one transaction."""
        ensure_manager(actor, "bulk score leads")
        profile, config = await self._active_profile()
        leads = await self._scores.leads_for_bulk(
            request.lead_ids, only_unscored=request.only_unscored
        )
        if request.lead_ids is not None and len(leads) != len(set(request.lead_ids)):
            raise NotFoundError("Some leads were not found.")
        for lead in leads:
            facts = facts_from_records(lead, lead.company)
            evaluation = await self.evaluate(
                facts, profile, config, ScoringMethod.RULES, user_id=actor.id
            )
            self._record(lead, profile, config, evaluation, actor_id=actor.id)
        await self._session.commit()
        return BulkScoreResult(
            scored=len(leads), method=ScoringMethod.RULES, profile_version=profile.version
        )

    async def history(self, lead_id: uuid.UUID, limit: int) -> list[LeadScoreRead]:
        if await self._leads.get(lead_id) is None:
            raise NotFoundError("Lead not found.")
        return [LeadScoreRead.model_validate(s) for s in await self._scores.history(lead_id, limit)]

    async def _active_profile(self) -> tuple[ScoringProfile, ScoringConfig]:
        profile = await self._scores.active_profile()
        if profile is None:
            raise ConflictError("No scoring profile is active. Activate one in Settings first.")
        return profile, ScoringConfig.model_validate(profile.config)

    def _record(
        self,
        lead: Lead,
        profile: ScoringProfile,
        config: ScoringConfig,
        evaluation: Evaluation,
        *,
        actor_id: uuid.UUID | None,
    ) -> LeadScore:
        result, usage = evaluation.result, evaluation.usage
        row = LeadScore(
            id=uuid.uuid4(),
            lead_id=lead.id,
            profile_id=profile.id,
            profile_version=profile.version,
            # The full definition used, so this score stays explainable after edits.
            profile_snapshot={
                "name": profile.name,
                "product_description": profile.product_description,
                "config": config.model_dump(mode="json"),
            },
            method=result.method,
            score=result.score,
            qualification=result.qualification,
            data_coverage=result.coverage,
            breakdown=[c.model_dump(mode="json") for c in result.breakdown],
            reasoning=result.reasoning,
            positive_signals=result.positive_signals,
            negative_signals=result.negative_signals,
            missing_information=result.missing_information,
            recommended_action=result.recommended_action,
            ai_status=result.ai_status,
            ai_error=result.ai_error,
            model=evaluation.model,
            prompt_version=PROMPT_VERSION if usage else None,
            input_tokens=usage.input_tokens if usage else None,
            output_tokens=usage.output_tokens if usage else None,
            cost_usd=usage.cost_usd if usage else None,
            latency_ms=usage.latency_ms if usage else None,
            created_by_id=actor_id,
            # The moment this score was computed. The column default (Postgres now()) is the
            # transaction start, which would give every score in a bulk run the same time
            # and make "newest first" ambiguous.
            created_at=datetime.now(UTC),
        )
        self._scores.add(row)
        lead.latest_score = result.score
        lead.latest_qualification = result.qualification
        return row
