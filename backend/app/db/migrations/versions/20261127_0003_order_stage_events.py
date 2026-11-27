"""Add an insertion-order column to lead_stage_events.

created_at can't order events written in the same transaction (Postgres now() is the
transaction start time), so pipeline history is ordered by (created_at, seq). Existing
rows are numbered in their current physical order when the identity column is added.

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "lead_stage_events",
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
    )
    op.drop_index(op.f("ix_lead_stage_events_lead_id_created_at"), table_name="lead_stage_events")
    op.create_index(
        "ix_lead_stage_events_lead_id_created_at",
        "lead_stage_events",
        ["lead_id", "created_at", "seq"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_lead_stage_events_lead_id_created_at", table_name="lead_stage_events")
    op.create_index(
        op.f("ix_lead_stage_events_lead_id_created_at"),
        "lead_stage_events",
        ["lead_id", "created_at"],
        unique=False,
    )
    op.drop_column("lead_stage_events", "seq")
