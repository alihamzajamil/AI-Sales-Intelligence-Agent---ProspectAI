import uuid
from datetime import date, datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, model_validator

from app.models.enums import Origin, TaskPriority, TaskStatus
from app.schemas.common import LongText, ShortText
from app.schemas.users import UserSummary

FollowUpSort = Literal["due_date", "-due_date", "created_at", "-created_at"]


class TaskLeadRef(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    company_name: str


class FollowUpRead(BaseModel):
    id: uuid.UUID
    title: str
    notes: str | None
    due_date: date
    priority: TaskPriority
    status: TaskStatus
    origin: Origin
    is_overdue: bool
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime
    created_by_id: uuid.UUID | None
    assignee: UserSummary | None
    lead: TaskLeadRef


class FollowUpCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lead_id: uuid.UUID
    title: ShortText
    due_date: date
    priority: TaskPriority = TaskPriority.MEDIUM
    notes: LongText | None = None
    # Defaults to the person creating the task.
    assignee_id: uuid.UUID | None = None


class FollowUpUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: ShortText | None = None
    due_date: date | None = None
    priority: TaskPriority | None = None
    status: TaskStatus | None = None
    notes: LongText | None = None
    assignee_id: uuid.UUID | None = None

    @model_validator(mode="after")
    def _validate_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        required = {"title", "due_date", "priority", "status"}
        cleared = sorted(f for f in self.model_fields_set & required if getattr(self, f) is None)
        if cleared:
            raise ValueError(f"fields cannot be null: {', '.join(cleared)}")
        return self
