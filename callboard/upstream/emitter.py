"""The simulator's clockwork: generate the day, queue webhooks for what just happened, send
what is due. Delivery is at least once with three retries, like most vendors promise."""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
import signal
import threading
from datetime import date, datetime, timedelta
from typing import Any

import httpx2
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from callboard.domain.days import local_day
from callboard.log import configure_logging, event
from callboard.settings import load_settings
from callboard.upstream import faults
from callboard.upstream.faults import FaultKind
from callboard.upstream.models import Delivery, Fault, LostEvent, TruthClick, TruthRevenue
from callboard.upstream.simulator import (
    Simulator,
    build_simulator,
    go_live,
    init_schema,
    read_state,
    write_state,
)
from callboard.upstream.truth import as_utc, ensure_generated
from callboard.world import history_start

logger = logging.getLogger("callboard.upstream.emitter")

EMITTER_LOCK = 81500102
RETRY_AFTER = (timedelta(minutes=1), timedelta(minutes=5), timedelta(minutes=15))
BATCH = 100
SEND_LIMIT = 400
TICK_SECONDS = 5.0


def revenue_event(row: TruthRevenue, shape: str) -> dict[str, Any]:
    body: dict[str, Any] = {
        "id": row.event_id,
        "type": row.type,
        "creator": row.creator_ref,
        "currency": "USD",
        "fan": row.fan_ref,
        "occurred_at": as_utc(row.occurred_at),
    }
    if shape == "v2":
        # What a new version of the vendor interface might do: rename the field, change its type.
        body["amount"] = f"{row.gross_cents / 100:.2f}"
    else:
        body["gross_cents"] = row.gross_cents
    return body


def click_event(row: TruthClick, shape: str) -> dict[str, Any]:
    if shape == "v2":
        return {"id": row.event_id, "link_id": row.link_ref, "ts": int(row.occurred_at.timestamp())}
    return {"id": row.event_id, "link": row.link_ref, "occurred_at": as_utc(row.occurred_at)}


def sign(secret: str, timestamp: str, body: str) -> str:
    return hmac.new(secret.encode(), f"{timestamp}.{body}".encode(), hashlib.sha256).hexdigest()


def queue_delivery(
    db: Session,
    *,
    source: str,
    kind: str,
    shape: str,
    events: list[dict[str, Any]],
    due_at: datetime,
    delivery_id: str | None = None,
) -> Delivery:
    delivery = Delivery(
        delivery_id=delivery_id or "",
        source=source,
        kind=kind,
        shape=shape,
        events=events,
        due_at=due_at,
        status="pending",
        attempts=0,
    )
    db.add(delivery)
    db.flush()
    if not delivery.delivery_id:
        delivery.delivery_id = f"dl_{delivery.id:08d}"
    return delivery


def queue_redelivery(db: Session, sim: Simulator, event_ids: list[str]) -> tuple[int, list[str]]:
    """Queue known revenue events again. Returns how many were accepted and which ids were not."""
    now = sim.clock.now()
    wanted = list(dict.fromkeys(event_ids))
    lost = set(db.scalars(select(LostEvent.event_id).where(LostEvent.event_id.in_(wanted))))
    rows = db.scalars(
        select(TruthRevenue)
        .where(TruthRevenue.event_id.in_(wanted), TruthRevenue.occurred_at <= now)
        .order_by(TruthRevenue.occurred_at, TruthRevenue.event_id)
    ).all()
    sendable = [row for row in rows if row.event_id not in lost]
    shape = "v2" if faults.active(db, "subscriptions", FaultKind.SCHEMA_CHANGE, now) else "v1"
    for start in range(0, len(sendable), BATCH):
        queue_delivery(
            db,
            source="subscriptions",
            kind="redelivery",
            shape=shape,
            events=[revenue_event(row, shape) for row in sendable[start : start + BATCH]],
            due_at=now,
        )
    accepted = {row.event_id for row in sendable}
    return len(accepted), [event_id for event_id in wanted if event_id not in accepted]


def queue_click_replay(db: Session, sim: Simulator, day: date, links: list[str] | None) -> int:
    now = sim.clock.now()
    query = select(TruthClick).where(TruthClick.day == day, TruthClick.occurred_at <= now)
    if links is not None:
        query = query.where(TruthClick.link_ref.in_(links))
    rows = db.scalars(query.order_by(TruthClick.occurred_at, TruthClick.event_id)).all()
    lost = set(
        db.scalars(
            select(LostEvent.event_id).where(LostEvent.event_id.in_([r.event_id for r in rows]))
        )
    )
    sendable = [row for row in rows if row.event_id not in lost]
    shape = "v2" if faults.active(db, "links", FaultKind.SCHEMA_CHANGE, now) else "v1"
    for start in range(0, len(sendable), BATCH):
        queue_delivery(
            db,
            source="links",
            kind="replay",
            shape=shape,
            events=[click_event(row, shape) for row in sendable[start : start + BATCH]],
            due_at=now,
        )
    return len(sendable)


