"""A break is a mismatch with a name: which cell, what is missing, what is extra, what differs.

Breaks open and close from the cell statuses. Repair asks the vendor to send again, then the
next refresh rechecks. A break that survives its repair attempts stays open and raises an alert.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from callboard.db.session import affected
from callboard.log import correlation_id
from callboard.queue.jobs import enqueue

REPAIR_ATTEMPTS = 3
REPAIR_EVERY = timedelta(minutes=10)

_ANYTHING_TO_SYNC = """
SELECT EXISTS (
    SELECT 1 FROM app.figure_status
    WHERE kind = :kind AND day = ANY(CAST(:days AS date[])) AND status = 'mismatch'
) OR EXISTS (
    SELECT 1 FROM app.reconciliation_breaks
    WHERE kind = :kind AND day = ANY(CAST(:days AS date[])) AND state <> 'closed'
)
"""

_OPEN = """
INSERT INTO app.reconciliation_breaks
    (kind, creator_id, account_id, day, sub_key, state, opened_at, correlation_id)
SELECT f.kind, f.creator_id, f.account_id, f.day, f.sub_key, 'open', :now, :correlation_id
FROM app.figure_status f
WHERE f.kind = :kind AND f.day = ANY(CAST(:days AS date[])) AND f.status = 'mismatch'
ON CONFLICT (kind, creator_id, COALESCE(account_id, 0), day, sub_key)
    WHERE state <> 'closed' DO NOTHING
"""

_CLOSE = """
UPDATE app.reconciliation_breaks b
SET state = 'closed', closed_at = :now
FROM app.figure_status f
WHERE b.kind = :kind AND b.day = ANY(CAST(:days AS date[])) AND b.state <> 'closed'
  AND f.kind = b.kind AND f.creator_id = b.creator_id
  AND COALESCE(f.account_id, 0) = COALESCE(b.account_id, 0)
  AND f.day = b.day AND f.sub_key = b.sub_key
  AND f.status = 'verified'
"""

# What exactly differs, by event id, for every break on these days that is still open.
_REVENUE_DETAIL = """
UPDATE app.reconciliation_breaks b SET
    missing_ids = COALESCE((
        SELECT jsonb_agg(l.event_id ORDER BY l.event_id)
        FROM app.statement_lines l
        JOIN app.statements s ON s.id = l.statement_id AND s.current
        LEFT JOIN app.revenue_events e ON e.event_id = l.event_id
        WHERE s.day = b.day AND l.creator_id = b.creator_id AND l.type = b.sub_key
          AND e.id IS NULL
    ), '[]'::jsonb),
    extra_ids = COALESCE((
        SELECT jsonb_agg(e.event_id ORDER BY e.event_id)
        FROM app.revenue_events e
        WHERE e.day = b.day AND e.creator_id = b.creator_id AND e.type = b.sub_key
          AND NOT EXISTS (
              SELECT 1 FROM app.statement_lines l
              JOIN app.statements s ON s.id = l.statement_id AND s.current
              WHERE l.event_id = e.event_id
          )
    ), '[]'::jsonb),
    amount_diffs = COALESCE((
        SELECT jsonb_agg(jsonb_build_object(
            'event_id', e.event_id, 'ours', e.gross_cents, 'theirs', l.gross_cents)
            ORDER BY e.event_id)
        FROM app.revenue_events e
        JOIN app.statement_lines l ON l.event_id = e.event_id
        JOIN app.statements s ON s.id = l.statement_id AND s.current
        WHERE e.day = b.day AND e.creator_id = b.creator_id AND e.type = b.sub_key
          AND e.gross_cents <> l.gross_cents
    ), '[]'::jsonb)
