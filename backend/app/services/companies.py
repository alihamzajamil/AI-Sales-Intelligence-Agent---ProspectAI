import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import EmbeddingService
from app.core.errors import ConflictError, NotFoundError
from app.models import Company, User
from app.models.enums import ActorType, DataSource, Provenance
from app.repositories.companies import CompanyFilters, CompanyRepository
from app.schemas.common import Page, PageParams
from app.schemas.companies import (
    CompanyCreate,
    CompanyFacets,
    CompanyInsightRead,
    CompanyListItem,
    CompanyRead,
    CompanySearchHit,
    CompanySearchResponse,
    CompanyUpdate,
)
from app.services.access import ensure_manager
from app.services.audit import AuditService
from app.services.firmographics import employee_range_for

_AUDITED_FIELDS = (
    "name",
    "domain",
    "website",
    "industry",
    "employee_count",
    "employee_range",
    "revenue_range",
    "country",
    "founded_year",
    "description",
    "products_services",
    "target_segments",
    "sales_notes",
)


# Fields that feed the company's embedding (see company_embedding_text).
_EMBEDDED_FIELDS = (
    "name",
    "industry",
    "country",
    "employee_range",
    "description",
    "products_services",
    "target_segments",
)


def _snapshot(company: Company) -> dict[str, Any]:
    return {field: getattr(company, field) for field in _AUDITED_FIELDS}


def _apply_derived_fields(company: Company) -> None:
    # A known headcount always determines the range, so the two can never disagree.
    if company.employee_count is not None:
        company.employee_range = employee_range_for(company.employee_count)
    if company.website is None:
        company.website = f"https://{company.domain}"


def to_list_item(company: Company, lead_count: int) -> CompanyListItem:
    return CompanyListItem(
        id=company.id,
        name=company.name,
        domain=company.domain,
        industry=company.industry,
        employee_range=company.employee_range,
        country=company.country,
        employee_count=company.employee_count,
        revenue_range=company.revenue_range,
        data_source=company.data_source,
        lead_count=lead_count,
    )


class CompanyService:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._companies = CompanyRepository(session)
        self._audit = AuditService(session)

    async def search(
        self, filters: CompanyFilters, sort: str, page: PageParams
    ) -> Page[CompanyListItem]:
        rows, total = await self._companies.search(filters, sort, page)
        return Page(
            items=[to_list_item(company, count) for company, count in rows],
            total=total,
            page=page.page,
            page_size=page.page_size,
        )

    async def get_detail(self, company_id: uuid.UUID) -> CompanyRead:
        company = await self._companies.get_with_insights(company_id)
        if company is None:
            raise NotFoundError("Company not found.")
        insights = sorted(company.insights, key=lambda i: i.created_at)
        return CompanyRead(
            **to_list_item(company, await self._companies.lead_count(company.id)).model_dump(),
            website=company.website,
            founded_year=company.founded_year,
            description=company.description,
            products_services=company.products_services,
            target_segments=company.target_segments,
            sales_notes=company.sales_notes,
            created_at=company.created_at,
            updated_at=company.updated_at,
            dataset_insights=[
                CompanyInsightRead.model_validate(i)
                for i in insights
                if i.provenance == Provenance.DATASET
            ],
            ai_generated_insights=[
                CompanyInsightRead.model_validate(i)
                for i in insights
                if i.provenance == Provenance.AI_GENERATED
            ],
        )

    async def semantic_search(
        self, query: str, limit: int, embeddings: EmbeddingService
    ) -> CompanySearchResponse:
        """Rank companies by meaning rather than keywords.

        Falls back to keyword search, and says so in the response, when no AI provider is
        configured or nothing has been embedded yet. Provider failures are not hidden
        behind the fallback: they surface as errors.
        """
        embedded, _ = await self._companies.embedding_coverage()
        if not embeddings.configured or embedded == 0:
            rows, _ = await self._companies.search(
                CompanyFilters(q=query), "name", PageParams(page=1, page_size=limit)
            )
            notice = (
                "Semantic search needs an AI provider; showing keyword matches."
                if not embeddings.configured
                else "No company embeddings yet; showing keyword matches."
            )
            return CompanySearchResponse(
                mode="lexical",
                notice=notice,
                items=[
                    CompanySearchHit(**to_list_item(c, n).model_dump(), similarity=None)
                    for c, n in rows
                ],
            )

        vector = await embeddings.embed_query(query)
        nearest = await self._companies.nearest(vector, limit)
        counts = await self._companies.lead_counts([c.id for c, _ in nearest])
        return CompanySearchResponse(
            mode="semantic",
            notice=None,
            items=[
                CompanySearchHit(
                    **to_list_item(c, counts.get(c.id, 0)).model_dump(),
                    similarity=round(1 - distance, 4),
                )
                for c, distance in nearest
            ],
        )

    async def facets(self) -> CompanyFacets:
        industries, countries = await self._companies.facets()
        return CompanyFacets(industries=industries, countries=countries)

    async def create(self, actor: User, data: CompanyCreate) -> CompanyRead:
        if await self._companies.get_by_domain(data.domain) is not None:
            raise ConflictError("A company with this domain already exists.")
        company = Company(**data.model_dump(), data_source=DataSource.MANUAL)
        _apply_derived_fields(company)
        self._companies.add(company)
        await self._session.flush()
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action="company.created",
            entity_type="company",
            entity_id=company.id,
            after=_snapshot(company),
        )
        await self._session.commit()
        return await self.get_detail(company.id)

    async def update(self, actor: User, company_id: uuid.UUID, data: CompanyUpdate) -> CompanyRead:
        ensure_manager(actor, "edit shared company records")
        company = await self._companies.get(company_id)
        if company is None:
            raise NotFoundError("Company not found.")
        if (
            data.domain is not None
            and data.domain != company.domain
            and await self._companies.get_by_domain(data.domain) is not None
        ):
            raise ConflictError("A company with this domain already exists.")

        before = _snapshot(company)
        for field in data.model_fields_set:
            setattr(company, field, getattr(data, field))
        if "employee_count" in data.model_fields_set and data.employee_count is None:
            # Clearing the headcount without giving a range leaves the size unknown.
            company.employee_range = data.employee_range
        _apply_derived_fields(company)
        if any(before[f] != getattr(company, f) for f in _EMBEDDED_FIELDS):
            # A stale vector would keep matching the old description; clearing it means
            # the next embedding refresh picks the company up again.
            company.embedding = None

        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action="company.updated",
            entity_type="company",
            entity_id=company.id,
            before=before,
            after=_snapshot(company),
        )
        await self._session.commit()
        return await self.get_detail(company.id)

    async def delete(self, actor: User, company_id: uuid.UUID) -> None:
        ensure_manager(actor, "delete companies")
        company = await self._companies.get(company_id)
        if company is None:
            raise NotFoundError("Company not found.")
        lead_count = await self._companies.lead_count(company_id)
        if lead_count:
            raise ConflictError(
                "This company still has leads. Reassign or delete them first.",
                details={"lead_count": lead_count},
            )
        self._audit.record(
            actor_type=ActorType.USER,
            actor_id=actor.id,
            action="company.deleted",
            entity_type="company",
            entity_id=company.id,
            before=_snapshot(company),
        )
        await self._companies.delete(company)
        await self._session.commit()
