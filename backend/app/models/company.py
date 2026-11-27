import uuid
from typing import TYPE_CHECKING, Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import ARRAY, Computed, ForeignKey, Index, String, Text
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.config import get_settings
from app.db.base import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type
from app.models.enums import DataSource, InsightKind, Provenance

if TYPE_CHECKING:
    from app.models.lead import Lead


class Company(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Firmographic facts about a company.

    Every column here is dataset-provided (synthetic, public or user-imported). AI-derived
    content lives in `company_insights` with explicit provenance, so the two can never be
    confused.
    """

    __tablename__ = "companies"

    name: Mapped[str] = mapped_column(String(200))
    domain: Mapped[str] = mapped_column(String(253), unique=True)
    website: Mapped[str | None] = mapped_column(String(500))
    # Nullable: an unknown industry must stay unknown (it feeds scoring's "missing
    # information"), never be filled with a placeholder such as "Unknown".
    industry: Mapped[str | None] = mapped_column(String(100), index=True)
    employee_count: Mapped[int | None] = mapped_column(index=True)
    employee_range: Mapped[str | None] = mapped_column(String(20))
    revenue_range: Mapped[str | None] = mapped_column(String(20))
    country: Mapped[str | None] = mapped_column(String(100), index=True)
    founded_year: Mapped[int | None]
    description: Mapped[str | None] = mapped_column(Text)
    products_services: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    target_segments: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list)
    sales_notes: Mapped[str | None] = mapped_column(Text)
    data_source: Mapped[DataSource] = mapped_column(
        enum_column_type(DataSource, "company_data_source")
    )
    embedding: Mapped[list[float] | None] = mapped_column(Vector(get_settings().embedding_dim))
    # Maintained by Postgres, so lexical search works even before embeddings exist.
    search_vector: Mapped[Any] = mapped_column(
        TSVECTOR,
        Computed(
            "to_tsvector('english', coalesce(name, '') || ' ' || coalesce(industry, '') "
            "|| ' ' || coalesce(description, ''))",
            persisted=True,
        ),
    )

    leads: Mapped[list["Lead"]] = relationship(back_populates="company", lazy="raise")
    insights: Mapped[list["CompanyInsight"]] = relationship(
        back_populates="company", lazy="raise", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_companies_search_vector", "search_vector", postgresql_using="gin"),
        Index(
            "ix_companies_embedding_hnsw",
            "embedding",
            postgresql_using="hnsw",
            postgresql_ops={"embedding": "vector_cosine_ops"},
        ),
        Index(
            "ix_companies_name_trgm",
            "name",
            postgresql_using="gin",
            postgresql_ops={"name": "gin_trgm_ops"},
        ),
    )


class CompanyInsight(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "company_insights"

    company_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("companies.id", ondelete="CASCADE"), index=True
    )
    kind: Mapped[InsightKind] = mapped_column(enum_column_type(InsightKind, "insight_kind"))
    content: Mapped[str] = mapped_column(Text)
    provenance: Mapped[Provenance] = mapped_column(
        enum_column_type(Provenance, "insight_provenance")
    )
    # For AI-generated insights: which model produced it and which source fields it relied on.
    model: Mapped[str | None] = mapped_column(String(100))
    evidence: Mapped[list[Any]] = mapped_column(default=list)

    company: Mapped[Company] = relationship(back_populates="insights", lazy="raise")
