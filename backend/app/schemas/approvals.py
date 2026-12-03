"""Approval requests: typed payloads for each proposable action, and the API shapes."""

import uuid
from datetime import date, datetime
from typing import Annotated, Any, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, TypeAdapter

from app.models.enums import (
    ActorType,
    ApprovalActionType,
    ApprovalStatus,
    LeadStage,
    TaskPriority,
)
from app.schemas.common import LongText, ShortText


class _Payload(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UpdateLeadStatusPayload(_Payload):
    action_type: Literal[ApprovalActionType.UPDATE_LEAD_STATUS] = (
        ApprovalActionType.UPDATE_LEAD_STATUS
    )
    lead_id: uuid.UUID
    to_stage: LeadStage
    # The stage the proposer saw. If the lead has moved since, executing would overwrite a
    # newer human decision, so the action fails instead.
    expected_stage: LeadStage


class CreateFollowUpPayload(_Payload):
    action_type: Literal[ApprovalActionType.CREATE_FOLLOW_UP] = ApprovalActionType.CREATE_FOLLOW_UP
    lead_id: uuid.UUID
    title: ShortText
    due_date: date
    priority: TaskPriority = TaskPriority.MEDIUM
    notes: LongText | None = None
    # None assigns the task to whoever approves it.
    assignee_id: uuid.UUID | None = None


class AssignLeadPayload(_Payload):
    action_type: Literal[ApprovalActionType.ASSIGN_LEAD] = ApprovalActionType.ASSIGN_LEAD
    lead_id: uuid.UUID
    owner_id: uuid.UUID | None
    expected_owner_id: uuid.UUID | None


class ApproveOutreachDraftPayload(_Payload):
    action_type: Literal[ApprovalActionType.APPROVE_OUTREACH_DRAFT] = (
        ApprovalActionType.APPROVE_OUTREACH_DRAFT
    )
    draft_id: uuid.UUID


class QualifyItem(_Payload):
    lead_id: uuid.UUID
    score: int = Field(ge=0, le=100)
    reason: ShortText


def _unique_leads(items: list[QualifyItem]) -> list[QualifyItem]:
    if len({i.lead_id for i in items}) != len(items):
        raise ValueError("each lead may appear only once")
    return items


class BulkQualifyPayload(_Payload):
    action_type: Literal[ApprovalActionType.BULK_QUALIFY] = ApprovalActionType.BULK_QUALIFY
    items: Annotated[
        list[QualifyItem], Field(min_length=1, max_length=200), AfterValidator(_unique_leads)
    ]
    # Only leads still in this stage are moved; the rest are reported as skipped.
    from_stage: LeadStage = LeadStage.NEW
    to_stage: LeadStage = LeadStage.QUALIFIED


ActionPayload = Annotated[
    UpdateLeadStatusPayload
    | CreateFollowUpPayload
    | AssignLeadPayload
    | ApproveOutreachDraftPayload
    | BulkQualifyPayload,
    Field(discriminator="action_type"),
]
PAYLOAD_ADAPTER: TypeAdapter[ActionPayload] = TypeAdapter(ActionPayload)


def parse_payload(action_type: ApprovalActionType, payload: dict[str, Any]) -> ActionPayload:
    return PAYLOAD_ADAPTER.validate_python({**payload, "action_type": action_type})


# --- API ---

ApprovalSort = Literal["created_at", "-created_at"]


class ApprovalLeadRef(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    company_name: str
    stage: LeadStage


class AuditEntry(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    action: str
    actor_type: ActorType
    actor_id: uuid.UUID | None
    after: dict[str, Any] | None
    request_id: str | None
    created_at: datetime


class ApprovalRead(BaseModel):
    id: uuid.UUID
    action_type: ApprovalActionType
    status: ApprovalStatus
    payload: dict[str, Any]
    explanation: str
    lead: ApprovalLeadRef | None
    requested_by_user_id: uuid.UUID | None
    agent_run_id: uuid.UUID | None
    decided_by_id: uuid.UUID | None
    decided_at: datetime | None
    decision_note: str | None
    executed_at: datetime | None
    execution_result: dict[str, Any] | None
    # Whether the current user may approve or reject it (for the UI's buttons).
    can_decide: bool
    created_at: datetime
    updated_at: datetime


class ApprovalDetail(ApprovalRead):
    history: list[AuditEntry]
    # For bulk qualification, the leads named in the payload (looked up when read, so
    # names stay current). Leads deleted since the proposal are simply absent.
    item_leads: list[ApprovalLeadRef] = []


class DecisionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: Annotated[str, Field(max_length=1000)] | None = None


class BulkQualifyProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    min_score: int = Field(default=70, ge=0, le=100)
    limit: int = Field(default=50, ge=1, le=200)


class AuditLogRead(AuditEntry):
    id: uuid.UUID
    entity_type: str
    entity_id: uuid.UUID | None
    before: dict[str, Any] | None
