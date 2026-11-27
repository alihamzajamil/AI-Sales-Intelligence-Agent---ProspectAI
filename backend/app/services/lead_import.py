"""CSV lead import.

Every row is validated before anything is written. Invalid rows are reported with their
line number and the reason, never silently dropped; valid rows are imported together in
one transaction. Problems with the file as a whole (encoding, missing columns, size)
reject the import outright.

Imported text is stored as data. It may contain anything, including instructions aimed
at the AI features, which treat CRM content as untrusted input (see the AI layer).
"""

import csv
import io
import uuid
from collections.abc import Iterator
from dataclasses import dataclass

from fastapi import status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import AppError
from app.models import Company, Lead, LeadStageEvent, User
from app.models.enums import ActorType, DataSource, LeadSource, LeadStage, StageChangeSource
from app.repositories.companies import CompanyRepository
from app.repositories.leads import LeadRepository
from app.schemas.imports import (
    KNOWN_COLUMNS,
    REQUIRED_COLUMNS,
    ImportReport,
    InvalidRow,
    LeadImportRow,
    RowError,
    RowWarning,
)
from app.services.access import ensure_manager
from app.services.audit import AuditService
from app.services.firmographics import employee_range_for, infer_seniority

MAX_FILE_BYTES = 2 * 1024 * 1024
MAX_ROWS = 5000
# OWASP CSV-injection guidance: cells starting with these can execute as formulas when
# the data is later opened in a spreadsheet.
_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


class ImportFileError(AppError):
    status_code = status.HTTP_422_UNPROCESSABLE_CONTENT
    code = "invalid_file"


class ImportFileTooLargeError(AppError):
    status_code = status.HTTP_413_CONTENT_TOO_LARGE
    code = "file_too_large"


@dataclass(frozen=True)
class _RawRow:
    line: int
    # Cells keyed by normalised column name; None when the row had the wrong number of
    # cells, since guessing how a short or long row lines up would import wrong data.
    cells: dict[str, str] | None
    cell_count: int


@dataclass(frozen=True)
class _ParsedFile:
    columns: list[str]
    rows: list[_RawRow]


@dataclass(frozen=True)
class _ValidRow:
    line: int
    data: LeadImportRow


def _normalise_header(header: str) -> str:
    return header.strip().lower().replace(" ", "_")


def parse_csv(content: bytes) -> _ParsedFile:
    if len(content) > MAX_FILE_BYTES:
        raise ImportFileTooLargeError(f"The file is larger than {MAX_FILE_BYTES // 1024} KB.")
    try:
        # utf-8-sig drops the byte-order mark Excel adds when saving CSV as UTF-8.
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ImportFileError("The file must be a UTF-8 encoded CSV.") from exc

    reader = csv.reader(io.StringIO(text, newline=""))
    try:
        header = next(reader, None)
        if not header:
            raise ImportFileError("The file is empty.")
        columns = [_normalise_header(h) for h in header]
        duplicates = sorted({c for c in columns if columns.count(c) > 1})
        if duplicates:
            raise ImportFileError("Duplicate column headers.", details={"columns": duplicates})
        missing = sorted(REQUIRED_COLUMNS - set(columns))
        if missing:
            raise ImportFileError(
                "Required columns are missing.", details={"missing_columns": missing}
            )

        rows: list[_RawRow] = []
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue  # blank lines, e.g. a trailing newline, are not data rows
            if len(rows) == MAX_ROWS:
                raise ImportFileError(f"The file has more than {MAX_ROWS} rows.")
            aligned = len(cells) == len(columns)
            rows.append(
                _RawRow(
                    line=reader.line_num,
                    cells=dict(zip(columns, cells, strict=True)) if aligned else None,
                    cell_count=len(cells),
                )
            )
    except csv.Error as exc:
        raise ImportFileError(f"The file is not valid CSV (line {reader.line_num}): {exc}") from exc

    return _ParsedFile(columns=columns, rows=rows)


def _validate_row(row: _RawRow, expected_cells: int) -> LeadImportRow | InvalidRow:
    if row.cells is None:
        message = f"Expected {expected_cells} values but found {row.cell_count}."
        return InvalidRow(row=row.line, errors=[RowError(field=None, message=message)])
    known = {k: v for k, v in row.cells.items() if k in KNOWN_COLUMNS}
    try:
        return LeadImportRow.model_validate(known)
    except ValidationError as exc:
        return InvalidRow(
            row=row.line,
            errors=[
                RowError(field=str(err["loc"][0]) if err["loc"] else None, message=err["msg"])
                for err in exc.errors(include_input=False)
            ],
        )


def _formula_warnings(line: int, cells: dict[str, str]) -> Iterator[RowWarning]:
    for column, value in cells.items():
        if column in KNOWN_COLUMNS and value.startswith(_FORMULA_PREFIXES):
            yield RowWarning(
                row=line,
                field=column,
                message="Starts with a spreadsheet formula character. It is stored as plain "
                "text; take care if this data is exported to a spreadsheet.",
            )


