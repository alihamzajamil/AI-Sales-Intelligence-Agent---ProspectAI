"""Record data coverage and AI failure reasons on lead scores.

Both columns are nullable: scores written before this revision have no recorded value,
and inventing one would misrepresent them.

Revision ID: 0005
Revises: 0004
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0005"
down_revision: str | None = "0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("lead_scores", sa.Column("ai_error", sa.String(length=50), nullable=True))
    op.add_column("lead_scores", sa.Column("data_coverage", sa.Double(), nullable=True))


def downgrade() -> None:
    op.drop_column("lead_scores", "data_coverage")
    op.drop_column("lead_scores", "ai_error")
