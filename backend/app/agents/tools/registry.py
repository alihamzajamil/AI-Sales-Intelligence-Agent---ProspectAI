"""The agent's tools: validated inputs, controlled service calls, no direct database access.

Every tool goes through the application's services as the user who started the run, so
the agent can never do more than that user could. Tools that would change CRM data only
*propose* the change as an approval request; a person decides whether it happens.
"""

import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.agents.context import RunContext
from app.core.errors import NotFoundError
from app.models.enums import EmailTone, EmailType, LeadStage, ScoringMethod, Seniority, TaskPriority
from app.repositories.companies import CompanyRepository
from app.repositories.leads import LeadFilters, LeadRepository
from app.repositories.outreach import OutreachRepository
from app.schemas.approvals import (
    ApproveOutreachDraftPayload,
    CreateFollowUpPayload,
    UpdateLeadStatusPayload,
)
from app.schemas.common import PageParams
from app.schemas.outreach import GenerateDraftRequest
from app.services.approvals.service import ApprovalService
from app.services.companies import CompanyService
from app.services.outreach.service import OutreachService
from app.services.scoring.service import ScoringService

_Term = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
_Reason = Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=600)]


class _Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


# --- inputs ---


class SearchLeadsInput(_Input):
    query: Annotated[str, StringConstraints(max_length=200)] | None = None
    industries: Annotated[list[_Term], Field(max_length=10)] = []
    countries: Annotated[list[_Term], Field(max_length=10)] = []
    seniorities: Annotated[list[Seniority], Field(max_length=6)] = []
    stages: Annotated[list[LeadStage], Field(max_length=7)] = [
        LeadStage.NEW,
        LeadStage.QUALIFIED,
        LeadStage.CONTACTED,
    ]
    company_ids: Annotated[list[uuid.UUID], Field(max_length=10)] = []
    min_employees: Annotated[int, Field(ge=0)] | None = None
    max_employees: Annotated[int, Field(ge=0)] | None = None
    min_score: Annotated[int, Field(ge=0, le=100)] | None = None
    limit: Annotated[int, Field(ge=1, le=25)] = 15


class LeadIdInput(_Input):
    lead_id: uuid.UUID


class SearchCompaniesInput(_Input):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=200)]
    limit: Annotated[int, Field(ge=1, le=10)] = 5


class CompanyIdInput(_Input):
    company_id: uuid.UUID


class ScoreLeadInput(_Input):
    lead_id: uuid.UUID
    method: Literal[ScoringMethod.HYBRID, ScoringMethod.RULES] = ScoringMethod.HYBRID


class NoInput(_Input):
    pass


class GenerateOutreachInput(_Input):
    lead_id: uuid.UUID
    email_type: EmailType = EmailType.COLD_OUTREACH
    tone: EmailTone = EmailTone.PROFESSIONAL
    reason: _Reason


class CreateFollowUpInput(_Input):
    lead_id: uuid.UUID
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=200)]
    due_in_days: Annotated[int, Field(ge=0, le=60)] = 3
    priority: TaskPriority = TaskPriority.MEDIUM
    reason: _Reason


class UpdateLeadStatusInput(_Input):
    lead_id: uuid.UUID
    to_stage: LeadStage
    reason: _Reason


# --- registry ---


@dataclass
class ToolResult:
    data: dict[str, Any]
    # AI usage that happened inside the tool (scoring, outreach), for the run's budget.
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))


Handler = Callable[[RunContext, Any], Awaitable[ToolResult]]


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[_Input]
    handler: Handler
    # Proposes a CRM change (as an approval request) rather than only reading.
    proposes_changes: bool = False
    # Worst-case model calls the tool makes, checked against the run budget beforehand.
    llm_calls: int = 0


async def _search_leads(ctx: RunContext, args: SearchLeadsInput) -> ToolResult:
    filters = LeadFilters(
        q=args.query,
        stages=list(args.stages),
        industries=list(args.industries),
        countries=list(args.countries),
        seniorities=list(args.seniorities),
        company_ids=list(args.company_ids),
        min_employees=args.min_employees,
        max_employees=args.max_employees,
        min_score=args.min_score,
    )
    leads, total = await LeadRepository(ctx.session).search(
        filters, "-latest_score", PageParams(page=1, page_size=args.limit)
    )
    return ToolResult(
        {
            "total_matches": total,
            "leads": [
                {
                    "lead_id": str(lead.id),
                    "name": f"{lead.first_name} {lead.last_name}",
                    "job_title": lead.job_title,
                    "seniority": lead.seniority.value,
                    "company_id": str(lead.company_id),
                    "company": lead.company.name,
                    "industry": lead.company.industry,
                    "employee_count": lead.company.employee_count,
                    "country": lead.company.country,
                    "stage": lead.stage.value,
                    "latest_score": lead.latest_score,
                    "owner_id": str(lead.owner_id) if lead.owner_id else None,
                }
                for lead in leads
            ],
        }
    )


