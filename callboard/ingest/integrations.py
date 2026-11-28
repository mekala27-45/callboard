"""What we know about each integration: its state, its last good pull, its last error.

Every function here commits in its own short transaction. A failed job rolls its work back,
and the fact that the vendor refused us must not be rolled back with it.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from callboard.context import Context
from callboard.db import models as m
from callboard.domain.terms import IntegrationState


def _row(db: Session, kind: str) -> m.Integration:
    return db.scalars(
        select(m.Integration).where(m.Integration.kind == kind).with_for_update()
    ).one()


def note_success(ctx: Context, kind: str) -> None:
    now = ctx.clock.now()
    with ctx.sessions.begin() as db:
        row = _row(db, kind)
        row.last_attempt_at = now
        row.last_success_at = now
        row.last_error = None
        row.consecutive_failures = 0
        row.throttled_until = None
        if row.state == IntegrationState.DEGRADED:
            row.state = IntegrationState.OK


def note_failure(ctx: Context, kind: str, error: str) -> None:
    now = ctx.clock.now()
    with ctx.sessions.begin() as db:
        row = _row(db, kind)
        row.last_attempt_at = now
        row.last_error = error[:300]
        row.consecutive_failures += 1
        if row.state == IntegrationState.OK:
            row.state = IntegrationState.DEGRADED


def note_throttled(ctx: Context, kind: str, until: datetime) -> None:
    """Being told to wait is not a failure. The integration stays in its state."""
    with ctx.sessions.begin() as db:
        row = _row(db, kind)
        row.last_attempt_at = ctx.clock.now()
        row.throttled_until = until


def note_reconnect_needed(ctx: Context, kind: str, error: str) -> None:
    now = ctx.clock.now()
    with ctx.sessions.begin() as db:
        row = _row(db, kind)
        row.last_attempt_at = now
        row.last_error = error[:300]
        row.consecutive_failures += 1
        row.state = IntegrationState.NEEDS_RECONNECT
        row.token_cipher = None
        row.token_expires_at = None


def store_token(ctx: Context, kind: str, cipher: str, expires_at: datetime) -> None:
    with ctx.sessions.begin() as db:
        row = _row(db, kind)
        row.token_cipher = cipher
        row.token_expires_at = expires_at


def mark_connected(ctx: Context, kind: str) -> None:
    with ctx.sessions.begin() as db:
        row = _row(db, kind)
        row.state = IntegrationState.OK
        row.last_error = None
        row.consecutive_failures = 0
