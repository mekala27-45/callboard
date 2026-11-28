"""Turns a stored delivery into rows. Idempotent: the same delivery, or the same event in
another delivery, changes nothing the second time."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from callboard.db import models as m
from callboard.db.session import affected
from callboard.domain.days import local_day
from callboard.domain.money import CURRENCY, net_of_fee, platform_fee
from callboard.ingest.payloads import LinkDelivery, SubscriptionDelivery, UnknownShape, guard
from callboard.ingest.quarantine import set_aside
from callboard.queue.worker import Run, handler
from callboard.trust import breaks, cells


class Unprocessable(Exception):
    """The shape is fine but a row breaks a rule, for example an unknown creator."""


@handler("process_delivery")
def process_delivery(run: Run) -> None:
    db = run.db
    inbox = db.get(m.InboxDelivery, run.job.payload["inbox_id"], with_for_update=True)
    if inbox is None or inbox.processed_at is not None or not inbox.signature_ok:
        return
    now = run.now()
    inbox.attempts += 1
    try:
        # A savepoint, so a batch that fails half way leaves nothing behind. Nothing partial.
        with db.begin_nested():
            if inbox.source == "subscriptions":
                _revenue(run, inbox, now)
            else:
                _clicks(run, inbox, now)
    except UnknownShape as problem:
        _quarantine(run, inbox, "schema", problem.problem, now)
    except (Unprocessable, IntegrityError) as problem:
        reason = str(getattr(problem, "orig", problem)).splitlines()[0]
        _quarantine(run, inbox, "processing", reason, now)
    else:
        inbox.error = None
    inbox.processed_at = now


def _quarantine(run: Run, inbox: m.InboxDelivery, kind: str, reason: str, now: datetime) -> None:
    set_aside(
        run.db,
        kind=kind,
        source=inbox.source,
        reference=f"inbox:{inbox.id}",
        payload=inbox.payload,
        reason=reason,
        now=now,
    )
    inbox.error = reason[:300]


def _revenue(run: Run, inbox: m.InboxDelivery, now: datetime) -> None:
    db = run.db
    delivery = guard(SubscriptionDelivery, inbox.payload, "subscription delivery")
    refs = {event.creator for event in delivery.events}
    creators = dict(
        db.execute(select(m.Creator.ref, m.Creator.id).where(m.Creator.ref.in_(refs))).all()
    )
    unknown = sorted(refs - set(creators))
    if unknown:
        raise Unprocessable(f"Unknown creator reference: {', '.join(unknown)}")

    rows: list[dict[str, Any]] = []
    for event in delivery.events:
        fee = platform_fee(event.gross_cents)
        rows.append(
            {
                "event_id": event.id,
                "creator_id": creators[event.creator],
                "type": event.type.value,
                "gross_cents": event.gross_cents,
                "fee_cents": fee,
                "net_cents": net_of_fee(event.gross_cents),
                "currency": CURRENCY,
                "fan_ref": event.fan,
                "occurred_at": event.occurred_at,
                # The day comes from when the sale happened, never from when it arrived.
                "day": local_day(event.occurred_at),
                "received_at": now,
                "inbox_id": inbox.id,
            }
        )
    days = {row["day"] for row in rows}
    cells.lock_days(db, "revenue", days)
    written = db.execute(
        text(
            """
            INSERT INTO app.revenue_events
                (event_id, creator_id, type, gross_cents, fee_cents, net_cents, currency,
                 fan_ref, occurred_at, day, received_at, inbox_id)
            VALUES
                (:event_id, :creator_id, :type, :gross_cents, :fee_cents, :net_cents, :currency,
                 :fan_ref, :occurred_at, :day, :received_at, :inbox_id)
            ON CONFLICT (event_id) DO NOTHING
            """
        ),
        rows,
    )
    run.rows_read += len(rows)
    run.rows_written += affected(written)
    cells.refresh_revenue(db, days, now, creator_ids={row["creator_id"] for row in rows})
    breaks.sync_breaks(db, "revenue", days, now)


def _clicks(run: Run, inbox: m.InboxDelivery, now: datetime) -> None:
    db = run.db
    delivery = guard(LinkDelivery, inbox.payload, "link delivery")
    refs = {event.link for event in delivery.events}
    accounts = dict(
        db.execute(select(m.Account.ref, m.Account.id).where(m.Account.ref.in_(refs))).all()
    )
    unknown = sorted(refs - set(accounts))
    if unknown:
        raise Unprocessable(f"Unknown link reference: {', '.join(unknown)}")

    rows: list[dict[str, Any]] = [
        {
            "event_id": event.id,
            "account_id": accounts[event.link],
            "occurred_at": event.occurred_at,
            "day": local_day(event.occurred_at),
            "received_at": now,
            "inbox_id": inbox.id,
        }
        for event in delivery.events
    ]
    days = {row["day"] for row in rows}
    cells.lock_days(db, "clicks", days)
    written = db.execute(
        text(
            """
            INSERT INTO app.link_clicks
                (event_id, account_id, occurred_at, day, received_at, inbox_id)
            VALUES (:event_id, :account_id, :occurred_at, :day, :received_at, :inbox_id)
            ON CONFLICT (event_id) DO NOTHING
            """
        ),
        rows,
    )
    run.rows_read += len(rows)
    run.rows_written += affected(written)
    cells.refresh_clicks(db, days, now, account_ids={row["account_id"] for row in rows})
    breaks.sync_breaks(db, "clicks", days, now)