async def _get_lead_details(ctx: RunContext, args: LeadIdInput) -> ToolResult:
    lead = await LeadRepository(ctx.session).get_with_relations(args.lead_id)
    if lead is None:
        raise NotFoundError("Lead not found.")
    company = await CompanyRepository(ctx.session).get_with_insights(lead.company_id)
    assert company is not None
    return ToolResult(
        {
            "lead_id": str(lead.id),
            "name": f"{lead.first_name} {lead.last_name}",
            "job_title": lead.job_title,
            "seniority": lead.seniority.value,
            "department": lead.department,
            "stage": lead.stage.value,
            "notes": lead.notes,
            "latest_score": lead.latest_score,
            "latest_qualification": (
                lead.latest_qualification.value if lead.latest_qualification else None
            ),
            "owner_id": str(lead.owner_id) if lead.owner_id else None,
            "company": {
                "company_id": str(company.id),
                "name": company.name,
                "industry": company.industry,
                "employee_count": company.employee_count,
                "employee_range": company.employee_range,
                "revenue_range": company.revenue_range,
                "country": company.country,
                "description": company.description,
                "products_services": company.products_services,
                "known_challenges": [
                    i.content for i in company.insights if i.provenance.value == "dataset"
                ],
            },
        }
    )


async def _search_companies(ctx: RunContext, args: SearchCompaniesInput) -> ToolResult:
    result = await CompanyService(ctx.session).semantic_search(
        args.query, args.limit, ctx.embeddings
    )
    return ToolResult(
        {
            "mode": result.mode,
            "companies": [
                {
                    "company_id": str(c.id),
                    "name": c.name,
                    "industry": c.industry,
                    "country": c.country,
                    "similarity": c.similarity,
                }
                for c in result.items
            ],
        }
    )


async def _retrieve_company_information(ctx: RunContext, args: CompanyIdInput) -> ToolResult:
    detail = await CompanyService(ctx.session).get_detail(args.company_id)
    return ToolResult(
        {
            "company_id": str(detail.id),
            "name": detail.name,
            "industry": detail.industry,
            "employee_range": detail.employee_range,
            "revenue_range": detail.revenue_range,
            "country": detail.country,
            "description": detail.description,
            "products_services": detail.products_services,
            "target_segments": detail.target_segments,
            # Kept apart so the agent can't present inferences as facts.
            "dataset_facts": [i.content for i in detail.dataset_insights],
            "ai_inferences": [i.content for i in detail.ai_generated_insights],
        }
    )


async def _score_lead(ctx: RunContext, args: ScoreLeadInput) -> ToolResult:
    score = await ScoringService(ctx.session, ctx.structured_llm).score_lead(
        ctx.actor, args.lead_id, args.method, agent_run_id=ctx.run.id
    )
    used_ai = score.model is not None
    return ToolResult(
        {
            "lead_id": str(args.lead_id),
            "score": score.score,
            "qualification": score.qualification.value,
            "ai_status": score.ai_status.value,
            "ai_error": score.ai_error,
            "data_coverage": score.data_coverage,
            "reasoning": score.reasoning,
            "positive_signals": score.positive_signals[:4],
            "negative_signals": score.negative_signals[:4],
            "recommended_action": score.recommended_action,
        },
        llm_calls=1 if used_ai else 0,
        input_tokens=score.input_tokens or 0,
        output_tokens=score.output_tokens or 0,
        cost_usd=score.cost_usd or Decimal(0),
    )


async def _get_sales_playbook(ctx: RunContext, args: NoInput) -> ToolResult:
    playbook = await OutreachRepository(ctx.session).default_playbook()
    if playbook is None:
        raise NotFoundError("No default sales playbook is configured.")
    return ToolResult(
        {
            "product_name": playbook.product_name,
            "product_description": playbook.product_description,
            "value_propositions": playbook.value_propositions,
            "target_personas": playbook.target_personas,
        }
    )


