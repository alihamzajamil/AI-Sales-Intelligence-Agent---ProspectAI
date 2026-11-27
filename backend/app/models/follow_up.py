import uuid
from datetime import date, datetime
from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type
from app.models.enums import Origin, TaskPriority, TaskStatus

if TYPE_CHECKING:
    from app.models.lead import Lead
    from app.models.user import User


class FollowUpTask(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "follow_up_tasks"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), index=True
    )
    title: Mapped[str] = mapped_column(String(200))
    notes: Mapped[str | None] = mapped_column(Text)
    due_date: Mapped[date]
    priority: Mapped[TaskPriority] = mapped_column(
        enum_column_type(TaskPriority, "task_priority"), default=TaskPriority.MEDIUM
    )
    status: Mapped[TaskStatus] = mapped_column(
        enum_column_type(TaskStatus, "task_status"), default=TaskStatus.OPEN
    )
    assignee_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    origin: Mapped[Origin] = mapped_column(enum_column_type(Origin, "task_origin"))
    completed_at: Mapped[datetime | None]

    lead: Mapped["Lead"] = relationship(lazy="raise")
    assignee: Mapped["User | None"] = relationship(foreign_keys=[assignee_id], lazy="raise")

    __table_args__ = (
        # Serves the main task list: "my open tasks, soonest first".
        Index("ix_follow_up_tasks_assignee_status_due", "assignee_id", "status", "due_date"),
    )
