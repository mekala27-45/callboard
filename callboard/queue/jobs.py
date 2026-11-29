"""A small Postgres queue: SKIP LOCKED claims, leases, backoff with jitter, a visible dead end."""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from callboard.db.session import affected
from callboard.domain.terms import JobStatus
from callboard.log import correlation_id, new_correlation_id

BACKOFF_BASE = timedelta(seconds=15)
BACKOFF_CAP = timedelta(minutes=10)


@dataclass(frozen=True)
class Claimed:
    id: int
    type: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    correlation_id: str
    integration: str | None
    created_at: datetime


def backoff(attempt: int, jitter: float) -> timedelta:
    """Wait longer after each failure, up to a cap. `jitter` in [0, 1) spreads retries out so
    jobs that failed together do not all come back together."""
    seconds = min(
        BACKOFF_CAP.total_seconds(), BACKOFF_BASE.total_seconds() * 2 ** max(attempt - 1, 0)
    )
    return timedelta(seconds=seconds * (1 + 0.25 * jitter))


def runs_in_flight(db: Session, now: datetime) -> set[int]:
    """The run rows of work that is going on right now. A run row is opened as failed, so
    that a crash leaves a true record. Until the work ends the row is not a failure: its
    job is still held by a worker whose lease has not run out."""
    rows = db.execute(
        text(
            """
            SELECT r.id FROM app.job_runs r JOIN app.jobs j ON j.id = r.job_id
            WHERE j.status = 'running' AND j.lease_until > :now
              AND r.attempt = j.attempts AND r.status = 'failed' AND r.ended_at = r.started_at
            """
        ),
        {"now": now},
    )
    return {row.id for row in rows}


def enqueue(
    db: Session,
    *,
    type: str,
    now: datetime,
    payload: dict[str, Any] | None = None,
    run_after: datetime | None = None,
    dedupe_key: str | None = None,
    integration: str | None = None,
    max_attempts: int = 5,
) -> int | None:
    """Add a job. With a dedupe key, nothing is added while a job with that key is waiting.

    The job carries the correlation id of whatever caused it: a delivery, a schedule, a click.
    """
    row = db.execute(
        text(
            """
            INSERT INTO app.jobs
                (type, payload, run_after, dedupe_key, integration, max_attempts,
                 correlation_id, created_at)
            VALUES
                (:type, CAST(:payload AS jsonb), :run_after, :dedupe_key, :integration,
                 :max_attempts, :correlation_id, :now)
            ON CONFLICT (dedupe_key) WHERE status = 'queued' DO NOTHING
            RETURNING id
            """
        ),
        {
            "type": type,
            "payload": json.dumps(payload or {}),
            "run_after": run_after or now,
            "dedupe_key": dedupe_key,
            "integration": integration,
            "max_attempts": max_attempts,
            "correlation_id": correlation_id.get() or new_correlation_id(),
            "now": now,
        },
    ).first()
    return int(row[0]) if row else None


def claim(db: Session, *, now: datetime, worker: str, lease: timedelta) -> Claimed | None:
    """Take the next job that is due, or one whose worker stopped renewing its lease.

    SKIP LOCKED lets several workers ask at once without waiting on each other and without
    two of them getting the same job.
    """
    # A job whose lease ran out on its last attempt has nobody left to finish it.
    db.execute(
        text(
            """
            UPDATE app.jobs
            SET status = 'dead', finished_at = :now, lease_until = NULL,
                last_error = COALESCE(last_error, 'The worker stopped and no attempts are left.')
            WHERE status = 'running' AND lease_until < :now AND attempts >= max_attempts
            """
        ),
        {"now": now},
    )
    row = db.execute(
        text(
            """
            UPDATE app.jobs
            SET status = 'running', attempts = attempts + 1,
                lease_until = :lease_until, leased_by = :worker
            WHERE id = (
                SELECT id FROM app.jobs
                WHERE (status = 'queued' AND run_after <= :now)
                   OR (status = 'running' AND lease_until < :now)
                ORDER BY run_after, id
                FOR UPDATE SKIP LOCKED
                LIMIT 1
            )
            RETURNING id, type, payload, attempts, max_attempts, correlation_id, integration,
                      created_at
            """
        ),
        {"now": now, "lease_until": now + lease, "worker": worker},
    ).first()
    if row is None:
        return None
    return Claimed(
        id=row.id,
        type=row.type,
        payload=dict(row.payload),
        attempts=row.attempts,
        max_attempts=row.max_attempts,
        correlation_id=row.correlation_id,
        integration=row.integration,
        created_at=row.created_at,
    )


