import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.guard import UntrustedField, scan_fields
from app.ai.structured import LLMUsage, StructuredLLM
from app.core.errors import ConflictError, NotFoundError, UnprocessableError
from app.models import Company, Lead, OutreachDraft, SalesPlaybook, User
from app.models.enums import ActorType, DraftStatus, EmailTone, EmailType
from app.repositories.companies import CompanyRepository
from app.repositories.leads import LeadRepository
from app.repositories.outreach import DraftFilters, OutreachRepository
from app.schemas.common import Page, PageParams
from app.schemas.outreach import (
    DraftLeadRef,
    DraftRead,
    FactUsed,
    GenerateDraftRequest,
    RegenerateDraftRequest,
    UpdateDraftRequest,
)
from app.services.access import ensure_can_modify_lead
from app.services.audit import AuditService
from app.services.outreach.grounding import FactClaim, GroundingReport, check_grounding
from app.services.outreach.prompts import (
    PROMPT_VERSION,
    DraftOutput,
    generation_instructions,
    outreach_fields,
    trusted_context,
)
from app.services.scoring.facts import facts_from_records

logger = structlog.get_logger(__name__)


@dataclass(frozen=True)
class _Generated:
    output: DraftOutput
    report: GroundingReport
    usage: LLMUsage
    model: str
    attempts: int
    flagged: bool


def _merge(total: LLMUsage, extra: LLMUsage) -> None:
    total.calls += extra.calls
    total.input_tokens += extra.input_tokens
    total.output_tokens += extra.output_tokens
    total.latency_ms += extra.latency_ms
    total.cost_usd += extra.cost_usd


def to_read(draft: OutreachDraft) -> DraftRead:
    lead = draft.lead
    return DraftRead(
        id=draft.id,
        lead=DraftLeadRef(
            id=lead.id,
            first_name=lead.first_name,
            last_name=lead.last_name,
            email=lead.email,
            job_title=lead.job_title,
            company_name=lead.company.name,
        ),
        email_type=draft.email_type,
        tone=draft.tone,
        subject=draft.subject,
        body=draft.body,
        personalization_facts=[FactUsed.model_validate(f) for f in draft.personalization_facts],
        grounding_report=draft.grounding_report,
        rationale=draft.rationale,
        product_notes=draft.product_notes,
        status=draft.status,
        version=draft.version,
        parent_id=draft.parent_id,
        is_user_edited=draft.is_user_edited,
        model=draft.model,
        input_tokens=draft.input_tokens,
        output_tokens=draft.output_tokens,
        cost_usd=draft.cost_usd,
        created_by_id=draft.created_by_id,
        agent_run_id=draft.agent_run_id,
        approved_by_id=draft.approved_by_id,
        approved_at=draft.approved_at,
        created_at=draft.created_at,
        updated_at=draft.updated_at,
    )


def _snapshot(draft: OutreachDraft) -> dict[str, Any]:
    return {
        "subject": draft.subject,
        "body": draft.body,
        "status": draft.status,
        "email_type": draft.email_type,
        "tone": draft.tone,
        "version": draft.version,
    }


