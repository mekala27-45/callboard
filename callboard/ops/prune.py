"""Keeps the operational tables from growing without end. The audit log is never pruned."""

from __future__ import annotations

from datetime import timedelta

from sqlalchemy import text

from callboard.db.session import affected
from callboard.queue.worker import Run, handler

KEEP_PAYLOADS = timedelta(days=14)
KEEP_RUNS = timedelta(days=14)
KEEP_JOBS = timedelta(days=7)
KEEP_SESSIONS = timedelta(days=1)


@handler("prune")
def prune(run: Run) -> None:
    db = run.db
    now = run.now()
    steps = (
        # A processed delivery keeps its row and its hash. Only the body goes.
        (
            "UPDATE app.inbox SET payload = NULL "
            "WHERE processed_at < :before AND payload IS NOT NULL AND error IS NULL",
            now - KEEP_PAYLOADS,
        ),
        ("DELETE FROM app.job_runs WHERE started_at < :before", now - KEEP_RUNS),
        (
            "DELETE FROM app.jobs WHERE status = 'done' AND finished_at < :before",
            now - KEEP_JOBS,
        ),
        ("DELETE FROM app.sessions WHERE expires_at < :before", now - KEEP_SESSIONS),
        ("DELETE FROM app.sign_in_attempts WHERE at < :before", now - KEEP_SESSIONS),
    )
    for statement, before in steps:
        result = db.execute(text(statement), {"before": before})
        run.rows_written += affected(result)
