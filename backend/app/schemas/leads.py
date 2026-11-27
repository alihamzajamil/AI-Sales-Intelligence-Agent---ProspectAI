import uuid
from datetime import datetime
from typing import Annotated, Literal, Self

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, model_validator

from app.models.enums import LeadSource, LeadStage, Qualification, Seniority, StageChangeSource
from app.schemas.common import LinkedInUrl, LongText, NameText, NormalizedEmail, ShortText
from app.schemas.companies import CompanyRead, CompanySummary
from app.schemas.users import UserSummary

LeadSort = Literal[
    "created_at",
    "-created_at",
    "updated_at",
    "-updated_at",
    "latest_score",
    "-latest_score",
    "last_name",
    "-last_name",
    "company",
    "-company",
]


class _LeadFields(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    first_name: str
    last_name: str
    job_title: str
    seniority: Seniority
    department: str | None
    email: str
    stage: LeadStage
    source: LeadSource
    latest_score: int | None
    latest_qualification: Qualification | None
    last_contacted_at: datetime | None
    created_at: datetime
    updated_at: datetime
    owner: UserSummary | None


class LeadListItem(_LeadFields):
    company: CompanySummary


class StageEventRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_stage: LeadStage | None
    to_stage: LeadStage
    source: StageChangeSource
    changed_by_id: uuid.UUID | None
    created_at: datetime


class LeadDetail(_LeadFields):
    linkedin_url: str | None
    notes: str | None
    company: CompanyRead
    stage_history: list[StageEventRead]


class LeadCreate(BaseModel):
    first_name: NameText
    last_name: NameText
    job_title: ShortText
    email: NormalizedEmail
    company_id: uuid.UUID
    # Inferred from the job title when omitted.
    seniority: Seniority | None = None
    department: ShortText | None = None
    linkedin_url: LinkedInUrl | None = None
    stage: LeadStage = LeadStage.NEW
    source: LeadSource = LeadSource.MANUAL
    owner_id: uuid.UUID | None = None
    notes: LongText | None = None


_NON_NULLABLE_LEAD_FIELDS = frozenset(
    {"first_name", "last_name", "job_title", "email", "company_id", "seniority", "source"}
)


class LeadUpdate(BaseModel):
    """Partial update. Stage is changed through its own endpoint so every move is
    recorded in the pipeline history; unknown fields (including `stage`) are rejected
    rather than silently ignored."""

    model_config = ConfigDict(extra="forbid")

    first_name: NameText | None = None
    last_name: NameText | None = None
    job_title: ShortText | None = None
    email: NormalizedEmail | None = None
    company_id: uuid.UUID | None = None
    seniority: Seniority | None = None
    department: ShortText | None = None
    linkedin_url: LinkedInUrl | None = None
    source: LeadSource | None = None
    owner_id: uuid.UUID | None = None
    notes: LongText | None = None

    @model_validator(mode="after")
    def _validate_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        cleared = sorted(
            f for f in self.model_fields_set & _NON_NULLABLE_LEAD_FIELDS if getattr(self, f) is None
        )
        if cleared:
            raise ValueError(f"fields cannot be null: {', '.join(cleared)}")
        return self


class StageChange(BaseModel):
    stage: LeadStage


def _unique_ids(ids: list[uuid.UUID]) -> list[uuid.UUID]:
    if len(set(ids)) != len(ids):
        raise ValueError("lead_ids must not contain duplicates")
    return ids


# 500 keeps a single bulk transaction (and its row locks) short.
LeadIdList = Annotated[
    list[uuid.UUID], Field(min_length=1, max_length=500), AfterValidator(_unique_ids)
]


class BulkStageUpdate(BaseModel):
    action: Literal["update_stage"]
    lead_ids: LeadIdList
    stage: LeadStage


class BulkAssignOwner(BaseModel):
    action: Literal["assign_owner"]
    lead_ids: LeadIdList
    # None unassigns the leads.
    owner_id: uuid.UUID | None


class BulkDelete(BaseModel):
    action: Literal["delete"]
    lead_ids: LeadIdList


BulkLeadAction = Annotated[
    BulkStageUpdate | BulkAssignOwner | BulkDelete, Field(discriminator="action")
]


class BulkResult(BaseModel):
    action: str
    affected: int
