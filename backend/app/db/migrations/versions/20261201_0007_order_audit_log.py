"""Add an insertion-order column to audit_logs.

Entries written in one transaction share Postgres' now() timestamp, so an approval's
history (proposed, approved, executed) could be listed out of order. Existing rows are
numbered in their current physical order.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0007"
down_revision: str | None = "0006"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "audit_logs", sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False)
    )
    op.drop_index(op.f("ix_audit_logs_entity"), table_name="audit_logs")
    op.create_index(
        "ix_audit_logs_entity", "audit_logs", ["entity_type", "entity_id", "seq"], unique=False
    )


def downgrade() -> None:
    op.drop_index("ix_audit_logs_entity", table_name="audit_logs")
    op.create_index(
        op.f("ix_audit_logs_entity"), "audit_logs", ["entity_type", "entity_id"], unique=False
    )
    op.drop_column("audit_logs", "seq")
