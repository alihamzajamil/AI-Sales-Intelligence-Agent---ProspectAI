import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import Lead, OutreachDraft, SalesPlaybook
from app.models.enums import DraftStatus
from app.repositories.common import AnySelect
from app.schemas.common import PageParams


@dataclass(frozen=True)
class DraftFilters:
    lead_id: uuid.UUID | None = None
    status: DraftStatus | None = None
    created_by_id: uuid.UUID | None = None


_WITH_LEAD = joinedload(OutreachDraft.lead).joinedload(Lead.company)


class OutreachRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def default_playbook(self) -> SalesPlaybook | None:
        return await self._session.scalar(
            select(SalesPlaybook).where(SalesPlaybook.is_default.is_(True))
        )

    async def get(self, draft_id: uuid.UUID, *, for_update: bool = False) -> OutreachDraft | None:
        query = select(OutreachDraft).where(OutreachDraft.id == draft_id)
        if for_update:
            query = query.with_for_update(of=OutreachDraft).execution_options(
                populate_existing=True
            )
        return await self._session.scalar(query)

    async def get_with_lead(self, draft_id: uuid.UUID) -> OutreachDraft | None:
        return await self._session.scalar(
            select(OutreachDraft)
            .where(OutreachDraft.id == draft_id)
            .options(_WITH_LEAD)
            .execution_options(populate_existing=True)
        )

    async def search(
        self, filters: DraftFilters, sort: str, page: PageParams
    ) -> tuple[list[OutreachDraft], int]:
        base = self._filtered(select(OutreachDraft.id), filters)
        total = await self._session.scalar(select(func.count()).select_from(base.subquery()))
        order = (
            OutreachDraft.created_at.desc() if sort.startswith("-") else OutreachDraft.created_at
        )
        query = (
            self._filtered(select(OutreachDraft), filters)
            .options(_WITH_LEAD)
            .order_by(order, OutreachDraft.id)
            .offset(page.offset)
            .limit(page.page_size)
        )
        return list(await self._session.scalars(query)), total or 0

    async def latest_version_for_lead(self, lead_id: uuid.UUID) -> int:
        version = await self._session.scalar(
            select(func.max(OutreachDraft.version)).where(OutreachDraft.lead_id == lead_id)
        )
        return version or 0

    def add(self, draft: OutreachDraft) -> None:
        self._session.add(draft)

    async def delete(self, draft: OutreachDraft) -> None:
        await self._session.delete(draft)

    @staticmethod
    def _filtered(query: AnySelect, filters: DraftFilters) -> AnySelect:
        if filters.lead_id is not None:
            query = query.where(OutreachDraft.lead_id == filters.lead_id)
        if filters.status is not None:
            query = query.where(OutreachDraft.status == filters.status)
        if filters.created_by_id is not None:
            query = query.where(OutreachDraft.created_by_id == filters.created_by_id)
        return query
