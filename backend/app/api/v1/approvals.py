import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession
from app.models.enums import ApprovalActionType, ApprovalStatus
from app.repositories.approvals import ApprovalFilters
from app.schemas.approvals import (
    ApprovalDetail,
    ApprovalRead,
    ApprovalSort,
    BulkQualifyProposalRequest,
    DecisionRequest,
)
from app.schemas.common import Page, PageParams
from app.services.approvals.service import ApprovalService

router = APIRouter(prefix="/approvals", tags=["approvals"])


def get_approval_service(session: DbSession) -> ApprovalService:
    return ApprovalService(session)


ApprovalServiceDep = Annotated[ApprovalService, Depends(get_approval_service)]


@router.get("", response_model=Page[ApprovalRead])
async def list_approvals(
    user: CurrentUser,
    approvals: ApprovalServiceDep,
    page: Annotated[PageParams, Depends()],
    status_: Annotated[ApprovalStatus | None, Query(alias="status")] = None,
    action_type: ApprovalActionType | None = None,
    lead_id: uuid.UUID | None = None,
    agent_run_id: uuid.UUID | None = None,
    sort: ApprovalSort = "-created_at",
) -> Page[ApprovalRead]:
    filters = ApprovalFilters(
        status=status_, action_type=action_type, lead_id=lead_id, agent_run_id=agent_run_id
    )
    return await approvals.search(user, filters, sort, page)


@router.post(
    "/proposals/bulk-qualify", response_model=ApprovalDetail, status_code=status.HTTP_201_CREATED
)
async def propose_bulk_qualify(
    payload: BulkQualifyProposalRequest, user: CurrentUser, approvals: ApprovalServiceDep
) -> ApprovalDetail:
    """Propose moving high-scoring new leads to 'qualified'. Nothing changes until approved."""
    return await approvals.propose_bulk_qualify(user, payload)


@router.get("/{request_id}", response_model=ApprovalDetail)
async def get_approval(
    request_id: uuid.UUID, user: CurrentUser, approvals: ApprovalServiceDep
) -> ApprovalDetail:
    return await approvals.get_detail(user, request_id)


@router.post("/{request_id}/approve", response_model=ApprovalDetail)
async def approve(
    request_id: uuid.UUID,
    payload: DecisionRequest,
    user: CurrentUser,
    approvals: ApprovalServiceDep,
) -> ApprovalDetail:
    """Approve and execute in one step. The result (executed or failed) is in the response."""
    return await approvals.approve(user, request_id, payload.note)


@router.post("/{request_id}/reject", response_model=ApprovalDetail)
async def reject(
    request_id: uuid.UUID,
    payload: DecisionRequest,
    user: CurrentUser,
    approvals: ApprovalServiceDep,
) -> ApprovalDetail:
    return await approvals.reject(user, request_id, payload.note)
