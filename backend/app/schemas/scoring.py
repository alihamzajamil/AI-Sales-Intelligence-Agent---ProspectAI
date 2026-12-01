import uuid
from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import AIStatus, Qualification, ScoringMethod, Seniority
from app.schemas.common import LongText, ShortText

CriterionName = Literal[
    "industry_fit",
    "company_size",
    "title_relevance",
    "purchasing_power",
    "geography",
    "business_need",
    "product_fit",
]
RULE_CRITERIA: tuple[CriterionName, ...] = (
    "industry_fit",
    "company_size",
    "title_relevance",
    "purchasing_power",
    "geography",
)
AI_CRITERIA: tuple[CriterionName, ...] = ("business_need", "product_fit")

Weight = Annotated[int, Field(ge=0, le=100)]
TermList = Annotated[list[ShortText], Field(max_length=50)]


class EmployeeTarget(BaseModel):
    min: int = Field(ge=1)
    max: int = Field(ge=1)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.min > self.max:
            raise ValueError("employee_range.min must not exceed employee_range.max")
        return self


class CriterionWeights(BaseModel):
    industry_fit: Weight
    company_size: Weight
    title_relevance: Weight
    purchasing_power: Weight
    # Optional so profiles written before geography existed remain valid.
    geography: Weight = 0
    business_need: Weight
    product_fit: Weight

    @model_validator(mode="after")
    def _something_counts(self) -> Self:
        if sum(self.model_dump().values()) == 0:
            raise ValueError("at least one criterion must have a weight above zero")
        return self


class Thresholds(BaseModel):
    high: int = Field(ge=1, le=100)
    medium: int = Field(ge=0, le=99)

    @model_validator(mode="after")
    def _ordered(self) -> Self:
        if self.medium >= self.high:
            raise ValueError("thresholds.medium must be lower than thresholds.high")
        return self


class ScoringConfig(BaseModel):
    """The editable definition of a good lead. Stored as JSON on `scoring_profiles` and
    snapshotted onto every score, so historic scores stay explainable after edits."""

    model_config = ConfigDict(extra="forbid")

    target_industries: Annotated[list[ShortText], Field(min_length=1, max_length=50)]
    adjacent_industries: TermList = []
    employee_range: EmployeeTarget
    # Empty means "any country": geography is then not evaluated at all.
    target_countries: TermList = []
    target_departments: TermList = []
    target_title_keywords: TermList = []
    target_seniorities: Annotated[list[Seniority], Field(min_length=1)]
    weights: CriterionWeights
    thresholds: Thresholds

    @model_validator(mode="after")
    def _titles_can_match(self) -> Self:
        if not self.target_departments and not self.target_title_keywords:
            raise ValueError("give target_departments or target_title_keywords (or both)")
        return self


# --- profiles API ---


class ScoringProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    version: int
    is_active: bool
    product_description: str
    config: ScoringConfig
    created_at: datetime
    updated_at: datetime


class ScoringProfileCreate(BaseModel):
    name: ShortText
    product_description: Annotated[LongText, Field(min_length=20)]
    config: ScoringConfig


class ScoringProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: ShortText | None = None
    product_description: Annotated[LongText, Field(min_length=20)] | None = None
    config: ScoringConfig | None = None

    @model_validator(mode="after")
    def _validate_changes(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        cleared = sorted(f for f in self.model_fields_set if getattr(self, f) is None)
        if cleared:
            raise ValueError(f"fields cannot be null: {', '.join(cleared)}")
        return self


# --- score results ---

CriterionStatus = Literal["scored", "missing_data", "not_applicable", "ai_unavailable"]


class CriterionResult(BaseModel):
    criterion: CriterionName
    source: Literal["rules", "ai"]
    status: CriterionStatus
    # 0..1 when scored; None otherwise.
    value: float | None
    weight: int
    # Points this criterion added to the final 0-100 score.
    contribution: float
    rationale: str
    evidence: list[str] = []


class LeadScoreRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    lead_id: uuid.UUID
    method: ScoringMethod
    score: int
    qualification: Qualification
    data_coverage: float | None
    breakdown: list[CriterionResult]
    reasoning: str
    positive_signals: list[str]
    negative_signals: list[str]
    missing_information: list[str]
    recommended_action: str
    ai_status: AIStatus
    ai_error: str | None
    model: str | None
    profile_id: uuid.UUID | None
    profile_version: int
    input_tokens: int | None
    output_tokens: int | None
    cost_usd: Decimal | None
    latency_ms: int | None
    created_by_id: uuid.UUID | None
    created_at: datetime


class BulkScoreRequest(BaseModel):
    # Bulk scoring is rules-only for now: it's synchronous and spends no AI credits.
    # AI-assisted bulk scoring runs as a background job (agent milestone).
    method: Literal["rules"] = "rules"
    lead_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=1000)] | None = None
    only_unscored: bool = False


class BulkScoreResult(BaseModel):
    scored: int
    method: ScoringMethod
    profile_version: int
