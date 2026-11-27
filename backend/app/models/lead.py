import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, Identity, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, CreatedAtMixin, TimestampMixin, UUIDPrimaryKeyMixin, enum_column_type
from app.models.enums import LeadSource, LeadStage, Qualification, Seniority, StageChangeSource

if TYPE_CHECKING:
    from app.models.company import Company
    from app.models.user import User


class Lead(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A person at a company. Company-level attributes (industry, size, country, website,
    revenue, description) live on `Company` and are not duplicated here."""

    __tablename__ = "leads"

    first_name: Mapped[str] = mapped_column(String(100))
    last_name: Mapped[str] = mapped_column(String(100))
    job_title: Mapped[str] = mapped_column(String(200))
    seniority: Mapped[Seniority] = mapped_column(enum_column_type(Seniority, "lead_seniority"))
    department: Mapped[str | None] = mapped_column(String(100))
    email: Mapped[str] = mapped_column(String(320), unique=True)
    linkedin_url: Mapped[str | None] = mapped_column(String(500))
    company_id: Mapped[uuid.UUID] = mapped_column(
        # RESTRICT: deleting a company must be a deliberate decision about its leads.
        ForeignKey("companies.id", ondelete="RESTRICT"),
        index=True,
    )
    stage: Mapped[LeadStage] = mapped_column(
        enum_column_type(LeadStage, "lead_stage"), default=LeadStage.NEW, index=True
    )
    source: Mapped[LeadSource] = mapped_column(enum_column_type(LeadSource, "lead_source"))
    owner_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    notes: Mapped[str | None] = mapped_column(Text)
    last_contacted_at: Mapped[datetime | None]

    # Copied from the most recent `lead_scores` row so the leads table can be sorted and
    # filtered by score without a lateral join on every list query.
    latest_score: Mapped[int | None] = mapped_column(index=True)
    latest_qualification: Mapped[Qualification | None] = mapped_column(
        enum_column_type(Qualification, "lead_latest_qualification")
    )

    company: Mapped["Company"] = relationship(back_populates="leads", lazy="raise")
    owner: Mapped["User | None"] = relationship(lazy="raise")

    __table_args__ = (
        Index("ix_leads_created_at", "created_at"),
        # Plain-column trigram indexes rather than one on a concatenated full name: they
        # serve the same ILIKE searches (multi-word queries are split per word) and, unlike
        # expression indexes, Alembic can check them for drift.
        Index(
            "ix_leads_first_name_trgm",
            "first_name",
            postgresql_using="gin",
            postgresql_ops={"first_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_leads_last_name_trgm",
            "last_name",
            postgresql_using="gin",
            postgresql_ops={"last_name": "gin_trgm_ops"},
        ),
        Index(
            "ix_leads_email_trgm",
            "email",
            postgresql_using="gin",
            postgresql_ops={"email": "gin_trgm_ops"},
        ),
        CheckConstraint(
            "latest_score IS NULL OR latest_score BETWEEN 0 AND 100", name="latest_score_range"
        ),
    )


class LeadStageEvent(UUIDPrimaryKeyMixin, CreatedAtMixin, Base):
    """Append-only history of pipeline moves; the source for conversion statistics."""

    __tablename__ = "lead_stage_events"

    lead_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("leads.id", ondelete="CASCADE"))
    from_stage: Mapped[LeadStage | None] = mapped_column(
        enum_column_type(LeadStage, "stage_event_from_stage")
    )
    to_stage: Mapped[LeadStage] = mapped_column(enum_column_type(LeadStage, "stage_event_to_stage"))
    changed_by_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL")
    )
    source: Mapped[StageChangeSource] = mapped_column(
        enum_column_type(StageChangeSource, "stage_event_source")
    )
    # Insertion order. created_at alone can't order events: Postgres' now() is the
    # transaction start time, so moves made in one transaction share a timestamp.
    seq: Mapped[int] = mapped_column(BigInteger, Identity(always=True))

    __table_args__ = (
        Index("ix_lead_stage_events_lead_id_created_at", "lead_id", "created_at", "seq"),
        Index("ix_lead_stage_events_to_stage_created_at", "to_stage", "created_at"),
    )
