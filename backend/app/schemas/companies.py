import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    model_validator,
)

from app.models.enums import DataSource, InsightKind, Provenance
from app.schemas.common import LongText, NormalizedDomain, ShortText
from app.services.firmographics import EMPLOYEE_RANGES, REVENUE_RANGES, employee_range_for

EmployeeRange = Literal[EMPLOYEE_RANGES]  # type: ignore[valid-type]
RevenueRange = Literal[REVENUE_RANGES]  # type: ignore[valid-type]
WebsiteUrl = Annotated[HttpUrl, AfterValidator(str)]
EmployeeCount = Annotated[int, Field(ge=1, le=10_000_000)]
FoundedYear = Annotated[int, Field(ge=1800, le=datetime.now(UTC).year)]
TagList = Annotated[list[ShortText], Field(max_length=30)]

CompanySort = Literal[
    "name",
    "-name",
    "employee_count",
    "-employee_count",
    "created_at",
    "-created_at",
    "lead_count",
    "-lead_count",
]


class CompanySummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    name: str
    domain: str
    industry: str | None
    employee_range: str | None
    country: str | None


class CompanyListItem(CompanySummary):
    employee_count: int | None
    revenue_range: str | None
    data_source: DataSource
    lead_count: int


class CompanyInsightRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: InsightKind
    content: str
    provenance: Provenance
    model: str | None
    evidence: list[object]
    created_at: datetime


class CompanyRead(CompanyListItem):
    website: str | None
    founded_year: int | None
    description: str | None
    products_services: list[str]
    target_segments: list[str]
    sales_notes: str | None
    created_at: datetime
    updated_at: datetime
    # Kept as two lists, not one with a flag, so a client can't render AI inferences as
    # if they were dataset facts by forgetting to check the provenance field.
    dataset_insights: list[CompanyInsightRead]
    ai_generated_insights: list[CompanyInsightRead]


class CompanySearchHit(CompanyListItem):
    # Cosine similarity in semantic mode; None for keyword (lexical) matches.
    similarity: float | None


class CompanySearchResponse(BaseModel):
    mode: Literal["semantic", "lexical"]
    notice: str | None
    items: list[CompanySearchHit]


class CompanyFacets(BaseModel):
    industries: list[str]
    countries: list[str]


class _CompanyFields(BaseModel):
    website: WebsiteUrl | None = None
    employee_count: EmployeeCount | None = None
    employee_range: EmployeeRange | None = None
    revenue_range: RevenueRange | None = None
    country: ShortText | None = None
    founded_year: FoundedYear | None = None
    description: LongText | None = None
    sales_notes: LongText | None = None

    @model_validator(mode="after")
    def _range_matches_count(self) -> Self:
        if (
            self.employee_count is not None
            and self.employee_range is not None
            and employee_range_for(self.employee_count) != self.employee_range
        ):
            raise ValueError("employee_range does not match employee_count")
        return self


class CompanyCreate(_CompanyFields):
    name: ShortText
    domain: NormalizedDomain
    industry: ShortText
    products_services: TagList = []
    target_segments: TagList = []


class CompanyUpdate(_CompanyFields):
    name: ShortText | None = None
    domain: NormalizedDomain | None = None
    industry: ShortText | None = None
    products_services: TagList | None = None
    target_segments: TagList | None = None

    @model_validator(mode="after")
    def _required_fields_not_cleared(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field must be provided")
        required = {"name", "domain", "industry", "products_services", "target_segments"}
        cleared = sorted(f for f in self.model_fields_set & required if getattr(self, f) is None)
        if cleared:
            raise ValueError(f"fields cannot be null: {', '.join(cleared)}")
        return self
