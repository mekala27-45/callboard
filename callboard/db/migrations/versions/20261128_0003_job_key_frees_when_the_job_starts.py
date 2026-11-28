"""job key frees when the job starts

Revision ID: 0003
Revises: 0002
Create Date: 2026-11-28 14:05:00

The first index kept a dedupe key taken while its job was running. A request that arrived
during the run was then dropped, and the running job could already have read the older state.
Now only a waiting job holds its key: at most one waiting and one running per key.
"""

from __future__ import annotations

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("DROP INDEX app.uq_jobs_dedupe_key")
    op.execute(
        "CREATE UNIQUE INDEX uq_jobs_dedupe_key ON app.jobs (dedupe_key) WHERE status = 'queued'"
    )


def downgrade() -> None:
    op.execute("DROP INDEX app.uq_jobs_dedupe_key")
    op.execute(
        "CREATE UNIQUE INDEX uq_jobs_dedupe_key ON app.jobs (dedupe_key) "
        "WHERE status IN ('queued', 'running')"
    )
