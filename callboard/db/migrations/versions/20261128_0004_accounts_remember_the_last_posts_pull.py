"""accounts remember the last posts pull

Revision ID: 0004
Revises: 0003
Create Date: 2026-11-28 13:52:42

posts_complete_through is the vendor's clock: how far the vendor says we have seen. A job
that resumes after a wait also needs our own clock, to skip the accounts it already finished.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "accounts", sa.Column("posts_pulled_at", sa.DateTime(timezone=True)), schema="app"
    )


def downgrade() -> None:
    op.drop_column("accounts", "posts_pulled_at", schema="app")