WHERE b.kind = 'revenue' AND b.day = ANY(CAST(:days AS date[])) AND b.state <> 'closed'
"""

_CLICK_DETAIL = """
UPDATE app.reconciliation_breaks b
SET amount_diffs = jsonb_build_array(jsonb_build_object('ours', f.value, 'theirs', f.control_count))
FROM app.figure_status f
WHERE b.kind = 'clicks' AND b.day = ANY(CAST(:days AS date[])) AND b.state <> 'closed'
  AND f.kind = 'clicks' AND f.account_id = b.account_id AND f.day = b.day
"""

_REPAIR_JOB = {"revenue": "request_redelivery", "clicks": "request_click_replay"}
_INTEGRATION = {"revenue": "subscriptions", "clicks": "links"}


def sync_breaks(db: Session, kind: str, days: Iterable[date], now: datetime) -> None:
    """Bring the breaks in line with the cells, then ask for a repair where one is due."""
    wanted = sorted(set(days))
    if not wanted:
        return
    params = {"kind": kind, "days": wanted, "now": now, "correlation_id": correlation_id.get()}
    if not db.execute(text(_ANYTHING_TO_SYNC), {"kind": kind, "days": wanted}).scalar():
        return  # the usual case: every cell agrees and no break is open
    db.execute(text(_OPEN), params)
    db.execute(text(_CLOSE), params)
    db.execute(text(_REVENUE_DETAIL if kind == "revenue" else _CLICK_DETAIL), {"days": wanted})
    request_repairs(db, kind, now)


def request_repairs(db: Session, kind: str, now: datetime) -> None:
    """One repair job per day that has a break waiting in the open state."""
    days = db.execute(
        text(
            "SELECT DISTINCT day FROM app.reconciliation_breaks "
            "WHERE kind = :kind AND state = 'open' ORDER BY day"
        ),
        {"kind": kind},
    ).scalars()
    for day in days:
        enqueue(
            db,
            type=_REPAIR_JOB[kind],
            now=now,
            payload={"day": day.isoformat()},
            dedupe_key=f"repair:{kind}:{day}",
            integration=_INTEGRATION[kind],
        )


def mark_repair_requested(db: Session, kind: str, day: date, now: datetime) -> None:
    db.execute(
        text(
            """
            UPDATE app.reconciliation_breaks
            SET state = 'repair_requested', repair_attempts = repair_attempts + 1,
                last_repair_at = :now
            WHERE kind = :kind AND day = :day AND state = 'open'
            """
        ),
        {"kind": kind, "day": day, "now": now},
    )


def mark_unrepairable(db: Session, day: date, event_ids: list[str]) -> None:
    """The vendor said it cannot send these events again. No further repair will help."""
    db.execute(
        text(
            """
            UPDATE app.reconciliation_breaks
            SET state = 'failed'
            WHERE kind = 'revenue' AND day = :day AND state <> 'closed'
              AND missing_ids ?| CAST(:ids AS text[])
            """
        ),
        {"day": day, "ids": event_ids},
    )


def retry_or_fail(db: Session, now: datetime) -> None:
    """A repair that did not close its break is tried again, three times in all, then the
    break is marked failed and left for a person."""
    db.execute(
        text(
            """
            UPDATE app.reconciliation_breaks
            SET state = CASE WHEN repair_attempts >= :attempts THEN 'failed' ELSE 'open' END
            WHERE state = 'repair_requested' AND last_repair_at <= :before
            """
        ),
        {"attempts": REPAIR_ATTEMPTS, "before": now - REPAIR_EVERY},
    )
    for kind in ("revenue", "clicks"):
        request_repairs(db, kind, now)


def reopen_failed(db: Session, now: datetime, break_id: int | None = None) -> int:
    """A person asks for another round of repair on breaks that were given up on."""
    result = db.execute(
        text(
            """
            UPDATE app.reconciliation_breaks
            SET state = 'open', repair_attempts = 0
            WHERE state = 'failed' AND (CAST(:id AS bigint) IS NULL OR id = :id)
            """
        ),
        {"id": break_id},
    )
    for kind in ("revenue", "clicks"):
        request_repairs(db, kind, now)
    return affected(result)
