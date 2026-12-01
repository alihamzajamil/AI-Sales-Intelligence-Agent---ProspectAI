import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, StringConstraints, model_validator

from app.models.enums import DraftStatus, EmailTone, EmailType
from app.schemas.common import NoControlCharacters

ProductNotes = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=2000), NoControlCharacters
]
Subject = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=3, max_length=150), NoControlCharacters
]
Body = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=20, max_length=5000),
    NoControlCharacters,
]

DraftSort = Literal["created_at", "-created_at"]


class GenerateDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lead_id: uuid.UUID
    email_type: EmailType = EmailType.COLD_OUTREACH
    tone: EmailTone = EmailTone.PROFESSIONAL
    # Extra context from the salesperson, e.g. "mention our new NetSuite connector".
    product_notes: ProductNotes | None = None


class RegenerateDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    # Each defaults to the value used for the draft being regenerated.
    email_type: EmailType | None = None
    tone: EmailTone | None = None
    product_notes: ProductNotes | None = None


class UpdateDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subject: Subject | None = None
    body: Body | None = None

    @model_validator(mode="after")
    def _validate_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        cleared = sorted(f for f in self.model_fields_set if getattr(self, f) is None)
        if cleared:
            raise ValueError(f"fields cannot be null: {', '.join(cleared)}")
        return self


class DraftLeadRef(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    email: str
    job_title: str
    company_name: str


class FactUsed(BaseModel):
    fact: str
    source: str
    how_used: str


class DraftRead(BaseModel):
    id: uuid.UUID
    lead: DraftLeadRef
    email_type: EmailType
    tone: EmailTone
    subject: str
    body: str
    personalization_facts: list[FactUsed]
    # See app.services.outreach.grounding.GroundingReport for the shape.
    grounding_report: dict[str, object] | None
    rationale: str | None
    product_notes: str | None
    status: DraftStatus
    version: int
    parent_id: uuid.UUID | None
    is_user_edited: bool
    model: str | None
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: Decimal | None
    created_by_id: uuid.UUID | None
    agent_run_id: uuid.UUID | None
    approved_by_id: uuid.UUID | None
    approved_at: datetime | None
    created_at: datetime
    updated_at: datetime
