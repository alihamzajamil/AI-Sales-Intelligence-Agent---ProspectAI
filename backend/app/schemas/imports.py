from pydantic import BaseModel, ConfigDict, field_validator

from app.models.enums import LeadSource, Seniority
from app.schemas.common import (
    LinkedInUrl,
    LongText,
    NameText,
    NormalizedDomain,
    NormalizedEmail,
    ShortText,
)
from app.schemas.companies import EmployeeCount, RevenueRange


class LeadImportRow(BaseModel):
    """One CSV row. Field names are the accepted column headers."""

    model_config = ConfigDict(extra="forbid")

    first_name: NameText
    last_name: NameText
    email: NormalizedEmail
    job_title: ShortText
    company_name: ShortText
    company_domain: NormalizedDomain

    department: ShortText | None = None
    seniority: Seniority | None = None
    linkedin_url: LinkedInUrl | None = None
    source: LeadSource | None = None
    notes: LongText | None = None
    owner_email: NormalizedEmail | None = None

    industry: ShortText | None = None
    employee_count: EmployeeCount | None = None
    country: ShortText | None = None
    revenue_range: RevenueRange | None = None
    company_description: LongText | None = None

    @field_validator("*", mode="before")
    @classmethod
    def _blank_cells_are_missing(cls, value: object) -> object:
        # Spreadsheets export empty cells as "", which should mean "not provided".
        if isinstance(value, str) and not value.strip():
            return None
        return value


REQUIRED_COLUMNS: frozenset[str] = frozenset(
    name for name, info in LeadImportRow.model_fields.items() if info.is_required()
)
KNOWN_COLUMNS: frozenset[str] = frozenset(LeadImportRow.model_fields)


class RowError(BaseModel):
    field: str | None
    message: str


class InvalidRow(BaseModel):
    # 1-based line number in the file, header included, matching what a spreadsheet shows.
    row: int
    errors: list[RowError]


class RowWarning(BaseModel):
    row: int
    field: str
    message: str


class ImportReport(BaseModel):
    dry_run: bool
    total_rows: int
    imported: int
    invalid_rows: list[InvalidRow]
    warnings: list[RowWarning]
    companies_created: int
    companies_matched: int
    ignored_columns: list[str]
