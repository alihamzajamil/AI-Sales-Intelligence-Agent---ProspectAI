import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class QualificationCounts(BaseModel):
    high: int
    medium: int
    low: int
    unscored: int


class ActivityLeadRef(BaseModel):
    id: uuid.UUID
    name: str
    company_name: str


ActivityKind = Literal["agent_run", "lead_score", "outreach_draft", "approval_request"]


class AIActivityItem(BaseModel):
    """One AI-produced event, in a shape the dashboard feed can render uniformly."""

    kind: ActivityKind
    id: uuid.UUID
    title: str
    status: str
    lead: ActivityLeadRef | None
    agent_run_id: uuid.UUID | None
    created_at: datetime


class DashboardSummary(BaseModel):
    total_leads: int
    # Leads whose latest score qualifies them as a high fit for the active profile.
    qualified_leads: int
    scored_leads: int
    # None until at least one lead has been scored, rather than a misleading 0.
    average_score: float | None
    qualification: QualificationCounts
    outreach_drafts: int
    pending_approvals: int
    open_follow_ups: int
    overdue_follow_ups: int
    active_agent_runs: int
    recent_ai_activity: list[AIActivityItem]
