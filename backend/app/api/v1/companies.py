import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, status

from app.api.deps import CurrentUser, DbSession, EmbeddingServiceDep
from app.repositories.companies import CompanyFilters
from app.schemas.common import Page, PageParams
from app.schemas.companies import (
    CompanyCreate,
    CompanyFacets,
    CompanyListItem,
    CompanyRead,
    CompanySearchResponse,
    CompanySort,
    CompanyUpdate,
)
from app.services.companies import CompanyService

router = APIRouter(prefix="/companies", tags=["companies"])


def get_company_service(session: DbSession) -> CompanyService:
    return CompanyService(session)


CompanyServiceDep = Annotated[CompanyService, Depends(get_company_service)]


@router.get("", response_model=Page[CompanyListItem])
async def list_companies(
    _: CurrentUser,
    companies: CompanyServiceDep,
    page: Annotated[PageParams, Depends()],
    q: Annotated[str | None, Query(max_length=200)] = None,
    industry: str | None = None,
    country: str | None = None,
    min_employees: Annotated[int | None, Query(ge=0)] = None,
    max_employees: Annotated[int | None, Query(ge=0)] = None,
    sort: CompanySort = "name",
) -> Page[CompanyListItem]:
    filters = CompanyFilters(
        q=q,
        industry=industry,
        country=country,
        min_employees=min_employees,
        max_employees=max_employees,
    )
    return await companies.search(filters, sort, page)


@router.get("/facets", response_model=CompanyFacets)
async def company_facets(_: CurrentUser, companies: CompanyServiceDep) -> CompanyFacets:
    """Distinct industries and countries, for populating filter controls."""
    return await companies.facets()


@router.get("/semantic-search", response_model=CompanySearchResponse)
async def semantic_company_search(
    _: CurrentUser,
    companies: CompanyServiceDep,
    embeddings: EmbeddingServiceDep,
    q: Annotated[str, Query(min_length=2, max_length=300)],
    limit: Annotated[int, Query(ge=1, le=50)] = 10,
) -> CompanySearchResponse:
    """Find companies by meaning, e.g. "distributors struggling with invoice volume"."""
    return await companies.semantic_search(q, limit, embeddings)


@router.get("/{company_id}", response_model=CompanyRead)
async def get_company(
    company_id: uuid.UUID, _: CurrentUser, companies: CompanyServiceDep
) -> CompanyRead:
    return await companies.get_detail(company_id)


@router.post("", response_model=CompanyRead, status_code=status.HTTP_201_CREATED)
async def create_company(
    payload: CompanyCreate, user: CurrentUser, companies: CompanyServiceDep
) -> CompanyRead:
    return await companies.create(user, payload)


@router.patch("/{company_id}", response_model=CompanyRead)
async def update_company(
    company_id: uuid.UUID, payload: CompanyUpdate, user: CurrentUser, companies: CompanyServiceDep
) -> CompanyRead:
    return await companies.update(user, company_id, payload)


@router.delete("/{company_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_company(
    company_id: uuid.UUID, user: CurrentUser, companies: CompanyServiceDep
) -> None:
    await companies.delete(user, company_id)
