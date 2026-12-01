from decimal import Decimal

import structlog
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.embeddings import EMBED_BATCH_SIZE, EmbeddingService, company_embedding_text
from app.repositories.companies import CompanyRepository

logger = structlog.get_logger(__name__)


class EmbeddingRefreshResult(BaseModel):
    embedded: int
    remaining_without_embedding: int
    total_companies: int
    input_tokens: int
    cost_usd: Decimal


class CompanyEmbeddingService:
    def __init__(self, session: AsyncSession, embeddings: EmbeddingService) -> None:
        self._session = session
        self._companies = CompanyRepository(session)
        self._embeddings = embeddings

    async def refresh(self, *, only_missing: bool = True) -> EmbeddingRefreshResult:
        """Compute embeddings for companies, committing after every batch.

        Per-batch commits make the job resumable: if the provider fails halfway, finished
        batches are kept and the next `only_missing` run continues where this one stopped.
        """
        companies = await self._companies.list_for_embedding(only_missing=only_missing)
        embedded, tokens, cost = 0, 0, Decimal(0)
        for start in range(0, len(companies), EMBED_BATCH_SIZE):
            batch = companies[start : start + EMBED_BATCH_SIZE]
            vectors, usage = await self._embeddings.embed_texts(
                [company_embedding_text(c) for c in batch]
            )
            for company, vector in zip(batch, vectors, strict=True):
                company.embedding = vector
            await self._session.commit()
            embedded += len(batch)
            tokens += usage.input_tokens
            cost += usage.cost_usd
            logger.info("company_embeddings_batch", embedded=embedded, total=len(companies))

        with_embedding, total = await self._companies.embedding_coverage()
        return EmbeddingRefreshResult(
            embedded=embedded,
            remaining_without_embedding=total - with_embedding,
            total_companies=total,
            input_tokens=tokens,
            cost_usd=cost,
        )
