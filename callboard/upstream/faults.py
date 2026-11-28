"""Fault switches. Each one is per integration, has a strength and a duration, and clears
itself after ten minutes at most."""

from __future__ import annotations

import hashlib
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from callboard.domain.days import day_close, local_day
from callboard.domain.terms import SOCIAL_KINDS, IntegrationKind
from callboard.upstream.models import Fault, StatementPublication, Token

MAX_MINUTES = 10
STATEMENT_LAG = timedelta(hours=2)


class FaultKind(StrEnum):
    DUPLICATES = "duplicates"
    DROPS = "drops"
    REORDER = "reorder"
    DELAY = "delay"
    RATE_LIMIT_STORM = "rate_limit_storm"
    TOKEN_EXPIRY = "token_expiry"
    PARTIAL_FAILURE = "partial_failure"
    SCHEMA_CHANGE = "schema_change"
    DOWNTIME = "downtime"
    LATE_STATEMENT = "late_statement"
    PORTAL_CHANGE = "portal_change"


_EVERYWHERE = frozenset(kind.value for kind in IntegrationKind)
_WEBHOOKS = frozenset({"subscriptions", "links"})
_PAGED = frozenset({*(kind.value for kind in SOCIAL_KINDS), "links"})
APPLIES_TO: dict[FaultKind, frozenset[str]] = {
    FaultKind.DUPLICATES: _EVERYWHERE,
    FaultKind.DROPS: _EVERYWHERE,
    FaultKind.REORDER: _WEBHOOKS,
    FaultKind.DELAY: _WEBHOOKS,
    FaultKind.RATE_LIMIT_STORM: _EVERYWHERE,
    FaultKind.TOKEN_EXPIRY: _EVERYWHERE,
    FaultKind.PARTIAL_FAILURE: _PAGED,
    FaultKind.SCHEMA_CHANGE: _EVERYWHERE,
    FaultKind.DOWNTIME: _EVERYWHERE,
    FaultKind.LATE_STATEMENT: frozenset({"subscriptions"}),
    FaultKind.PORTAL_CHANGE: frozenset({"subscriptions"}),
}
# Share of events a fault touches, by strength.
HIT_RATE = {1: 0.3, 2: 0.6, 3: 1.0}


class FaultRefused(ValueError):
    pass


def open_fault(
    db: Session,
    *,
    integration: str,
    kind: str,
    strength: int,
    minutes: float,
    params: dict[str, Any],
    now: datetime,
    created_by: str,
) -> Fault:
    try:
        fault_kind = FaultKind(kind)
    except ValueError as exc:
        raise FaultRefused(f"There is no fault named {kind}.") from exc
    if integration not in APPLIES_TO[fault_kind]:
        raise FaultRefused(f"The {kind} fault does not apply to {integration}.")
    if strength not in HIT_RATE:
        raise FaultRefused("Strength is 1, 2 or 3.")
    if not 0 < minutes <= MAX_MINUTES:
        raise FaultRefused(f"A fault lasts between a moment and {MAX_MINUTES} minutes.")
    fault = Fault(
        integration=integration,
        kind=fault_kind,
        strength=strength,
        params=params,
        starts_at=now,
        ends_at=now + timedelta(minutes=minutes),
        created_by=created_by,
    )
    db.add(fault)
    db.flush()
    if fault_kind is FaultKind.TOKEN_EXPIRY:
        db.execute(update(Token).where(Token.integration == integration).values(revoked=True))
    if fault_kind is FaultKind.LATE_STATEMENT:
        _postpone_next_statement(db, now, hours=float(params.get("hours", 3)))
    return fault


def _postpone_next_statement(db: Session, now: datetime, hours: float) -> None:
    """Move the next statement that is not out yet. Usually the one for yesterday."""
    day = local_day(now) - timedelta(days=1)
    while publish_time(db, day) <= now:
        day += timedelta(days=1)
    moved = publish_time(db, day) + timedelta(hours=hours)
    row = db.get(StatementPublication, day)
    if row is None:
        db.add(StatementPublication(day=day, publish_at=moved))
    else:
        row.publish_at = moved


def publish_time(db: Session, day: Any) -> datetime:
    row = db.get(StatementPublication, day)
    return row.publish_at if row else day_close(day) + STATEMENT_LAG


def clear_fault(db: Session, fault_id: int, now: datetime) -> Fault | None:
    fault = db.get(Fault, fault_id)
    if fault is not None and fault.cleared_at is None and now < fault.ends_at:
        fault.cleared_at = now
    return fault


def active(db: Session, integration: str, kind: FaultKind, at: datetime) -> Fault | None:
    return db.scalars(
        select(Fault)
        .where(
            Fault.integration == integration,
            Fault.kind == kind,
            Fault.starts_at <= at,
            Fault.ends_at > at,
            or_(Fault.cleared_at.is_(None), Fault.cleared_at > at),
        )
        .order_by(Fault.id.desc())
        .limit(1)
    ).first()


def active_all(db: Session, integration: str, at: datetime) -> dict[FaultKind, Fault]:
    """Every fault that is on for one integration right now, in one query."""
    rows = db.scalars(
        select(Fault)
        .where(
            Fault.integration == integration,
            Fault.starts_at <= at,
            Fault.ends_at > at,
            or_(Fault.cleared_at.is_(None), Fault.cleared_at > at),
        )
        .order_by(Fault.id)
    )
    return {FaultKind(row.kind): row for row in rows}


def overlapping(db: Session, integration: str, start: datetime, end: datetime) -> list[Fault]:
    """Faults that were on at any moment of a time range. The emitter checks each event's own
    time against these, so the outcome does not depend on how often the emitter runs."""
    return list(
        db.scalars(
            select(Fault).where(
                Fault.integration == integration, Fault.starts_at <= end, Fault.ends_at > start
            )
        )
    )


def on_at(faults: list[Fault], kind: FaultKind, at: datetime) -> Fault | None:
    for fault in faults:
        ended = min(fault.ends_at, fault.cleared_at) if fault.cleared_at else fault.ends_at
        if fault.kind == kind and fault.starts_at <= at < ended:
            return fault
    return None


def roll(fault: Fault, key: str) -> float:
    """A repeatable number in [0, 1) for one fault and one subject."""
    digest = hashlib.sha256(f"{fault.id}|{key}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def hits(fault: Fault, key: str) -> bool:
    return roll(fault, key) < HIT_RATE[fault.strength]
