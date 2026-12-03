"""Outreach suite: generate drafts for qualified leads and measure their quality.

Two kinds of measurement, reported separately:
- deterministic checks (the production grounding check): groundedness, personalisation,
  invented figures, placeholders, length;
- an LLM judge scoring personalisation relevance, factual consistency, completeness and
  tone consistency on a 1-5 rubric. The judge is a model too, typically the same one that
  wrote the drafts, so its scores can be biased in the drafts' favour; the deterministic
  checks are the more trustworthy half of this suite.
"""

import asyncio
import json
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints

from app.ai.guard import UntrustedField
from app.ai.structured import StructuredLLM
from app.core.errors import AppError
from app.models import SalesPlaybook
from app.models.enums import EmailTone, EmailType
from app.services.outreach.grounding import FactClaim, check_grounding
from app.services.outreach.prompts import (
    DraftOutput,
    generation_instructions,
    outreach_fields,
    trusted_context,
)
from evaluation.dataset import EvalDataset, EvalItem, to_facts
from evaluation.metrics import mean

_Score = Annotated[int, Field(ge=1, le=5)]
TONES = (EmailTone.PROFESSIONAL, EmailTone.FRIENDLY, EmailTone.CONCISE, EmailTone.CONSULTATIVE)


class JudgeScores(BaseModel):
    personalization_relevance: _Score
    factual_consistency: _Score
    completeness: _Score
    tone_consistency: _Score
    issues: Annotated[
        list[Annotated[str, StringConstraints(max_length=300)]], Field(max_length=5)
    ] = []


JUDGE_RUBRIC = """\
Rate this sales email against the lead data it was written from, 1 (poor) to 5 (excellent):
- personalization_relevance: does it use facts specific to this lead's situation that
  matter for the product, rather than name/company/title alone?
- factual_consistency: is every claim about the lead or company supported by the data?
  Any invented fact caps this at 2.
- completeness: is it a finished email with a clear purpose, one clear ask and a sign-off?
- tone_consistency: does it match the requested tone ({tone}) throughout?
List concrete issues, if any."""


@dataclass
class DraftOutcome:
    item_id: str
    tone: str
    grounded: bool | None = None
    personalized: bool | None = None
    unverified_figures: int = 0
    placeholders: int = 0
    word_count: int = 0
    judge: dict[str, Any] | None = None
    error: str | None = None
    cost_usd: Decimal = Decimal(0)
    tokens: int = 0


@dataclass
class OutreachResult:
    status: Literal["completed", "not_run"]
    reason: str | None = None
    drafts: list[DraftOutcome] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=dict)


async def _evaluate_draft(
    item: EvalItem,
    tone: EmailTone,
    llm: StructuredLLM,
    playbook: SalesPlaybook,
    gate: asyncio.Semaphore,
) -> DraftOutcome:
    outcome = DraftOutcome(item_id=item.id, tone=tone.value)
    fields = outreach_fields(
        to_facts(item),
        first_name=item.lead.first_name,
        last_name=item.lead.last_name,
        product_notes=None,
    )
    async with gate:
        try:
            draft = await llm.generate(
                task="eval.outreach",
                instructions=generation_instructions(
                    playbook=playbook,
                    email_type=EmailType.COLD_OUTREACH,
                    tone=tone,
                    sender_name="Sam Ortiz",
                    qualification="high",
                ),
                schema=DraftOutput,
                untrusted=fields,
            )
            email = draft.value
            report = check_grounding(
                subject=email.subject,
                body=email.body,
                claims=[
                    FactClaim(fact=f.fact, source=f.source) for f in email.personalization_facts
                ],
                sources={f.source: f.content for f in fields},
                trusted_context=trusted_context(playbook),
                identity_terms=[item.lead.first_name, item.lead.last_name, item.company.name],
            )
            judged = await llm.generate(
                task="eval.outreach_judge",
                instructions=JUDGE_RUBRIC.format(tone=tone.value),
                schema=JudgeScores,
                untrusted=[
                    *fields,
                    UntrustedField(
                        "draft.email", json.dumps({"subject": email.subject, "body": email.body})
                    ),
                ],
            )
        except AppError as exc:
            outcome.error = exc.code
            return outcome
    outcome.grounded = report.grounded
    outcome.personalized = report.personalized
    outcome.unverified_figures = len(report.unverified_figures)
    outcome.placeholders = len(report.placeholders)
    outcome.word_count = report.word_count
    outcome.judge = judged.value.model_dump()
    outcome.cost_usd = draft.usage.cost_usd + judged.usage.cost_usd
    outcome.tokens = (
        draft.usage.input_tokens
        + draft.usage.output_tokens
        + judged.usage.input_tokens
        + judged.usage.output_tokens
    )
    return outcome


def _rate(values: list[bool]) -> float | None:
    return sum(values) / len(values) if values else None


async def run_outreach_suite(
    dataset: EvalDataset,
    *,
    llm: StructuredLLM,
    playbook: SalesPlaybook,
    sample: int,
    concurrency: int = 4,
) -> OutreachResult:
    if not llm.configured:
        return OutreachResult("not_run", reason="No AI provider configured (LLM_API_KEY).")
    targets = [i for i in dataset.items if i.label.qualified][:sample]
    gate = asyncio.Semaphore(concurrency)
    drafts = list(
        await asyncio.gather(
            *(
                _evaluate_draft(item, TONES[n % len(TONES)], llm, playbook, gate)
                for n, item in enumerate(targets)
            )
        )
    )
    ok = [d for d in drafts if d.error is None]
    judged = [d.judge for d in ok if d.judge]
    return OutreachResult(
        "completed",
        drafts=drafts,
        metrics={
            "drafts": len(drafts),
            "failed": len(drafts) - len(ok),
            "deterministic": {
                "grounded_rate": _rate([bool(d.grounded) for d in ok]),
                "personalized_rate": _rate([bool(d.personalized) for d in ok]),
                "drafts_with_unverified_figures": sum(1 for d in ok if d.unverified_figures),
                "drafts_with_placeholders": sum(1 for d in ok if d.placeholders),
                "mean_word_count": mean([d.word_count for d in ok]),
            },
            "llm_judge": {
                key: mean([float(j[key]) for j in judged])
                for key in (
                    "personalization_relevance",
                    "factual_consistency",
                    "completeness",
                    "tone_consistency",
                )
            },
            "total_cost_usd": str(sum((d.cost_usd for d in drafts), Decimal(0))),
            "total_tokens": sum(d.tokens for d in drafts),
        },
    )
