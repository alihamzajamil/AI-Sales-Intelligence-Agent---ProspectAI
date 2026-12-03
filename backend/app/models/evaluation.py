import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import ForeignKey, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin, enum_column_type
from app.models.enums import EvaluationRunStatus, EvaluationSuite


class EvaluationDataset(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "evaluation_datasets"

    name: Mapped[str] = mapped_column(String(100))
    version: Mapped[str] = mapped_column(String(50))
    description: Mapped[str | None] = mapped_column(Text)
    path: Mapped[str] = mapped_column(String(500))
    item_count: Mapped[int]
    # Lets a report prove which exact file it was computed from.
    checksum_sha256: Mapped[str] = mapped_column(String(64))

    __table_args__ = (
        UniqueConstraint("name", "version", name="uq_evaluation_datasets_name_version"),
    )


class EvaluationRun(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "evaluation_runs"

    dataset_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("evaluation_datasets.id", ondelete="RESTRICT"), index=True
    )
    suite: Mapped[EvaluationSuite] = mapped_column(
        enum_column_type(EvaluationSuite, "evaluation_suite")
    )
    status: Mapped[EvaluationRunStatus] = mapped_column(
        enum_column_type(EvaluationRunStatus, "evaluation_run_status")
    )
    # Models, strategies and scoring profile used, so results are reproducible.
    config: Mapped[dict[str, Any]]
    metrics: Mapped[dict[str, Any] | None]
    error: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime]
    finished_at: Mapped[datetime | None]

    dataset: Mapped[EvaluationDataset] = relationship(lazy="raise")

    __table_args__ = (Index("ix_evaluation_runs_suite_created_at", "suite", "created_at"),)


class EvaluationResult(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "evaluation_results"

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("evaluation_runs.id", ondelete="CASCADE"))
    item_key: Mapped[str] = mapped_column(String(100))
    strategy: Mapped[str] = mapped_column(String(50))
    expected: Mapped[dict[str, Any] | None]
    predicted: Mapped[dict[str, Any] | None]
    score: Mapped[float | None]
    passed: Mapped[bool | None]
    details: Mapped[dict[str, Any] | None]

    __table_args__ = (Index("ix_evaluation_results_run_id_strategy", "run_id", "strategy"),)
