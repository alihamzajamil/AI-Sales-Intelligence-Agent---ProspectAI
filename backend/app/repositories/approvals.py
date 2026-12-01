import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import ApprovalRequest, AuditLog, Lead
from app.models.enums import ApprovalActionType, ApprovalStatus
from app.repositories.common import AnySelect
from app.schemas.common import PageParams


@dataclass(frozen=True)
class ApprovalFilters:
    status: ApprovalStatus | None = None
    action_type: ApprovalActionType | None = None
    lead_id: uuid.UUID | None = None
    agent_run_id: uuid.UUID | None = None


_WITH_LEAD = joinedload(ApprovalRequest.lead).joinedload(Lead.company)


class ApprovalRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get(
        self, request_id: uuid.UUID, *, for_update: bool = False
    ) -> ApprovalRequest | None:
        query = select(ApprovalRequest).where(ApprovalRequest.id == request_id)
        if for_update:
            # The lock is what makes approval safe under concurrency: a second approver
            # waits here, then sees the request is no longer pending.
            query = query.with_for_update(of=ApprovalRequest).execution_options(
                populate_existing=True
            )
        return await self._session.scalar(query)

    async def get_with_lead(self, request_id: uuid.UUID) -> ApprovalRequest | None:
        return await self._session.scalar(
            select(ApprovalRequest)
            .where(ApprovalRequest.id == request_id)
            .options(_WITH_LEAD)
            .execution_options(populate_existing=True)
        )

    async def search(
        self, filters: ApprovalFilters, sort: str, page: PageParams
    ) -> tuple[list[ApprovalRequest], int]:
        base = self._filtered(select(ApprovalRequest.id), filters)
        total = await self._session.scalar(select(func.count()).select_from(base.subquery()))
        column = ApprovalRequest.created_at
        query = (
            self._filtered(select(ApprovalRequest), filters)
            .options(_WITH_LEAD)
            .order_by(column.desc() if sort.startswith("-") else column, ApprovalRequest.id)
            .offset(page.offset)
            .limit(page.page_size)
        )
        return list(await self._session.scalars(query)), total or 0

    async def find_pending_duplicate(
        self, action_type: ApprovalActionType, payload: dict[str, Any]
    ) -> ApprovalRequest | None:
        return await self._session.scalar(
            select(ApprovalRequest).where(
                ApprovalRequest.status == ApprovalStatus.PENDING_APPROVAL,
                ApprovalRequest.action_type == action_type,
                ApprovalRequest.payload == payload,
            )
        )

    async def history(self, request_id: uuid.UUID) -> list[AuditLog]:
        return list(
            await self._session.scalars(
                select(AuditLog)
                .where(AuditLog.entity_type == "approval_request", AuditLog.entity_id == request_id)
                .order_by(AuditLog.created_at, AuditLog.seq)
            )
        )

    def add(self, request: ApprovalRequest) -> None:
        self._session.add(request)

    @staticmethod
    def _filtered(query: AnySelect, filters: ApprovalFilters) -> AnySelect:
        if filters.status is not None:
            query = query.where(ApprovalRequest.status == filters.status)
        if filters.action_type is not None:
            query = query.where(ApprovalRequest.action_type == filters.action_type)
        if filters.lead_id is not None:
            query = query.where(ApprovalRequest.lead_id == filters.lead_id)
        if filters.agent_run_id is not None:
            query = query.where(ApprovalRequest.agent_run_id == filters.agent_run_id)
        return query
