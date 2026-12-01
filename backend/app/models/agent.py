import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import ForeignKey, Index, Numeric, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, CreatedAtMixin, UUIDPrimaryKeyMixin, enum_column_type
from app.models.enums import AgentRunStatus, TraceKind, TraceStatus


class AgentRun(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    __tablename__ = "agent_runs"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    objective: Mapped[str] = mapped_column(Text)
    status: Mapped[AgentRunStatus] = mapped_column(
        enum_column_type(AgentRunStatus, "agent_run_status"),
        default=AgentRunStatus.QUEUED,
        index=True,
    )
    # Structured interpretation of the objective, produced by the first graph node.
    target_profile: Mapped[dict[str, Any] | None]
    # Final research summary, recommendations and references to proposals/drafts.
    result: Mapped[dict[str, Any] | None]
    error: Mapped[str | None] = mapped_column(Text)

    iterations: Mapped[int] = mapped_column(default=0)
    tool_calls: Mapped[int] = mapped_column(default=0)
    llm_calls: Mapped[int] = mapped_column(default=0)
    input_tokens: Mapped[int] = mapped_column(default=0)
    output_tokens: Mapped[int] = mapped_column(default=0)
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), default=Decimal(0))

    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]
    # Set by a cancel request; the worker checks it before every step and stops cleanly.
    cancel_requested_at: Mapped[datetime | None]

    __table_args__ = (Index("ix_agent_runs_user_id_created_at", "user_id", "created_at"),)


class AgentTraceStep(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """One observable step of an agent run (node transition, LLM call, tool call, guard
    decision or error), in execution order."""

    __tablename__ = "agent_trace_steps"

    run_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("agent_runs.id", ondelete="CASCADE"))
    seq: Mapped[int]
    node: Mapped[str] = mapped_column(String(100))
    kind: Mapped[TraceKind] = mapped_column(enum_column_type(TraceKind, "trace_kind"))
    tool_name: Mapped[str | None] = mapped_column(String(100))
    status: Mapped[TraceStatus] = mapped_column(enum_column_type(TraceStatus, "trace_status"))
    attempt: Mapped[int] = mapped_column(default=1)
    input: Mapped[dict[str, Any] | None]
    output: Mapped[dict[str, Any] | None]
    error: Mapped[str | None] = mapped_column(Text)
    latency_ms: Mapped[int | None]
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]

    __table_args__ = (UniqueConstraint("run_id", "seq", name="uq_agent_trace_steps_run_id_seq"),)
