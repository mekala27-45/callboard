"""Turns schedules into jobs. One tick loop, guarded by an advisory lock."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from callboard.context import Context
from callboard.db import models as m
from callboard.db.state import set_state
from callboard.domain.days import cron_next
from callboard.log import correlation_id, new_correlation_id
from callboard.queue.jobs import enqueue

SCHEDULER_LOCK = 81500103


def enqueue_schedule(db: Session, schedule: m.Schedule, now: datetime) -> int | None:
    """One waiting job per schedule at most. If the last one has not started, nothing is added."""
    token = correlation_id.set(new_correlation_id())
    try:
        return enqueue(
            db,
            type=schedule.job_type,
            now=now,
            payload={**schedule.payload, "schedule": schedule.name},
            dedupe_key=f"schedule:{schedule.name}",
            integration=schedule.integration,
        )
    finally:
        correlation_id.reset(token)


def tick(ctx: Context) -> int:
    """Enqueue every schedule that is due and move each to its next time after now.

    Moving to the next time after now, not after the missed time, is what makes a schedule
    that was missed during downtime run once and not once per missed tick.
    """
    now = ctx.clock.now()
    with ctx.sessions.begin() as db:
        locked = db.execute(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": SCHEDULER_LOCK})
        if not locked.scalar():
            return 0
        due = db.scalars(
            select(m.Schedule)
            .where(m.Schedule.enabled, m.Schedule.next_run_at <= now)
            .order_by(m.Schedule.next_run_at, m.Schedule.id)
            .with_for_update()
        ).all()
        for schedule in due:
            enqueue_schedule(db, schedule, now)
            schedule.last_enqueued_at = now
            schedule.next_run_at = cron_next(schedule.cron, now, schedule.timezone)
        set_state(db, "scheduler_tick", {"at": now.isoformat(), "enqueued": len(due)}, now)
        return len(due)
