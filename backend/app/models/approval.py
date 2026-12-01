import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Identity, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type
from app.models.enums import ActorType, ApprovalActionType, ApprovalStatus

if TYPE_CHECKING:
    from app.models.lead import Lead


class ApprovalRequest(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A proposed change that must be approved by a person before it is executed.

    Lifecycle: pending_approval -> approved -> executed | failed, or
    pending_approval -> rejected (terminal). Transitions are enforced by the approval
    service under a row lock; the CHECK constraints below guard the invariants that
    must hold no matter which code path writes the row.
    """

    __tablename__ = "approval_requests"

    action_type: Mapped[ApprovalActionType] = mapped_column(
        enum_column_type(ApprovalActionType, "approval_action_type")
    )
    status: Mapped[ApprovalStatus] = mapped_column(
        enum_column_type(ApprovalStatus, "approval_status"),
        default=ApprovalStatus.PENDING_APPROVAL,
    )
    payload: Mapped[dict[str, Any]]
    explanation: Mapped[str] = mapped_column(Text)
    # Set for single-lead actions so a lead's page can list its pending proposals.
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), index=True
    )

    requested_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL"), index=True
    )

    # RESTRICT rather than SET NULL: who approved or rejected an action must never be
    # lost, so users with decisions on record are deactivated instead of deleted.
    decided_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT")
    )
    decided_at: Mapped[datetime | None]
    decision_note: Mapped[str | None] = mapped_column(Text)
    executed_at: Mapped[datetime | None]
    execution_result: Mapped[dict[str, Any] | None]

    lead: Mapped["Lead | None"] = relationship(lazy="raise")

    __table_args__ = (
        Index("ix_approval_requests_status_created_at", "status", "created_at"),
        CheckConstraint(
            "status = 'pending_approval' OR (decided_by_id IS NOT NULL AND decided_at IS NOT NULL)",
            name="decided_requests_have_decider",
        ),
        CheckConstraint(
            "status NOT IN ('executed', 'failed') OR executed_at IS NOT NULL",
            name="executed_requests_have_timestamp",
        ),
    )


class AuditLog(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Append-only record of who changed what.

    `actor_id` and `entity_id` are intentionally not foreign keys: audit history must
    survive the deletion of the user or record it refers to.
    """

    __tablename__ = "audit_logs"

    actor_type: Mapped[ActorType] = mapped_column(enum_column_type(ActorType, "audit_actor_type"))
    actor_id: Mapped[uuid.UUID | None] = mapped_column(index=True)
    action: Mapped[str] = mapped_column(String(100))
    entity_type: Mapped[str] = mapped_column(String(50))
    entity_id: Mapped[uuid.UUID | None]
    before: Mapped[dict[str, Any] | None]
    after: Mapped[dict[str, Any] | None]
    request_id: Mapped[str | None] = mapped_column(String(128))
    # Insertion order: entries written in one transaction (proposed, approved, executed)
    # can share a timestamp, and an audit trail must never show them out of order.
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))

    __table_args__ = (
        Index("ix_audit_logs_entity", "entity_type", "entity_id", "seq"),
        Index("ix_audit_logs_created_at", "created_at"),
    )
