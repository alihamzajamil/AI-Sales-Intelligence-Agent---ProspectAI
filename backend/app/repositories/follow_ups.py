import uuid
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import FollowUpTask, Lead
from app.models.enums import TaskStatus
from app.repositories.common import AnySelect
from app.schemas.common import PageParams


@dataclass(frozen=True)
class FollowUpFilters:
    lead_id: uuid.UUID | None = None
    assignee_id: uuid.UUID | None = None
    statuses: list[TaskStatus] = field(default_factory=list)
    overdue_on: date | None = None  # set to "today" to list only overdue open tasks
    due_from: date | None = None
    due_to: date | None = None


_SORT_COLUMNS: dict[str, Any] = {
    "due_date": FollowUpTask.due_date,
    "created_at": FollowUpTask.created_at,
}

_WITH_RELATIONS = (
    joinedload(FollowUpTask.lead).joinedload(Lead.company),
    joinedload(FollowUpTask.assignee),
)


class FollowUpRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search(
        self, filters: FollowUpFilters, sort: str, page: PageParams
    ) -> tuple[list[FollowUpTask], int]:
        base = self._filtered(select(FollowUpTask.id), filters)
        total = await self._session.scalar(select(func.count()).select_from(base.subquery()))
        column = _SORT_COLUMNS[sort.lstrip("-")]
        query = (
            self._filtered(select(FollowUpTask), filters)
            .options(*_WITH_RELATIONS)
            .order_by(column.desc() if sort.startswith("-") else column.asc(), FollowUpTask.id)
            .offset(page.offset)
            .limit(page.page_size)
        )
        return list(await self._session.scalars(query)), total or 0

    async def get(self, task_id: uuid.UUID, *, for_update: bool = False) -> FollowUpTask | None:
        query = select(FollowUpTask).where(FollowUpTask.id == task_id)
        if for_update:
            query = query.with_for_update(of=FollowUpTask).execution_options(populate_existing=True)
        return await self._session.scalar(query)

    async def get_with_relations(self, task_id: uuid.UUID) -> FollowUpTask | None:
        return await self._session.scalar(
            select(FollowUpTask)
            .where(FollowUpTask.id == task_id)
            .options(*_WITH_RELATIONS)
            .execution_options(populate_existing=True)
        )

    def add(self, task: FollowUpTask) -> None:
        self._session.add(task)

    async def delete(self, task: FollowUpTask) -> None:
        await self._session.delete(task)

    @staticmethod
    def _filtered(query: AnySelect, filters: FollowUpFilters) -> AnySelect:
        if filters.lead_id is not None:
            query = query.where(FollowUpTask.lead_id == filters.lead_id)
        if filters.assignee_id is not None:
            query = query.where(FollowUpTask.assignee_id == filters.assignee_id)
        if filters.statuses:
            query = query.where(FollowUpTask.status.in_(filters.statuses))
        if filters.overdue_on is not None:
            query = query.where(
                FollowUpTask.status == TaskStatus.OPEN, FollowUpTask.due_date < filters.overdue_on
            )
        if filters.due_from is not None:
            query = query.where(FollowUpTask.due_date >= filters.due_from)
        if filters.due_to is not None:
            query = query.where(FollowUpTask.due_date <= filters.due_to)
        return query
