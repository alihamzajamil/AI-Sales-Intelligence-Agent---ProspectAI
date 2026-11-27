import uuid
from typing import Annotated

from fastapi import APIRouter, Body, Depends, File, Query, UploadFile, status

from app.api.deps import CurrentUser, DbSession
from app.models.enums import LeadSource, LeadStage, Qualification
from app.repositories.leads import LeadFilters
from app.schemas.common import Page, PageParams
from app.schemas.imports import ImportReport
from app.schemas.leads import (
    BulkLeadAction,
    BulkResult,
    LeadCreate,
    LeadDetail,
    LeadListItem,
    LeadSort,
    LeadUpdate,
    StageChange,
)
from app.services.lead_import import MAX_FILE_BYTES, LeadImportService
from app.services.leads import LeadService

router = APIRouter(prefix="/leads", tags=["leads"])


def get_lead_service(session: DbSession) -> LeadService:
    return LeadService(session)


LeadServiceDep = Annotated[LeadService, Depends(get_lead_service)]


@router.get("", response_model=Page[LeadListItem])
async def list_leads(
    _: CurrentUser,
    leads: LeadServiceDep,
    page: Annotated[PageParams, Depends()],
    q: Annotated[str | None, Query(max_length=200)] = None,
    stage: Annotated[list[LeadStage] | None, Query()] = None,
    owner_id: uuid.UUID | None = None,
    unassigned: bool = False,
    company_id: uuid.UUID | None = None,
    industry: str | None = None,
    country: str | None = None,
    source: LeadSource | None = None,
    qualification: Qualification | None = None,
    min_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    max_score: Annotated[int | None, Query(ge=0, le=100)] = None,
    sort: LeadSort = "-created_at",
) -> Page[LeadListItem]:
    filters = LeadFilters(
        q=q,
        stages=stage or [],
        owner_id=owner_id,
        unassigned=unassigned,
        company_id=company_id,
        industry=industry,
        country=country,
        source=source,
        qualification=qualification,
        min_score=min_score,
        max_score=max_score,
    )
    return await leads.search(filters, sort, page)


@router.post("", response_model=LeadDetail, status_code=status.HTTP_201_CREATED)
async def create_lead(payload: LeadCreate, user: CurrentUser, leads: LeadServiceDep) -> LeadDetail:
    return await leads.create(user, payload)


@router.post("/bulk", response_model=BulkResult)
async def bulk_update_leads(
    payload: Annotated[BulkLeadAction, Body()], user: CurrentUser, leads: LeadServiceDep
) -> BulkResult:
    return await leads.bulk(user, payload)


@router.post("/import", response_model=ImportReport)
async def import_leads(
    user: CurrentUser,
    session: DbSession,
    file: Annotated[UploadFile, File(description="UTF-8 CSV with a header row")],
    dry_run: bool = False,
) -> ImportReport:
    """Import leads from CSV. Invalid rows are reported, valid rows imported together.

    With `dry_run=true` the file is fully validated but nothing is written.
    """
    # Read at most one byte past the limit: enough to detect an oversized file without
    # pulling all of it into memory.
    content = await file.read(MAX_FILE_BYTES + 1)
    return await LeadImportService(session).import_csv(
        user, content, filename=file.filename, dry_run=dry_run
    )


@router.get("/{lead_id}", response_model=LeadDetail)
async def get_lead(lead_id: uuid.UUID, _: CurrentUser, leads: LeadServiceDep) -> LeadDetail:
    return await leads.get_detail(lead_id)


@router.patch("/{lead_id}", response_model=LeadDetail)
async def update_lead(
    lead_id: uuid.UUID, payload: LeadUpdate, user: CurrentUser, leads: LeadServiceDep
) -> LeadDetail:
    return await leads.update(user, lead_id, payload)


@router.post("/{lead_id}/stage", response_model=LeadDetail)
async def change_lead_stage(
    lead_id: uuid.UUID, payload: StageChange, user: CurrentUser, leads: LeadServiceDep
) -> LeadDetail:
    return await leads.change_stage(user, lead_id, payload.stage)


@router.delete("/{lead_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_lead(lead_id: uuid.UUID, user: CurrentUser, leads: LeadServiceDep) -> None:
    await leads.delete(user, lead_id)