def renew(db: Session, job_id: int, *, worker: str, now: datetime, lease: timedelta) -> bool:
    """Keep the lease alive during long work. False means another worker has taken the job."""
    result = db.execute(
        text(
            """
            UPDATE app.jobs SET lease_until = :lease_until
            WHERE id = :id AND status = 'running' AND leased_by = :worker
            """
        ),
        {"id": job_id, "worker": worker, "lease_until": now + lease},
    )
    return affected(result) > 0


def complete(db: Session, job: Claimed, *, now: datetime, note: str | None = None) -> None:
    db.execute(
        text(
            """
            UPDATE app.jobs
            SET status = 'done', finished_at = :now, lease_until = NULL, last_error = :note
            WHERE id = :id
            """
        ),
        {"id": job.id, "now": now, "note": note},
    )


def _requeue(db: Session, job: Claimed, *, run_after: datetime, attempts: int, error: str) -> None:
    try:
        with db.begin_nested():
            db.execute(
                text(
                    """
                    UPDATE app.jobs
                    SET status = 'queued', run_after = :run_after, attempts = :attempts,
                        lease_until = NULL, last_error = :error
                    WHERE id = :id
                    """
                ),
                {"id": job.id, "run_after": run_after, "attempts": attempts, "error": error},
            )
    except IntegrityError:
        # A newer job with the same key is already waiting. It will do this work.
        db.execute(
            text(
                """
                UPDATE app.jobs
                SET status = 'done', lease_until = NULL,
                    last_error = 'Superseded by a newer job with the same key.'
                WHERE id = :id
                """
            ),
            {"id": job.id},
        )


def fail(db: Session, job: Claimed, *, error: str, now: datetime, jitter: float) -> JobStatus:
    """Back off and try again, or stop when the attempts are used up. A dead job stays visible."""
    if job.attempts >= job.max_attempts:
        db.execute(
            text(
                """
                UPDATE app.jobs
                SET status = 'dead', finished_at = :now, lease_until = NULL, last_error = :error
                WHERE id = :id
                """
            ),
            {"id": job.id, "now": now, "error": error},
        )
        return JobStatus.DEAD
    wait = backoff(job.attempts, jitter)
    _requeue(db, job, run_after=now + wait, attempts=job.attempts, error=error)
    return JobStatus.QUEUED


def defer(db: Session, job: Claimed, *, until: datetime, reason: str) -> None:
    """Put the job back without counting a failure. Used when a vendor asks us to wait."""
    _requeue(db, job, run_after=until, attempts=job.attempts - 1, error=reason)


def hold_integration(db: Session, integration: str, *, until: datetime) -> None:
    """A vendor said wait. Every waiting job for that vendor waits with it."""
    db.execute(
        text(
            """
            UPDATE app.jobs SET run_after = :until
            WHERE status = 'queued' AND integration = :integration AND run_after < :until
            """
        ),
        {"integration": integration, "until": until},
    )


def replay(db: Session, job_id: int, *, now: datetime) -> bool:
    """A person sends a dead job round again."""
    result = db.execute(
        text(
            """
            UPDATE app.jobs
            SET status = 'queued', attempts = 0, run_after = :now, finished_at = NULL,
                last_error = NULL
            WHERE id = :id AND status = 'dead'
            """
        ),
        {"id": job_id, "now": now},
    )
    return affected(result) > 0