class Emitter:
    def __init__(self, sim: Simulator) -> None:
        self.sim = sim
        self._generated_for: date | None = None

    def prepare(self) -> date:
        """First start: create the tables, mark go live and write the history."""
        init_schema(self.sim.engine)
        now = self.sim.clock.now()
        with self.sim.sessions.begin() as db:
            anchor = go_live(db, self.sim, now)
        ensure_generated(
            self.sim,
            history_start(anchor, self.sim.history_days),
            local_day(now) + timedelta(days=1),
        )
        return anchor

    def tick(self) -> dict[str, int]:
        now = self.sim.clock.now()
        today = local_day(now)
        generated = 0
        if self._generated_for != today:
            with self.sim.sessions.begin() as db:
                anchor = go_live(db, self.sim, now)
            generated = ensure_generated(
                self.sim,
                history_start(anchor, self.sim.history_days),
                today + timedelta(days=1),
            )
            self._generated_for = today
        with self.sim.sessions.begin() as db:
            queued = self._queue_live(db, now)
            down = [
                source
                for source in ("subscriptions", "links")
                if faults.active(db, source, FaultKind.DOWNTIME, now)
            ]
            write_state(db, "emitter_tick", {"at": now.isoformat()})
        sent, failed = self._send_due(now, down)
        return {"generated": generated, "queued": queued, "sent": sent, "failed": failed}

    def _queue_live(self, db: Session, now: datetime) -> int:
        # Two instances overlap for a moment during a deploy. Only one may turn events into
        # deliveries, or every event in that window would go out twice.
        locked = db.execute(text("SELECT pg_try_advisory_xact_lock(:key)"), {"key": EMITTER_LOCK})
        if not locked.scalar():
            return 0
        return self._queue_revenue(db, now) + self._queue_clicks(db, now)

    def _watermark(self, db: Session, source: str, now: datetime) -> datetime:
        state = read_state(db, f"emitted_through:{source}")
        return datetime.fromisoformat(str(state["at"])) if state else now

    def _queue_revenue(self, db: Session, now: datetime) -> int:
        since = self._watermark(db, "subscriptions", now)
        rows = db.scalars(
            select(TruthRevenue)
            .where(TruthRevenue.occurred_at > since, TruthRevenue.occurred_at <= now)
            .order_by(TruthRevenue.occurred_at, TruthRevenue.event_id)
        ).all()
        on = faults.overlapping(db, "subscriptions", since, now)
        queued = 0
        for row in rows:
            at = row.occurred_at
            drop = faults.on_at(on, FaultKind.DROPS, at)
            if drop and faults.hits(drop, row.event_id):
                queued += self._dropped(db, drop, row.event_id, "subscriptions", row, at)
                continue
            due_at = at + self._lateness(on, at, row.event_id)
            shape = "v2" if faults.on_at(on, FaultKind.SCHEMA_CHANGE, at) else "v1"
            events = [revenue_event(row, shape)]
            first = queue_delivery(
                db, source="subscriptions", kind="live", shape=shape, events=events, due_at=due_at
            )
            queued += 1 + self._duplicates(db, on, at, row.event_id, first)
        write_state(db, "emitted_through:subscriptions", {"at": now.isoformat()})
        return queued

    def _queue_clicks(self, db: Session, now: datetime) -> int:
        since = self._watermark(db, "links", now)
        rows = db.scalars(
            select(TruthClick)
            .where(TruthClick.occurred_at > since, TruthClick.occurred_at <= now)
            .order_by(TruthClick.occurred_at, TruthClick.event_id)
        ).all()
        on = faults.overlapping(db, "links", since, now)
        queued = 0
        kept: list[TruthClick] = []
        for row in rows:
            drop = faults.on_at(on, FaultKind.DROPS, row.occurred_at)
            if drop and faults.hits(drop, row.event_id):
                queued += self._dropped(db, drop, row.event_id, "links", row, row.occurred_at)
            else:
                kept.append(row)
        for start in range(0, len(kept), BATCH):
            batch = kept[start : start + BATCH]
            at = batch[-1].occurred_at
            key = batch[0].event_id
            shape = "v2" if faults.on_at(on, FaultKind.SCHEMA_CHANGE, at) else "v1"
            first = queue_delivery(
                db,
                source="links",
                kind="live",
                shape=shape,
                events=[click_event(row, shape) for row in batch],
                due_at=at + self._lateness(on, at, key),
            )
            queued += 1 + self._duplicates(db, on, at, key, first)
        write_state(db, "emitted_through:links", {"at": now.isoformat()})
        return queued

    def _lateness(self, on: list[Fault], at: datetime, key: str) -> timedelta:
        late = timedelta(seconds=2)
        delay = faults.on_at(on, FaultKind.DELAY, at)
        if delay:
            late += timedelta(minutes=float(delay.params.get("minutes", 15)))
        reorder = faults.on_at(on, FaultKind.REORDER, at)
        if reorder:
            window = float(reorder.params.get("window_minutes", 5)) * 60
            late += timedelta(seconds=round(faults.roll(reorder, key) * window))
        return late

    def _duplicates(
        self, db: Session, on: list[Fault], at: datetime, key: str, first: Delivery
    ) -> int:
        fault = faults.on_at(on, FaultKind.DUPLICATES, at)
        if not fault or not faults.hits(fault, key):
            return 0
        copies = 1 + int(faults.roll(fault, key + "|copies") * 4)  # one to four more
        for number in range(1, copies + 1):
            # Odd copies repeat the same delivery, the way a retry does. Even copies are a new
            # delivery of the same event, the way a vendor bug does.
            queue_delivery(
                db,
                source=first.source,
                kind=first.kind,
                shape=first.shape,
                events=first.events,
                due_at=first.due_at + timedelta(seconds=20 * number),
                delivery_id=first.delivery_id if number % 2 else None,
            )
        return copies

    def _dropped(
        self,
        db: Session,
        fault: Fault,
        event_id: str,
        source: str,
        row: TruthRevenue | TruthClick,
        at: datetime,
    ) -> int:
        if fault.params.get("lose"):
            db.merge(LostEvent(event_id=event_id))
            return 0
        later = fault.params.get("redeliver_after_minutes")
        if later is None:
            return 0
        body = revenue_event(row, "v1") if isinstance(row, TruthRevenue) else click_event(row, "v1")
        queue_delivery(
            db,
            source=source,
            kind="redelivery",
            shape="v1",
            events=[body],
            due_at=at + timedelta(minutes=float(later)),
        )
        return 1

    def _send_due(self, now: datetime, down: list[str]) -> tuple[int, int]:
        """Send what is due. A source that is down keeps its deliveries until it is back."""
        sent = failed = 0
        for _ in range(SEND_LIMIT):
            with self.sim.sessions.begin() as db:
                query = select(Delivery).where(Delivery.status == "pending", Delivery.due_at <= now)
                if down:
                    query = query.where(Delivery.source.not_in(down))
                delivery = db.scalars(
                    query.order_by(Delivery.due_at, Delivery.id)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                ).first()
                if delivery is None:
                    break
                status = self._post(delivery, now)
                delivery.attempts += 1
                delivery.last_status = status
                if 200 <= status < 300:
                    delivery.status = "sent"
                    delivery.sent_at = now
                    sent += 1
                elif delivery.attempts > len(RETRY_AFTER):
                    delivery.status = "failed"
                    failed += 1
                else:
                    delivery.due_at = now + RETRY_AFTER[delivery.attempts - 1]
        return sent, failed

    def _post(self, delivery: Delivery, now: datetime) -> int:
        body = json.dumps(
            {
                "delivery_id": delivery.delivery_id,
                "kind": delivery.kind,
                "sent_at": as_utc(now),
                "events": delivery.events,
            },
            separators=(",", ":"),
        )
        timestamp = str(int(now.timestamp()))
        try:
            response = self.sim.console.post(
                f"/webhooks/{delivery.source}",
                content=body,
                headers={
                    "Content-Type": "application/json",
                    "X-Delivery-Id": delivery.delivery_id,
                    "X-Timestamp": timestamp,
                    "X-Signature": "sha256="
                    + sign(self.sim.settings.webhook_secret, timestamp, body),
                },
            )
        except httpx2.HTTPError:
            return 0
        return response.status_code


def main() -> None:
    configure_logging()
    sim = build_simulator(load_settings())
    emitter = Emitter(sim)
    emitter.prepare()
    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())
    event(logger, "emitter.started")
    while not stop.is_set():
        try:
            result = emitter.tick()
            if result["sent"] or result["failed"] or result["generated"]:
                event(logger, "emitter.tick", **result)
        except Exception as exc:
            event(logger, "emitter.tick_failed", logging.ERROR, error=type(exc).__name__)
        stop.wait(TICK_SECONDS)
    event(logger, "emitter.stopped")


if __name__ == "__main__":
    main()