async def _generate_outreach(ctx: RunContext, args: GenerateOutreachInput) -> ToolResult:
    draft = await OutreachService(
        ctx.session, ctx.structured_llm, grounding_retries=ctx.settings.outreach_grounding_retries
    ).generate(
        ctx.actor,
        GenerateDraftRequest(lead_id=args.lead_id, email_type=args.email_type, tone=args.tone),
        agent_run_id=ctx.run.id,
    )
    report = draft.grounding_report or {}
    grounded = report.get("grounded") is True and report.get("personalized") is True
    attempts = report.get("attempts")
    warnings = report.get("warnings")
    proposal = await ApprovalService(ctx.session).propose(
        ApproveOutreachDraftPayload(draft_id=draft.id),
        explanation=f"{args.reason} Grounding check: {'passed' if grounded else 'see warnings'}.",
        agent_run_id=ctx.run.id,
    )
    return ToolResult(
        {
            "draft_id": str(draft.id),
            "approval_id": str(proposal.id),
            "subject": draft.subject,
            "grounded_and_personalized": grounded,
            "warnings": warnings[:3] if isinstance(warnings, list) else [],
        },
        llm_calls=attempts if isinstance(attempts, int) else 1,
        input_tokens=draft.input_tokens or 0,
        output_tokens=draft.output_tokens or 0,
        cost_usd=draft.cost_usd or Decimal(0),
    )


async def _create_follow_up(ctx: RunContext, args: CreateFollowUpInput) -> ToolResult:
    proposal = await ApprovalService(ctx.session).propose(
        CreateFollowUpPayload(
            lead_id=args.lead_id,
            title=args.title,
            due_date=datetime.now(UTC).date() + timedelta(days=args.due_in_days),
            priority=args.priority,
        ),
        explanation=args.reason,
        agent_run_id=ctx.run.id,
    )
    return ToolResult({"approval_id": str(proposal.id), "status": proposal.status.value})


async def _update_lead_status(ctx: RunContext, args: UpdateLeadStatusInput) -> ToolResult:
    lead = await LeadRepository(ctx.session).get(args.lead_id)
    if lead is None:
        raise NotFoundError("Lead not found.")
    proposal = await ApprovalService(ctx.session).propose(
        UpdateLeadStatusPayload(lead_id=lead.id, to_stage=args.to_stage, expected_stage=lead.stage),
        explanation=args.reason,
        agent_run_id=ctx.run.id,
    )
    return ToolResult({"approval_id": str(proposal.id), "status": proposal.status.value})


TOOLS: dict[str, ToolSpec] = {
    spec.name: spec
    for spec in (
        ToolSpec(
            name="search_leads",
            description="Search CRM leads by firmographic filters and keywords.",
            input_model=SearchLeadsInput,
            handler=_search_leads,
        ),
        ToolSpec(
            name="get_lead_details",
            description="Full record of one lead and its company's dataset facts.",
            input_model=LeadIdInput,
            handler=_get_lead_details,
        ),
        ToolSpec(
            name="search_companies",
            description="Find companies by meaning (semantic) or keywords.",
            input_model=SearchCompaniesInput,
            handler=_search_companies,
        ),
        ToolSpec(
            name="retrieve_company_information",
            description="A company's profile, with dataset facts and AI inferences kept apart.",
            input_model=CompanyIdInput,
            handler=_retrieve_company_information,
        ),
        ToolSpec(
            name="score_lead",
            description="Score a lead with the active scoring profile.",
            input_model=ScoreLeadInput,
            handler=_score_lead,
            llm_calls=2,
        ),
        ToolSpec(
            name="get_sales_playbook",
            description="The default sales playbook.",
            input_model=NoInput,
            handler=_get_sales_playbook,
        ),
        ToolSpec(
            name="generate_outreach",
            description="Draft a personalised email; it awaits human approval.",
            input_model=GenerateOutreachInput,
            handler=_generate_outreach,
            proposes_changes=True,
            llm_calls=4,
        ),
        ToolSpec(
            name="create_follow_up",
            description="Propose a follow-up task; it awaits human approval.",
            input_model=CreateFollowUpInput,
            handler=_create_follow_up,
            proposes_changes=True,
        ),
        ToolSpec(
            name="update_lead_status",
            description="Propose a pipeline stage change; it awaits human approval.",
            input_model=UpdateLeadStatusInput,
            handler=_update_lead_status,
            proposes_changes=True,
        ),
    )
}
