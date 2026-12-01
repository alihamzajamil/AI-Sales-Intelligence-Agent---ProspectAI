import uuid
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog
from app.repositories.common import AnySelect
from app.schemas.common import PageParams, escape_like


@dataclass(frozen=True)
class AuditFilters:
    entity_type: str | None = None
    entity_id: uuid.UUID | None = None
    actor_id: uuid.UUID | None = None
    # Prefix match, e.g. "approval." for every approval event.
    action: str | None = None


class AuditRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search(self, filters: AuditFilters, page: PageParams) -> tuple[list[AuditLog], int]:
        base = self._filtered(select(AuditLog.id), filters)
        total = await self._session.scalar(select(func.count()).select_from(base.subquery()))
        query = (
            self._filtered(select(AuditLog), filters)
            .order_by(AuditLog.created_at.desc(), AuditLog.seq.desc())
            .offset(page.offset)
            .limit(page.page_size)
        )
        return list(await self._session.scalars(query)), total or 0

    @staticmethod
    def _filtered(query: AnySelect, filters: AuditFilters) -> AnySelect:
        if filters.entity_type:
            query = query.where(AuditLog.entity_type == filters.entity_type)
        if filters.entity_id is not None:
            query = query.where(AuditLog.entity_id == filters.entity_id)
        if filters.actor_id is not None:
            query = query.where(AuditLog.actor_id == filters.actor_id)
        if filters.action:
            query = query.where(
                AuditLog.action.like(f"{escape_like(filters.action)}%", escape="\\")
            )
        return query
