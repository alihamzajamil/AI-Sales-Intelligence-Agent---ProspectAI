import uuid
from decimal import Decimal
from typing import Any

from sqlalchemy import CheckConstraint, ForeignKey, Index, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type
from app.models.enums import AIStatus, Qualification, ScoringMethod


class ScoringProfile(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """User-editable scoring configuration: target customer profile, criterion weights and
    qualification thresholds. `config` is validated by a Pydantic schema in the scoring
    service; the database only guarantees it is JSON."""

    __tablename__ = "scoring_profiles"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    version: Mapped[int] = mapped_column(default=1)
    is_active: Mapped[bool] = mapped_column(default=False)
    product_description: Mapped[str] = mapped_column(Text)
    config: Mapped[dict[str, Any]]
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )

    __table_args__ = (
        # At most one active profile; scoring always knows which configuration to use.
        Index(
            "uq_scoring_profiles_single_active",
            "is_active",
            unique=True,
            postgresql_where=text("is_active"),
        ),
    )


class LeadScore(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One scoring result. Rows are never updated, so scores can be compared over time;
    `profile_snapshot` records the exact configuration that produced the score."""

    __tablename__ = "lead_scores"

    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    profile_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("scoring_profiles.id", ondelete="SET NULL")
    )
    profile_version: Mapped[int]
    profile_snapshot: Mapped[dict[str, Any]]
    method: Mapped[ScoringMethod] = mapped_column(
        enum_column_type(ScoringMethod, "lead_score_method")
    )
    score: Mapped[int]
    qualification: Mapped[Qualification] = mapped_column(
        enum_column_type(Qualification, "lead_score_qualification")
    )
    breakdown: Mapped[list[Any]]
    reasoning: Mapped[str] = mapped_column(Text)
    positive_signals: Mapped[list[Any]] = mapped_column(default=list)
    negative_signals: Mapped[list[Any]] = mapped_column(default=list)
    missing_information: Mapped[list[Any]] = mapped_column(default=list)
    recommended_action: Mapped[str] = mapped_column(Text)
    ai_status: Mapped[AIStatus] = mapped_column(enum_column_type(AIStatus, "lead_score_ai_status"))
    # Why the AI part is missing (e.g. "llm_not_configured"), so the UI can explain it.
    ai_error: Mapped[str | None] = mapped_column(String(50))
    # Share of applicable criterion weight that could actually be evaluated (0-1).
    data_coverage: Mapped[float | None]

    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(50))
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))
    latency_ms: Mapped[int | None]

    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL")
    )

    __table_args__ = (
        Index("ix_lead_scores_lead_id_created_at", "lead_id", "created_at"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score_range"),
    )
