"""Headline numbers and the recent-AI-activity feed for the dashboard.

Read access to CRM data is team-wide (see `access.py`), so these figures cover the whole
team, matching what the Leads, Outreach and Approval pages list.
"""

from datetime import date

from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    AgentRun,
    ApprovalRequest,
    Company,
    FollowUpTask,
    Lead,
    LeadScore,
    OutreachDraft,
)
from app.models.enums import (
    AgentRunStatus,
    ApprovalStatus,
    Qualification,
    ScoringMethod,
    TaskStatus,
)
from app.schemas.dashboard import (
    ActivityLeadRef,
    AIActivityItem,
    DashboardSummary,
    QualificationCounts,
)

_ACTIVE_RUN_STATUSES = (AgentRunStatus.QUEUED, AgentRunStatus.RUNNING)
# Rules-only scores are deterministic, so they are not "AI activity".
_AI_SCORING_METHODS = (ScoringMethod.AI, ScoringMethod.HYBRID)


def _lead_ref(lead: Lead, company_name: str) -> ActivityLeadRef:
    return ActivityLeadRef(
        id=lead.id, name=f"{lead.first_name} {lead.last_name}", company_name=company_name
    )


def _humanize(value: str) -> str:
    return value.replace("_", " ").capitalize()


class DashboardService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def summary(self, *, today: date, activity_limit: int = 10) -> DashboardSummary:
        leads = (
            await self._session.execute(
                select(
                    func.count(),
                    func.count(Lead.latest_score),
                    func.avg(Lead.latest_score),
                    func.count().filter(Lead.latest_qualification == Qualification.HIGH),
                    func.count().filter(Lead.latest_qualification == Qualification.MEDIUM),
                    func.count().filter(Lead.latest_qualification == Qualification.LOW),
                )
            )
        ).one()
        total, scored, average, high, medium, low = leads

        tasks = (
            await self._session.execute(
                select(
                    func.count(),
                    func.count().filter(FollowUpTask.due_date < today),
                ).where(FollowUpTask.status == TaskStatus.OPEN)
            )
        ).one()

        return DashboardSummary(
            total_leads=total,
            qualified_leads=high,
            scored_leads=scored,
            average_score=round(float(average), 1) if average is not None else None,
            qualification=QualificationCounts(
                high=high, medium=medium, low=low, unscored=total - scored
            ),
            outreach_drafts=await self._count(select(func.count()).select_from(OutreachDraft)),
            pending_approvals=await self._count(
                select(func.count()).where(
                    ApprovalRequest.status == ApprovalStatus.PENDING_APPROVAL
                )
            ),
            open_follow_ups=tasks[0],
            overdue_follow_ups=tasks[1],
            active_agent_runs=await self._count(
                select(func.count()).where(AgentRun.status.in_(_ACTIVE_RUN_STATUSES))
            ),
            recent_ai_activity=await self._recent_ai_activity(activity_limit),
        )

    async def _count(self, query: Select[int]) -> int:
        return (await self._session.scalar(query)) or 0

    async def _recent_ai_activity(self, limit: int) -> list[AIActivityItem]:
        """Merge the newest items of each AI-produced kind into one feed.

        Each source is limited separately and the merge is trimmed afterwards, which keeps
        every query on its own `created_at` index instead of a cross-table UNION.
        """
        items: list[AIActivityItem] = []

        runs = await self._session.scalars(
            select(AgentRun).order_by(AgentRun.created_at.desc()).limit(limit)
        )
        items += [
            AIActivityItem(
                kind="agent_run",
                id=run.id,
                title=run.objective,
                status=run.status.value,
                lead=None,
                agent_run_id=run.id,
                created_at=run.created_at,
            )
            for run in runs
        ]

        scores = await self._session.execute(
            select(LeadScore, Lead, Company.name)
            .join(Lead, Lead.id == LeadScore.lead_id)
            .join(Company, Company.id == Lead.company_id)
            .where(LeadScore.method.in_(_AI_SCORING_METHODS))
            .order_by(LeadScore.created_at.desc())
            .limit(limit)
        )
        items += [
            AIActivityItem(
                kind="lead_score",
                id=score.id,
                title=f"{_humanize(score.method.value)} score {score.score}",
                status=score.qualification.value,
                lead=_lead_ref(lead, company_name),
                agent_run_id=None,
                created_at=score.created_at,
            )
            for score, lead, company_name in scores
        ]

        drafts = await self._session.execute(
            select(OutreachDraft, Lead, Company.name)
            .join(Lead, Lead.id == OutreachDraft.lead_id)
            .join(Company, Company.id == Lead.company_id)
            .order_by(OutreachDraft.created_at.desc())
            .limit(limit)
        )
        items += [
            AIActivityItem(
                kind="outreach_draft",
                id=draft.id,
                title=draft.subject,
                status=draft.status.value,
                lead=_lead_ref(lead, company_name),
                agent_run_id=draft.agent_run_id,
                created_at=draft.created_at,
            )
            for draft, lead, company_name in drafts
        ]

        # Only agent proposals: approvals a person requested are not AI output.
        proposals = await self._session.execute(
            select(ApprovalRequest, Lead, Company.name)
            .outerjoin(Lead, Lead.id == ApprovalRequest.lead_id)
            .outerjoin(Company, Company.id == Lead.company_id)
            .where(ApprovalRequest.agent_run_id.is_not(None))
            .order_by(ApprovalRequest.created_at.desc())
            .limit(limit)
        )
        items += [
            AIActivityItem(
                kind="approval_request",
                id=proposal.id,
                title=_humanize(proposal.action_type.value),
                status=proposal.status.value,
                lead=_lead_ref(lead, company_name) if lead is not None else None,
                agent_run_id=proposal.agent_run_id,
                created_at=proposal.created_at,
            )
            for proposal, lead, company_name in proposals
        ]

        items.sort(key=lambda item: item.created_at, reverse=True)
        return items[:limit]
