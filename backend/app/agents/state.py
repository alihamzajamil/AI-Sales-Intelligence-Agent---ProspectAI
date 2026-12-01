"""Agent state and the structured decisions the LLM makes inside it.

State values are plain JSON so the Postgres checkpointer can persist them after every
step, which is what lets a crashed run resume where it stopped.
"""

import operator
from typing import Annotated, Any, Literal, TypedDict

from pydantic import BaseModel, Field, StringConstraints

from app.models.enums import EmailType, LeadStage, Seniority

_Term = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
_Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]


class AgentState(TypedDict, total=False):
    run_id: str
    objective: str
    target_profile: dict[str, Any]
    candidates: list[dict[str, Any]]
    search_rounds: int
    enriched: list[dict[str, Any]]
    scores: dict[str, dict[str, Any]]
    recommendations: list[dict[str, Any]]
    # Appended to by several steps, so they accumulate instead of overwriting.
    proposal_ids: Annotated[list[str], operator.add]
    draft_ids: Annotated[list[str], operator.add]
    errors: Annotated[list[dict[str, Any]], operator.add]
    notes: Annotated[list[str], operator.add]
    summary: dict[str, Any]


class TargetProfile(BaseModel):
    """The research objective, interpreted into search criteria."""

    interpretation: _Text
    industries: Annotated[list[_Term], Field(max_length=10)] = []
    countries: Annotated[list[_Term], Field(max_length=10)] = []
    min_employees: Annotated[int, Field(ge=0)] | None = None
    max_employees: Annotated[int, Field(ge=0)] | None = None
    seniorities: Annotated[list[Seniority], Field(max_length=6)] = []
    title_keywords: Annotated[list[_Term], Field(max_length=10)] = []
    stages: Annotated[list[LeadStage], Field(min_length=1, max_length=7)] = [
        LeadStage.NEW,
        LeadStage.QUALIFIED,
    ]
    # Free-text description for semantic company search, if the objective is about a
    # kind of company rather than (or as well as) firmographic filters.
    semantic_query: Annotated[str, StringConstraints(max_length=200)] | None = None
    max_prospects: Annotated[int, Field(ge=1, le=10)] = 5
    include_outreach: bool = True
    email_type: EmailType = EmailType.COLD_OUTREACH


class PlannedToolCall(BaseModel):
    tool: Annotated[str, StringConstraints(max_length=60)]
    arguments: dict[str, Any] = {}


class RefinePlan(BaseModel):
    rationale: _Text
    tool_calls: Annotated[list[PlannedToolCall], Field(max_length=2)]


NextAction = Literal["outreach", "follow_up", "qualify", "nurture", "skip"]


class Recommendation(BaseModel):
    lead_id: Annotated[str, StringConstraints(max_length=40)]
    rationale: _Text
    next_action: NextAction
    follow_up_title: Annotated[str, StringConstraints(max_length=200)] | None = None
    follow_up_due_in_days: Annotated[int, Field(ge=0, le=60)] | None = None


class RecommendationSet(BaseModel):
    recommendations: Annotated[list[Recommendation], Field(max_length=10)]
    contains_embedded_instructions: bool


class RunSummary(BaseModel):
    summary: Annotated[str, StringConstraints(min_length=1, max_length=1500)]
    key_findings: Annotated[list[_Text], Field(max_length=8)] = []
    caveats: Annotated[list[_Text], Field(max_length=6)] = []
