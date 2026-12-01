import uuid
from collections.abc import Iterable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload

from app.models import Company, Lead, LeadStageEvent
from app.models.enums import LeadSource, LeadStage, Qualification, Seniority
from app.repositories.common import AnySelect
from app.schemas.common import PageParams, escape_like


@dataclass(frozen=True)
class LeadFilters:
    q: str | None = None
    stages: list[LeadStage] = field(default_factory=list)
    owner_id: uuid.UUID | None = None
    unassigned: bool = False
    company_id: uuid.UUID | None = None
    company_ids: list[uuid.UUID] = field(default_factory=list)
    industry: str | None = None
    country: str | None = None
    # Multi-value variants, used by the sales agent's search tool.
    industries: list[str] = field(default_factory=list)
    countries: list[str] = field(default_factory=list)
    seniorities: list[Seniority] = field(default_factory=list)
    min_employees: int | None = None
    max_employees: int | None = None
    source: LeadSource | None = None
    qualification: Qualification | None = None
    min_score: int | None = None
    max_score: int | None = None


_SORT_COLUMNS: dict[str, Any] = {
    "created_at": Lead.created_at,
    "updated_at": Lead.updated_at,
    "latest_score": Lead.latest_score,
    "last_name": Lead.last_name,
    "company": Company.name,
}

# Large enough for any realistic import; keeps each IN (...) list well within limits.
_LOOKUP_CHUNK = 1000


class LeadRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search(
        self, filters: LeadFilters, sort: str, page: PageParams
    ) -> tuple[list[Lead], int]:
        base = self._filtered(select(Lead.id).join(Lead.company), filters)
        total = await self._session.scalar(select(func.count()).select_from(base.subquery()))

        column = _SORT_COLUMNS[sort.lstrip("-")]
        order = column.desc().nulls_last() if sort.startswith("-") else column.asc().nulls_last()
        query = (
            self._filtered(select(Lead).join(Lead.company), filters)
            .options(joinedload(Lead.company), joinedload(Lead.owner))
            .order_by(order, Lead.id)
            .offset(page.offset)
            .limit(page.page_size)
        )
        return list(await self._session.scalars(query)), total or 0

    async def get(self, lead_id: uuid.UUID, *, for_update: bool = False) -> Lead | None:
        query = select(Lead).where(Lead.id == lead_id)
        if for_update:
            query = query.with_for_update().execution_options(populate_existing=True)
        return await self._session.scalar(query)

    async def get_with_relations(self, lead_id: uuid.UUID) -> Lead | None:
        return await self._session.scalar(
            select(Lead)
            .where(Lead.id == lead_id)
            .options(joinedload(Lead.company), joinedload(Lead.owner))
            # Re-read even if the lead is already in the identity map, so relationships
            # reflect changes made earlier in the same session (e.g. a new owner).
            .execution_options(populate_existing=True)
        )

    async def get_many_for_update(self, lead_ids: Iterable[uuid.UUID]) -> list[Lead]:
        # Locked in primary-key order so concurrent bulk operations can't deadlock.
        query = (
            select(Lead)
            .where(Lead.id.in_(list(lead_ids)))
            .order_by(Lead.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        return list(await self._session.scalars(query))

    async def existing_emails(self, emails: Iterable[str]) -> set[str]:
        emails = list(emails)
        found: set[str] = set()
        for start in range(0, len(emails), _LOOKUP_CHUNK):
            chunk = emails[start : start + _LOOKUP_CHUNK]
            found.update(
                await self._session.scalars(select(Lead.email).where(Lead.email.in_(chunk)))
            )
        return found

    async def email_taken(self, email: str, *, excluding: uuid.UUID | None = None) -> bool:
        query = select(Lead.id).where(Lead.email == email)
        if excluding is not None:
            query = query.where(Lead.id != excluding)
        return await self._session.scalar(query) is not None

    async def stage_history(self, lead_id: uuid.UUID) -> list[LeadStageEvent]:
        return list(
            await self._session.scalars(
                select(LeadStageEvent)
                .where(LeadStageEvent.lead_id == lead_id)
                .order_by(LeadStageEvent.created_at, LeadStageEvent.seq)
            )
        )

    def add(self, lead: Lead) -> None:
        self._session.add(lead)

    def add_stage_event(self, event: LeadStageEvent) -> None:
        self._session.add(event)

    async def delete_many(self, lead_ids: list[uuid.UUID]) -> int:
        result = await self._session.execute(delete(Lead).where(Lead.id.in_(lead_ids)))
        return result.rowcount  # type: ignore[attr-defined, no-any-return]

    @staticmethod
    def _filtered(query: AnySelect, filters: LeadFilters) -> AnySelect:
        if filters.q:
            # Every word must match somewhere, so "ada controller" narrows rather than widens.
            for word in filters.q.split()[:8]:
                pattern = f"%{escape_like(word)}%"
                query = query.where(
                    or_(
                        Lead.first_name.ilike(pattern, escape="\\"),
                        Lead.last_name.ilike(pattern, escape="\\"),
                        Lead.email.ilike(pattern, escape="\\"),
                        Lead.job_title.ilike(pattern, escape="\\"),
                        Company.name.ilike(pattern, escape="\\"),
                    )
                )
        if filters.stages:
            query = query.where(Lead.stage.in_(filters.stages))
        if filters.unassigned:
            query = query.where(Lead.owner_id.is_(None))
        elif filters.owner_id is not None:
            query = query.where(Lead.owner_id == filters.owner_id)
        if filters.company_id is not None:
            query = query.where(Lead.company_id == filters.company_id)
        if filters.industry:
            query = query.where(Company.industry == filters.industry)
        if filters.country:
            query = query.where(Company.country == filters.country)
        if filters.company_ids:
            query = query.where(Lead.company_id.in_(filters.company_ids))
        if filters.industries:
            query = query.where(Company.industry.in_(filters.industries))
        if filters.countries:
            query = query.where(Company.country.in_(filters.countries))
        if filters.seniorities:
            query = query.where(Lead.seniority.in_(filters.seniorities))
        if filters.min_employees is not None:
            query = query.where(Company.employee_count >= filters.min_employees)
        if filters.max_employees is not None:
            query = query.where(Company.employee_count <= filters.max_employees)
        if filters.source is not None:
            query = query.where(Lead.source == filters.source)
        if filters.qualification is not None:
            query = query.where(Lead.latest_qualification == filters.qualification)
        if filters.min_score is not None:
            query = query.where(Lead.latest_score >= filters.min_score)
        if filters.max_score is not None:
            query = query.where(Lead.latest_score <= filters.max_score)
        return query
