"""Store the salesperson's product notes on outreach drafts.

Regeneration reuses the notes a draft was written with unless new ones are given.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-02
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006"
down_revision: str | None = "0005"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("outreach_drafts", sa.Column("product_notes", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("outreach_drafts", "product_notes")
