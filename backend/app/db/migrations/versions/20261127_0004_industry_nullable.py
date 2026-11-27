"""Allow companies.industry to be unknown.

Imported companies without an industry were previously given a placeholder value, which
looked like real data to filters and scoring. Downgrading restores NOT NULL, so it fails
while any company still has no industry; set one first.

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-27
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.alter_column("companies", "industry", existing_type=sa.VARCHAR(length=100), nullable=True)


def downgrade() -> None:
    op.alter_column("companies", "industry", existing_type=sa.VARCHAR(length=100), nullable=False)
