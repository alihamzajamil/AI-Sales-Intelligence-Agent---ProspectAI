from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from app.ai.errors import LLMNotConfiguredError, LLMOutputError
from app.ai.provider import LLMProvider
from app.core.config import Settings
from app.models import Company

# Most providers cap inputs per request; 64 short company profiles stays well inside.
EMBED_BATCH_SIZE = 64


def company_embedding_text(company: Company) -> str:
    """What a company "means" for semantic search, built from dataset fields only.

    AI-generated insights are deliberately excluded so search results reflect recorded
    facts, not earlier model inferences.
    """
    lines = [
        company.name,
        f"Industry: {company.industry}" if company.industry else None,
        f"Country: {company.country}" if company.country else None,
        f"Employees: {company.employee_range}" if company.employee_range else None,
        company.description,
        (
            "Products and services: " + ", ".join(company.products_services)
            if company.products_services
            else None
        ),
        (
            "Customer segments: " + ", ".join(company.target_segments)
            if company.target_segments
            else None
        ),
    ]
    return "\n".join(line for line in lines if line)


@dataclass
class EmbeddingUsage:
    input_tokens: int = 0
    cost_usd: Decimal = field(default_factory=lambda: Decimal(0))


class EmbeddingService:
    def __init__(self, provider: LLMProvider | None, settings: Settings) -> None:
        self._provider = provider
        self._settings = settings

    @property
    def configured(self) -> bool:
        return self._provider is not None

    async def embed_texts(self, texts: Sequence[str]) -> tuple[list[list[float]], EmbeddingUsage]:
        if self._provider is None:
            raise LLMNotConfiguredError()
        usage = EmbeddingUsage()
        vectors: list[list[float]] = []
        for start in range(0, len(texts), EMBED_BATCH_SIZE):
            batch = await self._provider.embed(texts[start : start + EMBED_BATCH_SIZE])
            for vector in batch.vectors:
                if len(vector) != self._settings.embedding_dim:
                    # Storing a wrong-sized vector would fail in Postgres anyway; this
                    # explains the actual cause (a model/EMBEDDING_DIM mismatch).
                    raise LLMOutputError(
                        f"The embedding model returned {len(vector)} dimensions but "
                        f"EMBEDDING_DIM is {self._settings.embedding_dim}.",
                        details={"model": batch.model},
                    )
            vectors.extend(batch.vectors)
            usage.input_tokens += batch.input_tokens
            usage.cost_usd += (
                Decimal(batch.input_tokens) * self._settings.embedding_cost_per_million
            ) / Decimal(1_000_000)
        return vectors, usage

    async def embed_query(self, text: str) -> list[float]:
        vectors, _ = await self.embed_texts([text])
        return vectors[0]
