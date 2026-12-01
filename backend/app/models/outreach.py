import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Index, Numeric, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type
from app.models.enums import DraftStatus, EmailTone, EmailType

if TYPE_CHECKING:
    from app.models.lead import Lead


class SalesPlaybook(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "sales_playbooks"

    name: Mapped[str] = mapped_column(String(100), unique=True)
    is_default: Mapped[bool] = mapped_column(default=False)
    product_name: Mapped[str] = mapped_column(String(100))
    product_description: Mapped[str] = mapped_column(Text)
    value_propositions: Mapped[list[Any]] = mapped_column(default=list)
    target_personas: Mapped[list[Any]] = mapped_column(default=list)
    objection_handling: Mapped[list[Any]] = mapped_column(default=list)
    tone_guidelines: Mapped[str | None] = mapped_column(Text)

    __table_args__ = (
        Index(
            "uq_sales_playbooks_single_default",
            "is_default",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )


class OutreachDraft(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """An AI-generated (and possibly user-edited) email draft.

    Regenerating creates a new row pointing at its `parent_id`, so earlier versions are
    kept. There is deliberately no "sent" status: the system never sends email.
    """

    __tablename__ = "outreach_drafts"

    lead_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("leads.id", ondelete="CASCADE"), index=True
    )
    email_type: Mapped[EmailType] = mapped_column(enum_column_type(EmailType, "draft_email_type"))
    tone: Mapped[EmailTone] = mapped_column(enum_column_type(EmailTone, "draft_tone"))
    subject: Mapped[str] = mapped_column(String(300))
    body: Mapped[str] = mapped_column(Text)
    # Each entry: {"fact": ..., "source": "company.description" | "lead.job_title" | ...}
    personalization_facts: Mapped[list[Any]] = mapped_column(default=list)
    grounding_report: Mapped[dict[str, Any] | None]
    rationale: Mapped[str | None] = mapped_column(Text)
    # Salesperson-supplied context the draft was generated with; reused on regeneration.
    product_notes: Mapped[str | None] = mapped_column(Text)
    status: Mapped[DraftStatus] = mapped_column(
        enum_column_type(DraftStatus, "draft_status"), default=DraftStatus.DRAFT, index=True
    )
    version: Mapped[int] = mapped_column(default=1)
    parent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("outreach_drafts.id", ondelete="SET NULL")
    )
    is_user_edited: Mapped[bool] = mapped_column(default=False)

    model: Mapped[str | None] = mapped_column(String(100))
    prompt_version: Mapped[str | None] = mapped_column(String(50))
    input_tokens: Mapped[int | None]
    output_tokens: Mapped[int | None]
    cost_usd: Mapped[Decimal | None] = mapped_column(Numeric(12, 6))

    created_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    agent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agent_runs.id", ondelete="SET NULL")
    )
    approved_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[datetime | None]

    lead: Mapped["Lead"] = relationship(lazy="raise")