class OutreachService:
    def __init__(
        self, session: AsyncSession, llm: StructuredLLM, *, grounding_retries: int
    ) -> None:
        self._session = session
        self._llm = llm
        self._grounding_retries = grounding_retries
        self._drafts = OutreachRepository(session)
        self._leads = LeadRepository(session)
        self._companies = CompanyRepository(session)
        self._audit = AuditService(session)

    # --- reads ---

    async def search(self, filters: DraftFilters, sort: str, page: PageParams) -> Page[DraftRead]:
        drafts, total = await self._drafts.search(filters, sort, page)
        return Page(
            items=[to_read(d) for d in drafts],
            total=total,
            page=page.page,
            page_size=page.page_size,
        )

    async def get(self, draft_id: uuid.UUID) -> DraftRead:
        draft = await self._drafts.get_with_lead(draft_id)
        if draft is None:
            raise NotFoundError("Draft not found.")
        return to_read(draft)

    # --- generation ---

    async def generate(
        self, actor: User, request: GenerateDraftRequest, *, agent_run_id: uuid.UUID | None = None
    ) -> DraftRead:
        """Generate a draft. Drafts written for an agent run start as pending_approval and
        can only be approved through the approval center."""
        lead = await self._lead_for_writing(actor, request.lead_id)
        draft = await self._create_draft(
            actor,
            lead,
            email_type=request.email_type,
            tone=request.tone,
            product_notes=request.product_notes,
            parent=None,
            agent_run_id=agent_run_id,
        )
        return await self.get(draft.id)

    async def regenerate(
        self, actor: User, draft_id: uuid.UUID, request: RegenerateDraftRequest
    ) -> DraftRead:
        parent = await self._drafts.get(draft_id)
        if parent is None:
            raise NotFoundError("Draft not found.")
        lead = await self._lead_for_writing(actor, parent.lead_id)
        notes = (
            request.product_notes
            if "product_notes" in request.model_fields_set
            else parent.product_notes
        )
        draft = await self._create_draft(
            actor,
            lead,
            email_type=request.email_type or parent.email_type,
            tone=request.tone or parent.tone,
            product_notes=notes,
            parent=parent,
        )
        return await self.get(draft.id)

    async def _create_draft(
        self,
        actor: User,
        lead: Lead,
        *,
        email_type: EmailType,
        tone: EmailTone,
        product_notes: str | None,
        parent: OutreachDraft | None,
        agent_run_id: uuid.UUID | None = None,
    ) -> OutreachDraft:
        playbook = await self._drafts.default_playbook()
        if playbook is None:
            raise ConflictError("No default sales playbook is configured.")
        company = await self._companies.get_with_insights(lead.company_id)
        assert company is not None  # guaranteed by the foreign key

        generated = await self._generate(
            actor,
            lead,
            company,
            playbook,
            email_type=email_type,
            tone=tone,
            product_notes=product_notes,
        )
        draft = OutreachDraft(
            id=uuid.uuid4(),
            lead_id=lead.id,
            email_type=email_type,
            tone=tone,
            subject=generated.output.subject,
            body=generated.output.body,
            personalization_facts=[f.model_dump() for f in generated.output.personalization_facts],
            grounding_report=self._report_json(
                generated.report, generated.attempts, generated.flagged
            ),
            rationale=generated.output.rationale,
            product_notes=product_notes,
            status=DraftStatus.PENDING_APPROVAL if agent_run_id else DraftStatus.DRAFT,
            agent_run_id=agent_run_id,
            version=await self._drafts.latest_version_for_lead(lead.id) + 1,
            parent_id=parent.id if parent else None,
            model=generated.model,
            prompt_version=PROMPT_VERSION,
            input_tokens=generated.usage.input_tokens,
            output_tokens=generated.usage.output_tokens,
            cost_usd=generated.usage.cost_usd,
            created_by_id=actor.id,
            # Wall-clock time rather than the transaction start (Postgres now()), so drafts
            # created in one transaction still list in the order they were written.
            created_at=datetime.now(UTC),
        )
        self._drafts.add(draft)
        await self._session.flush()
        self._record(actor, "outreach_draft.created", draft, before=None)
        await self._session.commit()
        return draft

    async def _generate(
        self,
        actor: User,
        lead: Lead,
        company: Company,
        playbook: SalesPlaybook,
        *,
        email_type: EmailType,
        tone: EmailTone,
        product_notes: str | None,
    ) -> _Generated:
        """Generate, check grounding, and retry with the problems spelled out if needed.

        AI failures propagate: there is no fallback email, because a template pretending
        to be personalised is exactly what this feature exists to avoid.
        """
        fields = self._fields(lead, company, product_notes)
        sources = {f.source: f.content for f in fields}
        usage = LLMUsage()
        feedback: list[str] | None = None
        attempts = 1 + self._grounding_retries

        for attempt in range(1, attempts + 1):
            result = await self._llm.generate(
                task="outreach.generate",
                instructions=generation_instructions(
                    playbook=playbook,
                    email_type=email_type,
                    tone=tone,
                    sender_name=actor.full_name,
                    qualification=lead.latest_qualification.value
                    if lead.latest_qualification
                    else None,
                    feedback=feedback,
                ),
                schema=DraftOutput,
                untrusted=fields,
                user_id=actor.id,
            )
            _merge(usage, result.usage)
            report = self._check(result.value, sources, playbook, lead, company)
            flagged = result.guard.suspicious or result.value.contains_embedded_instructions
            if report.grounded and report.personalized:
                break
            feedback = report.problems()
            logger.info("outreach_grounding_retry", attempt=attempt, problems=len(feedback))

        return _Generated(result.value, report, usage, result.model, attempt, flagged)

    # --- editing and decisions ---

    async def update(
        self, actor: User, draft_id: uuid.UUID, request: UpdateDraftRequest
    ) -> DraftRead:
        draft = await self._draft_for_writing(actor, draft_id)
        if draft.status == DraftStatus.PENDING_APPROVAL:
            raise ConflictError("This draft is awaiting approval; approve or reject it first.")
        before = _snapshot(draft)
        for name in request.model_fields_set:
            setattr(draft, name, getattr(request, name))
        draft.is_user_edited = True
        # An approval covers specific wording; changed wording needs approving again.
        if draft.status == DraftStatus.APPROVED:
            draft.status = DraftStatus.DRAFT
            draft.approved_by_id = None
            draft.approved_at = None
        draft.grounding_report = await self._recheck(draft)
        self._record(actor, "outreach_draft.updated", draft, before=before)
        await self._session.commit()
        return await self.get(draft.id)

    async def approve(self, actor: User, draft_id: uuid.UUID) -> DraftRead:
        draft = await self._draft_for_writing(actor, draft_id)
        if draft.status != DraftStatus.DRAFT:
            # Agent-proposed drafts go through the approval center instead.
            raise ConflictError(f"Only drafts can be approved; this one is {draft.status.value}.")
        before = _snapshot(draft)
        draft.status = DraftStatus.APPROVED
        draft.approved_by_id = actor.id
        draft.approved_at = datetime.now(UTC)
        self._record(actor, "outreach_draft.approved", draft, before=before)
        await self._session.commit()
        return await self.get(draft.id)

    async def delete(self, actor: User, draft_id: uuid.UUID) -> None:
        draft = await self._draft_for_writing(actor, draft_id)
        self._record(actor, "outreach_draft.deleted", draft, before=_snapshot(draft), deleted=True)
        await self._drafts.delete(draft)
        await self._session.commit()

    # --- helpers ---

    async def _lead_for_writing(self, actor: User, lead_id: uuid.UUID) -> Lead:
        lead = await self._leads.get(lead_id)
        if lead is None:
            raise UnprocessableError("Lead not found.", details={"field": "lead_id"})
        ensure_can_modify_lead(actor, lead)
        return lead

    async def _draft_for_writing(self, actor: User, draft_id: uuid.UUID) -> OutreachDraft:
        draft = await self._drafts.get(draft_id, for_update=True)
        if draft is None:
            raise NotFoundError("Draft not found.")
        lead = await self._leads.get(draft.lead_id)
        assert lead is not None
        ensure_can_modify_lead(actor, lead)
        return draft

    @staticmethod
    def _fields(lead: Lead, company: Company, product_notes: str | None) -> list[UntrustedField]:
        facts = facts_from_records(lead, company, company.insights)
        return outreach_fields(
            facts, first_name=lead.first_name, last_name=lead.last_name, product_notes=product_notes
        )

    @staticmethod
    def _check(
        output: DraftOutput,
        sources: dict[str, str],
        playbook: SalesPlaybook,
        lead: Lead,
        company: Company,
    ) -> GroundingReport:
        return check_grounding(
            subject=output.subject,
            body=output.body,
            claims=[FactClaim(fact=f.fact, source=f.source) for f in output.personalization_facts],
            sources=sources,
            trusted_context=trusted_context(playbook),
            identity_terms=[lead.first_name, lead.last_name, company.name],
        )

    async def _recheck(self, draft: OutreachDraft) -> dict[str, Any]:
        """Re-run grounding against the current record after a manual edit."""
        lead = await self._leads.get(draft.lead_id)
        playbook = await self._drafts.default_playbook()
        assert lead is not None
        company = await self._companies.get_with_insights(lead.company_id)
        assert company is not None
        fields = self._fields(lead, company, draft.product_notes)
        report = check_grounding(
            subject=draft.subject,
            body=draft.body,
            claims=[
                FactClaim(fact=f["fact"], source=f["source"]) for f in draft.personalization_facts
            ],
            sources={f.source: f.content for f in fields},
            trusted_context=trusted_context(playbook) if playbook else "",
            identity_terms=[lead.first_name, lead.last_name, company.name],
        )
        previous = draft.grounding_report or {}
        return self._report_json(
            report,
            previous.get("attempts", 0),
            bool(previous.get("untrusted_content_flagged")) or scan_fields(fields).suspicious,
        )

    @staticmethod
    def _report_json(report: GroundingReport, attempts: int, flagged: bool) -> dict[str, Any]:
        return {**report.model_dump(), "attempts": attempts, "untrusted_content_flagged": flagged}

    def _record(
        self,
        actor: User,
        action: str,
        draft: OutreachDraft,
        *,
        before: dict[str, Any] | None,
        deleted: bool = False,
    ) -> None:
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action=action,
            entity_type="outreach_draft",
            entity_id=draft.id,
            before=before,
            after=None if deleted else _snapshot(draft),
        )
