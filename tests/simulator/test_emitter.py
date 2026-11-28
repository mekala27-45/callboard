from __future__ import annotations

import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from callboard.clock import FakeClock
from callboard.domain.days import local_day
from callboard.settings import Settings
from callboard.upstream import emitter as emitter_module
from callboard.upstream.emitter import Emitter, queue_click_replay, sign
from callboard.upstream.models import Delivery, TruthClick, TruthRevenue
from callboard.upstream.simulator import Simulator
from tests.support import ConsoleStub

pytestmark = pytest.mark.integration


def test_history_is_never_pushed(sim: Simulator, console_stub: ConsoleStub) -> None:
    assert Emitter(sim).tick() == {"generated": 0, "queued": 0, "sent": 0, "failed": 0}
    assert console_stub.requests == []


def test_an_event_is_delivered_once_it_has_happened(
    sim: Simulator, clock: FakeClock, console_stub: ConsoleStub
) -> None:
    went_live = clock.now()
    clock.advance(timedelta(hours=3))
    Emitter(sim).tick()
    settled = clock.now() - timedelta(seconds=2)
    with sim.sessions() as db:
        happened = set(
            db.scalars(
                select(TruthRevenue.event_id).where(
                    TruthRevenue.occurred_at > went_live, TruthRevenue.occurred_at <= settled
                )
            )
        ) | set(
            db.scalars(
                select(TruthClick.event_id).where(
                    TruthClick.occurred_at > went_live, TruthClick.occurred_at <= settled
                )
            )
        )
    delivered = console_stub.event_ids()
    assert happened and set(delivered) == happened
    assert len(delivered) == len(set(delivered))


def test_every_delivery_is_signed_over_the_timestamp_and_the_body(
    sim: Simulator, clock: FakeClock, console_stub: ConsoleStub, settings: Settings
) -> None:
    clock.advance(timedelta(hours=3))
    Emitter(sim).tick()
    assert console_stub.requests
    for request in console_stub.requests:
        body = request.content.decode()
        timestamp = request.headers["X-Timestamp"]
        expected = sign(settings.webhook_secret, timestamp, body)
        assert request.headers["X-Signature"] == f"sha256={expected}"
        assert int(timestamp) == int(clock.now().timestamp())
        assert request.url.path in ("/webhooks/subscriptions", "/webhooks/links")
        assert json.loads(body)["delivery_id"] == request.headers["X-Delivery-Id"]


def test_a_refused_delivery_is_retried_three_times_then_marked_failed(
    sim: Simulator, clock: FakeClock, console_stub: ConsoleStub
) -> None:
    console_stub.status = 500
    clock.advance(timedelta(hours=3))
    Emitter(sim).tick()
    first = console_stub.requests[0].headers["X-Delivery-Id"]

    def attempts() -> int:
        return sum(1 for r in console_stub.requests if r.headers["X-Delivery-Id"] == first)

    assert attempts() == 1
    for wait, expected in ((1, 2), (5, 3), (15, 4)):
        clock.advance(timedelta(minutes=wait) - timedelta(seconds=1))
        Emitter(sim).tick()
        assert attempts() == expected - 1  # not yet due
        clock.advance(timedelta(seconds=1))
        Emitter(sim).tick()
        assert attempts() == expected
    clock.advance(timedelta(hours=1))
    Emitter(sim).tick()
    assert attempts() == 4
    with sim.sessions() as db:
        row = db.scalars(select(Delivery).where(Delivery.delivery_id == first)).one()
    assert (row.status, row.attempts, row.last_status) == ("failed", 4, 500)


def test_a_delivery_that_fails_once_goes_through_on_the_retry(
    sim: Simulator, clock: FakeClock, console_stub: ConsoleStub
) -> None:
    console_stub.status = 503
    clock.advance(timedelta(hours=3))
    Emitter(sim).tick()
    refused = len(console_stub.requests)
    console_stub.status = 200
    clock.advance(timedelta(minutes=1))
    Emitter(sim).tick()
    with sim.sessions() as db:
        statuses = {d.status for d in db.scalars(select(Delivery)).all()}
    assert refused > 0 and statuses == {"sent"}


def test_click_events_travel_in_batches(
    sim: Simulator, console_stub: ConsoleStub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(emitter_module, "BATCH", 10)
    day = local_day(sim.clock.now()) - timedelta(days=1)
    with sim.sessions.begin() as db:
        accepted = queue_click_replay(db, sim, day, None)
    Emitter(sim).tick()
    sizes = [len(json.loads(r.content)["events"]) for r in console_stub.requests]
    assert accepted > 10 and sum(sizes) == accepted
    assert max(sizes) == 10 and all(size == 10 for size in sizes[:-1])
    assert len(set(console_stub.event_ids())) == accepted
