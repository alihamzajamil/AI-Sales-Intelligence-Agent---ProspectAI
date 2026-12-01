import uuid
from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Company, Lead
from app.repositories.common import AnySelect
from app.schemas.common import PageParams, escape_like


@dataclass(frozen=True)
class CompanyFilters:
    q: str | None = None
    industry: str | None = None
    country: str | None = None
    min_employees: int | None = None
    max_employees: int | None = None


_LEAD_COUNT = func.count(Lead.id).label("lead_count")

_SORT_COLUMNS: dict[str, Any] = {
    "name": Company.name,
    "employee_count": Company.employee_count,
    "created_at": Company.created_at,
    "lead_count": _LEAD_COUNT,
}


class CompanyRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def search(
        self, filters: CompanyFilters, sort: str, page: PageParams
    ) -> tuple[list[tuple[Company, int]], int]:
        base = self._filtered(select(Company), filters)
        total = await self._session.scalar(select(func.count()).select_from(base.subquery()))

        column = _SORT_COLUMNS[sort.lstrip("-")]
        order = column.desc().nulls_last() if sort.startswith("-") else column.asc().nulls_last()
        query = (
            self._filtered(select(Company, _LEAD_COUNT), filters)
            .outerjoin(Lead, Lead.company_id == Company.id)
            .group_by(Company.id)
            # Company.id as a tie-breaker keeps pagination stable for equal sort values.
            .order_by(order, Company.id)
            .offset(page.offset)
            .limit(page.page_size)
        )
        rows = (await self._session.execute(query)).all()
        return [(row[0], row[1]) for row in rows], total or 0

    async def get(self, company_id: uuid.UUID) -> Company | None:
        return await self._session.get(Company, company_id)

    async def get_with_insights(self, company_id: uuid.UUID) -> Company | None:
        return await self._session.scalar(
            select(Company).where(Company.id == company_id).options(selectinload(Company.insights))
        )

    async def get_by_domain(self, domain: str) -> Company | None:
        return await self._session.scalar(select(Company).where(Company.domain == domain))

    async def get_by_domains(self, domains: set[str]) -> dict[str, Company]:
        if not domains:
            return {}
        companies = await self._session.scalars(select(Company).where(Company.domain.in_(domains)))
        return {c.domain: c for c in companies}

    async def lead_count(self, company_id: uuid.UUID) -> int:
        count = await self._session.scalar(
            select(func.count()).select_from(Lead).where(Lead.company_id == company_id)
        )
        return count or 0

    async def facets(self) -> tuple[list[str], list[str]]:
        industries = await self._session.scalars(
            select(Company.industry)
            .where(Company.industry.is_not(None))
            .distinct()
            .order_by(Company.industry)
        )
        countries = await self._session.scalars(
            select(Company.country)
            .where(Company.country.is_not(None))
            .distinct()
            .order_by(Company.country)
        )
        return [i for i in industries if i is not None], [c for c in countries if c is not None]

    async def lead_counts(self, company_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
        if not company_ids:
            return {}
        rows = await self._session.execute(
            select(Lead.company_id, func.count())
            .where(Lead.company_id.in_(company_ids))
            .group_by(Lead.company_id)
        )
        return {company_id: count for company_id, count in rows.all()}

    async def nearest(self, vector: list[float], limit: int) -> list[tuple[Company, float]]:
        """Companies closest to `vector` by cosine distance (served by the HNSW index)."""
        distance = Company.embedding.cosine_distance(vector)
        rows = await self._session.execute(
            select(Company, distance)
            .where(Company.embedding.is_not(None))
            .order_by(distance)
            .limit(limit)
        )
        return [(company, float(dist)) for company, dist in rows.all()]

    async def embedding_coverage(self) -> tuple[int, int]:
        """(companies with an embedding, all companies)."""
        row = (
            await self._session.execute(
                select(func.count(Company.embedding), func.count(Company.id))
            )
        ).one()
        return row[0], row[1]

    async def list_for_embedding(self, *, only_missing: bool) -> list[Company]:
        query = select(Company).order_by(Company.id)
        if only_missing:
            query = query.where(Company.embedding.is_(None))
        return list(await self._session.scalars(query))

    def add(self, company: Company) -> None:
        self._session.add(company)

    async def delete(self, company: Company) -> None:
        await self._session.delete(company)

    @staticmethod
    def _filtered(query: AnySelect, filters: CompanyFilters) -> AnySelect:
        if filters.q:
            pattern = f"%{escape_like(filters.q.strip())}%"
            query = query.where(
                or_(
                    Company.name.ilike(pattern, escape="\\"),
                    Company.domain.ilike(pattern, escape="\\"),
                    Company.search_vector.op("@@")(func.websearch_to_tsquery("english", filters.q)),
                )
            )
        if filters.industry:
            query = query.where(Company.industry == filters.industry)
        if filters.country:
            query = query.where(Company.country == filters.country)
        if filters.min_employees is not None:
            query = query.where(Company.employee_count >= filters.min_employees)
        if filters.max_employees is not None:
            query = query.where(Company.employee_count <= filters.max_employees)
        return query
