import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, SettingsDep, StructuredLLMDep
from app.models.enums import DraftStatus
from app.repositories.outreach import DraftFilters
from app.schemas.common import Page, PageParams
from app.schemas.outreach import (
    DraftRead,
    DraftSort,
    GenerateDraftRequest,
    RegenerateDraftRequest,
    UpdateDraftRequest,
)
from app.services.outreach.service import OutreachService

router = APIRouter(prefix="/outreach/drafts", tags=["outreach"])


def get_outreach_service(
    session: DbSession, llm: StructuredLLMDep, settings: SettingsDep
) -> OutreachService:
    return OutreachService(session, llm, grounding_retries=settings.outreach_grounding_retries)


OutreachServiceDep = Annotated[OutreachService, Depends(get_outreach_service)]


@router.get("", response_model=Page[DraftRead])
async def list_drafts(
    user: CurrentUser,
    outreach: OutreachServiceDep,
    page: Annotated[PageParams, Depends()],
    lead_id: uuid.UUID | None = None,
    status_: Annotated[DraftStatus | None, Query(alias="status")] = None,
    mine: bool = False,
    sort: DraftSort = "-created_at",
) -> Page[DraftRead]:
    filters = DraftFilters(lead_id=lead_id, status=status_, created_by_id=user.id if mine else None)
    return await outreach.search(filters, sort, page)


@router.post("", response_model=DraftRead, status_code=status.HTTP_201_CREATED)
async def generate_draft(
    payload: GenerateDraftRequest, user: CurrentUser, outreach: OutreachServiceDep
) -> DraftRead:
    """Generate a personalised draft. Nothing is ever sent: drafts are for review and copy."""
    return await outreach.generate(user, payload)


@router.get("/{draft_id}", response_model=DraftRead)
async def get_draft(draft_id: uuid.UUID, _: CurrentUser, outreach: OutreachServiceDep) -> DraftRead:
    return await outreach.get(draft_id)


@router.post(
    "/{draft_id}/regenerate", response_model=DraftRead, status_code=status.HTTP_201_CREATED
)
async def regenerate_draft(
    draft_id: uuid.UUID,
    payload: RegenerateDraftRequest,
    user: CurrentUser,
    outreach: OutreachServiceDep,
) -> DraftRead:
    """New version linked to this one; tone, type and notes default to this draft's."""
    return await outreach.regenerate(user, draft_id, payload)


@router.patch("/{draft_id}", response_model=DraftRead)
async def update_draft(
    draft_id: uuid.UUID,
    payload: UpdateDraftRequest,
    user: CurrentUser,
    outreach: OutreachServiceDep,
) -> DraftRead:
    return await outreach.update(user, draft_id, payload)


@router.post("/{draft_id}/approve", response_model=DraftRead)
async def approve_draft(
    draft_id: uuid.UUID, user: CurrentUser, outreach: OutreachServiceDep
) -> DraftRead:
    return await outreach.approve(user, draft_id)


@router.delete("/{draft_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_draft(
    draft_id: uuid.UUID, user: CurrentUser, outreach: OutreachServiceDep
) -> None:
    await outreach.delete(user, draft_id)