class LeadImportService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._leads = LeadRepository(session)
        self._companies = CompanyRepository(session)
        self._audit = AuditService(session)

    async def import_csv(
        self, actor: User, content: bytes, *, filename: str | None, dry_run: bool
    ) -> ImportReport:
        ensure_manager(actor, "import leads")
        parsed = parse_csv(content)

        invalid: list[InvalidRow] = []
        warnings: list[RowWarning] = []
        candidates: list[_ValidRow] = []
        for raw in parsed.rows:
            result = _validate_row(raw, len(parsed.columns))
            if isinstance(result, InvalidRow):
                invalid.append(result)
            else:
                candidates.append(_ValidRow(raw.line, result))
                warnings.extend(_formula_warnings(raw.line, raw.cells or {}))

        owners = await self._owners_by_email({r.data.owner_email for r in candidates})
        valid, rejected = await self._check_against_existing_data(candidates, owners)
        invalid.extend(rejected)
        invalid.sort(key=lambda r: r.row)

        domains = {row.data.company_domain for row in valid}
        existing_companies = await self._companies.get_by_domains(domains)
        new_domains = domains - existing_companies.keys()

        report = ImportReport(
            dry_run=dry_run,
            total_rows=len(parsed.rows),
            imported=len(valid),
            invalid_rows=invalid,
            warnings=warnings,
            companies_created=len(new_domains),
            companies_matched=len(existing_companies),
            ignored_columns=sorted(set(parsed.columns) - KNOWN_COLUMNS),
        )
        if dry_run or not valid:
            return report

        companies = {**existing_companies, **self._create_companies(valid, new_domains)}
        await self._session.flush()
        self._create_leads(actor, valid, companies, owners)
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action="lead.imported",
            entity_type="lead",
            after={
                "filename": (filename or "")[:200],
                **report.model_dump(include={"total_rows", "imported", "companies_created"}),
                "invalid_rows": len(invalid),
            },
        )
        await self._session.commit()
        return report

    async def _check_against_existing_data(
        self, candidates: list[_ValidRow], active_owners: dict[str, User]
    ) -> tuple[list[_ValidRow], list[InvalidRow]]:
        """Reject rows that clash with each other or with the database."""
        existing_emails = await self._leads.existing_emails(r.data.email for r in candidates)

        valid: list[_ValidRow] = []
        rejected: list[InvalidRow] = []
        first_seen: dict[str, int] = {}
        for row in candidates:
            errors: list[RowError] = []
            if row.data.email in existing_emails:
                errors.append(
                    RowError(field="email", message="A lead with this email already exists.")
                )
            elif row.data.email in first_seen:
                errors.append(
                    RowError(
                        field="email",
                        message=f"Duplicate of the email on row {first_seen[row.data.email]}.",
                    )
                )
            if row.data.owner_email and row.data.owner_email not in active_owners:
                errors.append(
                    RowError(field="owner_email", message="No active user with this email.")
                )
            first_seen.setdefault(row.data.email, row.line)
            if errors:
                rejected.append(InvalidRow(row=row.line, errors=errors))
            else:
                valid.append(row)
        return valid, rejected

    def _create_companies(self, rows: list[_ValidRow], new_domains: set[str]) -> dict[str, Company]:
        created: dict[str, Company] = {}
        for row in rows:
            data = row.data
            if data.company_domain not in new_domains or data.company_domain in created:
                continue  # the first row mentioning a new company defines it
            company = Company(
                name=data.company_name,
                domain=data.company_domain,
                website=f"https://{data.company_domain}",
                industry=data.industry,
                employee_count=data.employee_count,
                employee_range=(
                    employee_range_for(data.employee_count) if data.employee_count else None
                ),
                revenue_range=data.revenue_range,
                country=data.country,
                description=data.company_description,
                products_services=[],
                target_segments=[],
                data_source=DataSource.IMPORT,
            )
            self._session.add(company)
            created[data.company_domain] = company
        return created

    def _create_leads(
        self,
        actor: User,
        rows: list[_ValidRow],
        companies: dict[str, Company],
        owners: dict[str, User],
    ) -> None:
        for row in rows:
            data = row.data
            lead = Lead(
                id=uuid.uuid4(),
                first_name=data.first_name,
                last_name=data.last_name,
                email=data.email,
                job_title=data.job_title,
                seniority=data.seniority or infer_seniority(data.job_title),
                department=data.department,
                linkedin_url=data.linkedin_url,
                company_id=companies[data.company_domain].id,
                stage=LeadStage.NEW,
                source=data.source or LeadSource.CSV_IMPORT,
                owner_id=owners[data.owner_email].id if data.owner_email else None,
                notes=data.notes,
            )
            self._session.add(lead)
            self._session.add(
                LeadStageEvent(
                    lead_id=lead.id,
                    from_stage=None,
                    to_stage=LeadStage.NEW,
                    changed_by_id=actor.id,
                    source=StageChangeSource.IMPORT,
                )
            )

    async def _owners_by_email(self, emails: set[str | None]) -> dict[str, User]:
        wanted = {e for e in emails if e}
        if not wanted:
            return {}
        users = await self._session.scalars(
            select(User).where(User.email.in_(wanted), User.is_active.is_(True))
        )
        return {u.email: u for u in users}
