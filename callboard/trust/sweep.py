"""Statuses that change because time passed, not because data arrived.

A day becomes a mismatch when its grace period ends. A snapshot becomes stale when it has
not been refreshed for 26 hours. Nothing writes those moments, so a sweep looks for them.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import text
from sqlalchemy.orm import Session

from callboard.db.state import history_start
from callboard.domain.days import closed_days, local_day
from callboard.queue.worker import Run, handler
from callboard.trust import breaks, cells

RECENT_DAYS = 4
LOOK_BACK = timedelta(days=14)


def _undecided(db: Session, kind: str, today: date, statuses: tuple[str, ...]) -> list[date]:
    return list(
        db.scalars(
            text(
                """
                SELECT DISTINCT day FROM app.figure_status
                WHERE kind = :kind AND status = ANY(:statuses)
                  AND day < :today AND day >= :since
                """
            ),
            {
                "kind": kind,
                "statuses": list(statuses),
                "today": today,
                "since": today - LOOK_BACK,
            },
        )
    )


def sweep(db: Session, now: datetime) -> None:
    today = local_day(now)
    first = history_start(db)
    recent = [d for d in closed_days(now, RECENT_DAYS) if d >= first]

    days = sorted(set(recent) | set(_undecided(db, "revenue", today, ("unverified",))))
    cells.lock_days(db, "revenue", days)
    cells.refresh_revenue(db, days, now)
    breaks.sync_breaks(db, "revenue", days, now)
    db.commit()

    days = sorted(set(recent) | set(_undecided(db, "clicks", today, ("unverified",))))
    cells.lock_days(db, "clicks", days)
    cells.refresh_clicks(db, days, now)
    breaks.sync_breaks(db, "clicks", days, now)
    db.commit()

    days = sorted(set(recent) | set(_undecided(db, "social", today, ("unverified", "stale"))))
    cells.refresh_social(db, days, now)
    breaks.retry_or_fail(db, now)
    db.commit()


@handler("sweep_figures")
def sweep_figures(run: Run) -> None:
    sweep(run.db, run.now())
