from __future__ import annotations

import random
from datetime import timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text

from callboard.db import models as m
from callboard.domain.days import day_start, local_day
from tests.support import Stack, deliver, figures, sale

pytestmark = pytest.mark.integration


def count(stack: Stack, table: Any) -> int:
    with stack.ctx.sessions() as db:
        return db.scalar(select(func.count()).select_from(table)) or 0


def forget_what_arrived(stack: Stack) -> None:
    with stack.ctx.sessions.begin() as db:
        db.execute(
            text(
                "TRUNCATE app.revenue_events, app.figure_status, app.inbox, app.jobs, "
                "app.job_runs, app.dead_letters RESTART IDENTITY CASCADE"
            )
        )


def test_the_same_delivery_five_times_has_one_effect(stack: Stack) -> None:
    now = stack.clock.now()
    outcomes = [
        deliver(stack, "subscriptions", [sale(1, now)], "dl_same").json()["outcome"]
        for _ in range(5)
    ]
    stack.worker.drain()
    assert outcomes == ["stored", "duplicate", "duplicate", "duplicate", "duplicate"]
    assert count(stack, m.RevenueEvent) == 1
    with stack.ctx.sessions() as db:
        inbox = db.scalars(select(m.InboxDelivery)).all()
    assert [(row.duplicates, row.processed_at is not None) for row in inbox] == [(4, True)]


def test_the_same_event_in_five_deliveries_has_one_effect(stack: Stack) -> None:
    now = stack.clock.now()
    for number in range(5):
        assert deliver(stack, "subscriptions", [sale(1, now)], f"dl_{number}").status_code == 200
    stack.worker.drain()
    assert count(stack, m.InboxDelivery) == 5 and count(stack, m.RevenueEvent) == 1
    tips = [row for row in figures(stack) if row[3] == "tip" and row[6]]
    assert [(row[5], row[6]) for row in tips] == [(1000, 1)]


def test_shuffled_order_gives_the_same_state(stack: Stack) -> None:
    now = stack.clock.now()
    events = [
        sale(n, now - timedelta(hours=n * 3), cents=500 + n * 100, kind=kind)
        for n, kind in enumerate(["tip", "renewal", "paid_post", "tip", "new_subscription"] * 3)
    ] + [sale(99, now - timedelta(hours=2), cents=-999, kind="refund")]

    def play(order: list[dict[str, Any]]) -> list[tuple[Any, ...]]:
        forget_what_arrived(stack)
        for position, event in enumerate(order):
            deliver(stack, "subscriptions", [event], f"dl_{event['id']}_{position}")
            if position % 4 == 0:
                stack.worker.drain()
        stack.worker.drain()
        return figures(stack)

    in_order = play(events)
    shuffled = events[:]
    random.Random(3).shuffle(shuffled)
    assert shuffled != events
    assert play(shuffled) == in_order == play(list(reversed(events)))
    assert len({row[2] for row in in_order}) >= 2  # the events span more than one local day


def test_the_day_comes_from_when_the_sale_happened_not_when_it_arrived(stack: Stack) -> None:
    today = local_day(stack.clock.now())
    late_last_night = day_start(today) - timedelta(minutes=2)
    deliver(stack, "subscriptions", [sale(1, late_last_night)], "dl_late")
    stack.worker.drain()
    with stack.ctx.sessions() as db:
        event = db.scalars(select(m.RevenueEvent)).one()
    assert event.day == today - timedelta(days=1)
    assert (event.gross_cents, event.fee_cents, event.net_cents) == (1000, 200, 800)


def test_a_bad_signature_is_refused_counted_and_takes_no_delivery_id(stack: Stack) -> None:
    now = stack.clock.now()
    forged = deliver(stack, "subscriptions", [sale(1, now, cents=999_999)], "dl_x", secret="guess")
    assert forged.status_code == 401 and forged.json()["code"] == "unauthorized"
    real = deliver(stack, "subscriptions", [sale(1, now)], "dl_x")
    assert real.json() == {"outcome": "stored"}
    stack.worker.drain()
    with stack.ctx.sessions() as db:
        rows = db.scalars(select(m.InboxDelivery).order_by(m.InboxDelivery.id)).all()
        event = db.scalars(select(m.RevenueEvent)).one()
    assert [(r.signature_ok, r.payload is None, r.error) for r in rows] == [
        (False, True, "bad_signature"),
        (True, False, None),
    ]
    assert event.gross_cents == 1000


