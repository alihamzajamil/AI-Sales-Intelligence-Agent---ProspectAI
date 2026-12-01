from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter
from pydantic import BaseModel

from app.api.deps import AdminUser, CurrentUser, DbSession, EmbeddingServiceDep, SettingsDep
from app.repositories.companies import CompanyRepository
from app.services.company_embeddings import CompanyEmbeddingService, EmbeddingRefreshResult

router = APIRouter(prefix="/ai", tags=["ai"])


class AIStatus(BaseModel):
    configured: bool
    # Host only: the full URL could carry credentials in some setups.
    provider_host: str | None
    chat_model: str
    embedding_model: str
    embedding_dim: int
    structured_output_mode: Literal["json_schema", "json_object"]
    companies_total: int
    companies_with_embeddings: int


@router.get("/status", response_model=AIStatus)
async def ai_status(_: CurrentUser, session: DbSession, settings: SettingsDep) -> AIStatus:
    """What the AI layer is configured to use; never includes keys."""
    with_embedding, total = await CompanyRepository(session).embedding_coverage()
    return AIStatus(
        configured=settings.llm_configured,
        provider_host=urlsplit(settings.llm_base_url).hostname,
        chat_model=settings.llm_model,
        embedding_model=settings.embedding_model,
        embedding_dim=settings.embedding_dim,
        structured_output_mode=settings.llm_structured_output_mode,
        companies_total=total,
        companies_with_embeddings=with_embedding,
    )


@router.post("/embeddings/companies", response_model=EmbeddingRefreshResult)
async def refresh_company_embeddings(
    _: AdminUser, session: DbSession, embeddings: EmbeddingServiceDep, only_missing: bool = True
) -> EmbeddingRefreshResult:
    """(Re)compute company embeddings. Admin-only because it spends provider credits."""
    return await CompanyEmbeddingService(session, embeddings).refresh(only_missing=only_missing)
