"""the rows of the legacy report

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-29 00:20:00

The legacy morning report kept its history in a SQLite file. The backfill moves those rows
here as they were, with the day the old script filed each one under. Nothing reads this table
to compute a figure. It is the record of what the old report was made from.

Only an addition, so the release before this one keeps working beside it.
"""

from __future__ import annotations

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

TABLES = """
CREATE TABLE app.legacy_sales (
    legacy_rowid BIGINT NOT NULL,
    event_id TEXT NOT NULL,
    creator_ref TEXT NOT NULL,
    kind TEXT NOT NULL,
    gross_cents BIGINT NOT NULL,
    fee_cents BIGINT NOT NULL,
    net_cents BIGINT NOT NULL,
    legacy_day DATE NOT NULL,
    loaded_at TEXT NOT NULL,
    CONSTRAINT pk_legacy_sales PRIMARY KEY (legacy_rowid)
);
CREATE INDEX ix_legacy_sales_legacy_day ON app.legacy_sales (legacy_day);
"""


def upgrade() -> None:
    op.execute(TABLES)


def downgrade() -> None:
    op.execute("DROP TABLE app.legacy_sales;")