def test_a_replayed_old_delivery_is_refused(stack: Stack) -> None:
    now = stack.clock.now()
    old = deliver(
        stack, "subscriptions", [sale(1, now)], "dl_old", signed_at=now - timedelta(minutes=6)
    )
    recent = deliver(
        stack, "subscriptions", [sale(2, now)], "dl_new", signed_at=now - timedelta(minutes=4)
    )
    assert (old.status_code, recent.status_code) == (401, 200)
    stack.worker.drain()
    assert count(stack, m.RevenueEvent) == 1


def test_a_delivery_in_an_unknown_shape_is_set_aside_whole(stack: Stack) -> None:
    now = stack.clock.now()
    renamed = {**sale(2, now), "amount": "10.00"}
    del renamed["gross_cents"]
    assert deliver(stack, "subscriptions", [sale(1, now), renamed], "dl_v2").status_code == 200
    stack.worker.drain()
    with stack.ctx.sessions() as db:
        letter = db.scalars(select(m.DeadLetter)).one()
        inbox = db.scalars(select(m.InboxDelivery)).one()
    # Nothing partial: the good event in the same batch was not written either.
    assert count(stack, m.RevenueEvent) == 0
    assert (letter.kind, letter.source, letter.reference) == ("schema", "subscriptions", "inbox:1")
    assert "gross_cents" in letter.reason and letter.payload is not None
    assert inbox.processed_at is not None and inbox.error is not None


@pytest.mark.parametrize(
    ("event_changes", "reason"),
    [
        ({"creator": "cr_999"}, "Unknown creator reference: cr_999"),
        ({"type": "refund", "gross_cents": 500}, "sign_follows_type"),
    ],
)
def test_a_batch_that_breaks_a_rule_is_set_aside_whole(
    stack: Stack, event_changes: dict[str, Any], reason: str
) -> None:
    now = stack.clock.now()
    bad = {**sale(2, now), **event_changes}
    deliver(stack, "subscriptions", [sale(1, now), bad], "dl_bad")
    stack.worker.drain()
    with stack.ctx.sessions() as db:
        letter = db.scalars(select(m.DeadLetter)).one()
    assert count(stack, m.RevenueEvent) == 0
    assert letter.kind == "processing" and reason in letter.reason


def test_the_intake_refuses_what_is_not_json_or_is_too_large(stack: Stack) -> None:
    headers = {"X-Delivery-Id": "d", "X-Timestamp": "0", "X-Signature": "sha256=0"}
    as_text = stack.console.post(
        "/webhooks/links", content="x", headers={**headers, "Content-Type": "text/plain"}
    )
    too_large = stack.console.post(
        "/webhooks/links",
        content=b"x" * (512 * 1024 + 1),
        headers={**headers, "Content-Type": "application/json"},
    )
    no_id = stack.console.post(
        "/webhooks/links", content="{}", headers={"Content-Type": "application/json"}
    )
    elsewhere = stack.console.post("/webhooks/unknown", content="{}", headers=headers)
    assert [r.status_code for r in (as_text, too_large, no_id, elsewhere)] == [415, 413, 400, 404]
    assert count(stack, m.InboxDelivery) == 0


def test_click_batches_are_idempotent_too(stack: Stack) -> None:
    now = stack.clock.now()
    link = stack.sim.creators[0].accounts[0].ref
    events = [
        {"id": f"ck_test_{n}", "link": link, "occurred_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
        for n in range(30)
    ]
    deliver(stack, "links", events[:20], "dl_a")
    deliver(stack, "links", events[10:], "dl_b")  # ten of these were already sent
    deliver(stack, "links", events, "dl_a")  # and this id was already used
    stack.worker.drain()
    assert count(stack, m.LinkClick) == 30
    cell = [row for row in figures(stack, "clicks") if row[6]]
    assert [(row[4], row[5]) for row in cell] == [("unverified", 30)]


def test_the_newest_deliveries_can_be_sent_again_under_their_old_ids(stack: Stack) -> None:
    """What a vendor does when it retries a delivery that had in fact arrived."""
    stack.settle()
    before = figures(stack)
    assert inbox_duplicates(stack) == 0
    asked = stack.vendor.post("/admin/resend", json={"source": "subscriptions", "count": 2})
    assert asked.status_code == 202 and asked.json() == {"queued": 2}
    stack.settle()
    assert inbox_duplicates(stack) == 2  # counted, and answered 200 so the vendor stops
    assert figures(stack) == before  # and nothing about revenue changed
    refused = stack.vendor.post("/admin/resend", json={"source": "instagram", "count": 1})
    assert refused.status_code == 422


def inbox_duplicates(stack: Stack) -> int:
    with stack.ctx.sessions() as db:
        return int(
            db.execute(text("SELECT COALESCE(sum(duplicates), 0) FROM app.inbox")).scalar_one()
        )
