"""Each fault switch does what it says. The connectors meet these same faults in tests/contract."""

from __future__ import annotations

import json
from datetime import datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from callboard.clock import FakeClock
from callboard.domain.days import day_close, local_day
from callboard.settings import AGENCY_TZ, Settings
from callboard.upstream.emitter import Emitter
from callboard.upstream.models import Delivery, TruthRevenue
from callboard.upstream.simulator import Simulator
from tests.support import ConsoleStub, bearer

pytestmark = pytest.mark.integration


def start(vendor: TestClient, integration: str, kind: str, **more: Any) -> dict[str, Any]:
    response = vendor.post(
        "/admin/faults", json={"integration": integration, "kind": kind, "strength": 3, **more}
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


def next_sale(sim: Simulator) -> TruthRevenue:
    """The next revenue event that has not happened yet."""
    with sim.sessions() as db:
        row = db.scalars(
            select(TruthRevenue)
            .where(TruthRevenue.occurred_at > sim.clock.now() + timedelta(seconds=5))
            .order_by(TruthRevenue.occurred_at)
            .limit(1)
        ).one()
    return row


def just_before(sim: Simulator, clock: FakeClock, at: datetime) -> None:
    """Catch the emitter up, then stop the clock a second before `at`."""
    clock.set(at - timedelta(seconds=1))
    Emitter(sim).tick()


def posts_url(sim: Simulator, platform: str) -> str:
    ref = next(a.ref for a in sim.creators[0].accounts if a.platform == platform and a.primary)
    return f"/social/v1/{platform}/accounts/{ref}/posts"


def test_a_fault_lasts_ten_minutes_at_most_and_clears_itself(
    vendor: TestClient, clock: FakeClock
) -> None:
    too_long = vendor.post(
        "/admin/faults", json={"integration": "links", "kind": "downtime", "minutes": 11}
    )
    assert too_long.status_code == 422
    fault = start(vendor, "links", "downtime", minutes=10)
    assert fault["active"] is True
    clock.advance(timedelta(minutes=10))
    listed = vendor.get("/admin/faults").json()["faults"]
    assert [f["active"] for f in listed] == [False]


@pytest.mark.parametrize(
    ("integration", "kind"),
    [("instagram", "reorder"), ("links", "late_statement"), ("x", "portal_change"), ("x", "nope")],
)
def test_a_fault_is_refused_where_it_cannot_apply(
    vendor: TestClient, integration: str, kind: str
) -> None:
    response = vendor.post("/admin/faults", json={"integration": integration, "kind": kind})
    assert response.status_code == 422 and response.json()["error"] == "fault_refused"


def test_clearing_a_fault_ends_it_at_once(vendor: TestClient, settings: Settings) -> None:
    fault = start(vendor, "links", "downtime", minutes=10)
    assert vendor.post("/oauth/token", json={}).status_code == 422  # still validates input
    cleared = vendor.delete(f"/admin/faults/{fault['id']}").json()
    assert cleared["active"] is False
    assert bearer(vendor, settings, "links")


def test_duplicates_send_one_event_two_to_five_times(
    sim: Simulator, vendor: TestClient, clock: FakeClock, console_stub: ConsoleStub
) -> None:
    sale = next_sale(sim)
    just_before(sim, clock, sale.occurred_at)
    start(vendor, "subscriptions", "duplicates", minutes=5)
    clock.advance(timedelta(minutes=4))
    Emitter(sim).tick()
    copies = [r for r in console_stub.requests if sale.event_id in r.content.decode()]
    delivery_ids = [r.headers["X-Delivery-Id"] for r in copies]
    assert 2 <= len(copies) <= 5
    # At least one copy repeats the first delivery id, the way a vendor retry does.
    assert delivery_ids.count(delivery_ids[0]) >= 2


def test_drops_skip_the_delivery_and_may_send_it_later(
    sim: Simulator, vendor: TestClient, clock: FakeClock, console_stub: ConsoleStub
) -> None:
    sale = next_sale(sim)
    just_before(sim, clock, sale.occurred_at)
    start(vendor, "subscriptions", "drops", minutes=1, params={"redeliver_after_minutes": 3})
    clock.advance(timedelta(minutes=2))
    Emitter(sim).tick()
    assert sale.event_id not in console_stub.event_ids()
    clock.advance(timedelta(minutes=2))
    Emitter(sim).tick()
    assert console_stub.event_ids().count(sale.event_id) == 1


def test_a_dropped_event_can_still_be_asked_for_unless_it_is_lost(
    sim: Simulator,
    vendor: TestClient,
    clock: FakeClock,
    console_stub: ConsoleStub,
    settings: Settings,
) -> None:
    kept = next_sale(sim)
    just_before(sim, clock, kept.occurred_at)
    fault = start(vendor, "subscriptions", "drops", minutes=1)
    clock.advance(timedelta(seconds=30))
    Emitter(sim).tick()
    vendor.delete(f"/admin/faults/{fault['id']}")

    lost = next_sale(sim)
    just_before(sim, clock, lost.occurred_at)
    start(vendor, "subscriptions", "drops", minutes=1, params={"lose": True})
    clock.advance(timedelta(seconds=30))
    Emitter(sim).tick()
    assert not {kept.event_id, lost.event_id} & set(console_stub.event_ids())

    headers = bearer(vendor, settings, "subscriptions")
    response = vendor.post(
        "/subscriptions/v1/redeliveries",
        json={"event_ids": [kept.event_id, lost.event_id]},
        headers=headers,
    )
    assert response.json() == {"accepted": 1, "unknown": [lost.event_id]}
    Emitter(sim).tick()
    assert kept.event_id in console_stub.event_ids()
    assert lost.event_id not in console_stub.event_ids()


def test_reorder_and_delay_move_the_due_time_and_lose_nothing(
    sim: Simulator, vendor: TestClient, clock: FakeClock, console_stub: ConsoleStub
) -> None:
    sale = next_sale(sim)
    just_before(sim, clock, sale.occurred_at)
    start(vendor, "subscriptions", "reorder", minutes=1, params={"window_minutes": 5})
    start(vendor, "subscriptions", "delay", minutes=1, params={"minutes": 30})
    clock.advance(timedelta(seconds=30))
    Emitter(sim).tick()
    with sim.sessions() as db:
        delivery = db.scalars(select(Delivery).where(Delivery.status == "pending")).one()
    lateness = delivery.due_at - sale.occurred_at
    assert timedelta(minutes=30, seconds=2) <= lateness <= timedelta(minutes=35, seconds=2)
    assert sale.event_id not in console_stub.event_ids()
    clock.advance(timedelta(minutes=36))
    Emitter(sim).tick()
    assert console_stub.event_ids().count(sale.event_id) == 1


def test_a_rate_limit_storm_answers_429_with_a_wait(
    sim: Simulator, vendor: TestClient, settings: Settings, clock: FakeClock
) -> None:
    headers = bearer(vendor, settings, "tiktok")
    start(vendor, "tiktok", "rate_limit_storm", strength=2, minutes=2)
    response = vendor.get(posts_url(sim, "tiktok"), headers=headers)
    assert response.status_code == 429 and response.headers["Retry-After"] == "40"
    clock.advance(timedelta(minutes=2))
    assert vendor.get(posts_url(sim, "tiktok"), headers=headers).status_code == 200


def test_token_expiry_rejects_the_current_token_and_a_new_one_works(
    sim: Simulator, vendor: TestClient, settings: Settings
) -> None:
    old = bearer(vendor, settings, "youtube")
    start(vendor, "youtube", "token_expiry", strength=1)
    assert vendor.get(posts_url(sim, "youtube"), headers=old).status_code == 401
    fresh = bearer(vendor, settings, "youtube")
    assert vendor.get(posts_url(sim, "youtube"), headers=fresh).status_code == 200


def test_a_strong_token_expiry_also_refuses_the_credentials_until_it_clears(
    vendor: TestClient, settings: Settings, clock: FakeClock
) -> None:
    start(vendor, "youtube", "token_expiry", strength=2, minutes=5)
    grant = {
        "grant_type": "client_credentials",
        "client_id": "youtube",
        "client_secret": "whatever",
    }
    assert vendor.post("/oauth/token", json=grant).json()["error"] == "invalid_client"
    clock.advance(timedelta(minutes=5))
    assert bearer(vendor, settings, "youtube")


def test_partial_failure_breaks_one_page_of_a_pull(
    sim: Simulator, vendor: TestClient, settings: Settings, clock: FakeClock
) -> None:
    sim.history_days = 6
    Emitter(sim).prepare()
    headers = bearer(vendor, settings, "snapchat")
    url = posts_url(sim, "snapchat")
    start(vendor, "snapchat", "partial_failure", minutes=2, params={"page": 2})
    first = vendor.get(url, headers=headers)
    assert first.status_code == 200 and first.json()["has_more"] is True
    cursor = first.json()["cursor"]
    assert vendor.get(url, params={"cursor": cursor}, headers=headers).status_code == 500
    clock.advance(timedelta(minutes=2))
    assert vendor.get(url, params={"cursor": cursor}, headers=headers).status_code == 200


def test_schema_change_renames_fields_and_changes_types(
    sim: Simulator,
    vendor: TestClient,
    settings: Settings,
    clock: FakeClock,
    console_stub: ConsoleStub,
) -> None:
    today = local_day(clock.now())
    sale = next_sale(sim)
    just_before(sim, clock, sale.occurred_at)
    start(vendor, "subscriptions", "schema_change", minutes=1)
    start(vendor, "instagram", "schema_change", minutes=1)
    clock.advance(timedelta(seconds=30))
    Emitter(sim).tick()
    pushed = next(
        event
        for request in console_stub.requests
        for event in json.loads(request.content)["events"]
        if event["id"] == sale.event_id
    )
    assert "gross_cents" not in pushed and pushed["amount"] == f"{sale.gross_cents / 100:.2f}"

    ref = sim.creators[0].accounts[0].ref
    rows = vendor.get(
        f"/social/v1/instagram/accounts/{ref}/metrics",
        params={
            "from": (today - timedelta(days=3)).isoformat(),
            "to": today.isoformat(),
            "tz": AGENCY_TZ,
        },
        headers=bearer(vendor, settings, "instagram"),
    ).json()["data"]
    assert set(rows[0]) == {"date", "follower_count", "view_count", "likes"}
    assert isinstance(rows[0]["view_count"], str)


def test_downtime_answers_503_and_holds_webhooks_until_it_ends(
    sim: Simulator,
    vendor: TestClient,
    settings: Settings,
    clock: FakeClock,
    console_stub: ConsoleStub,
) -> None:
    headers = bearer(vendor, settings, "subscriptions")
    sale = next_sale(sim)
    just_before(sim, clock, sale.occurred_at)
    start(vendor, "subscriptions", "downtime", minutes=3)
    refused = vendor.post(
        "/subscriptions/v1/redeliveries", json={"event_ids": ["ev_x"]}, headers=headers
    )
    assert refused.status_code == 503 and refused.headers["Retry-After"] == "30"
    clock.advance(timedelta(minutes=2))
    Emitter(sim).tick()
    assert sale.event_id not in console_stub.event_ids()
    clock.advance(timedelta(minutes=1))
    Emitter(sim).tick()
    assert console_stub.event_ids().count(sale.event_id) == 1


def test_a_late_statement_is_published_hours_late(
    vendor: TestClient, settings: Settings, clock: FakeClock
) -> None:
    today = local_day(clock.now())
    url = f"/subscriptions/v1/statements/{today}"
    start(vendor, "subscriptions", "late_statement", minutes=1, params={"hours": 3})
    clock.set(day_close(today) + timedelta(hours=4, minutes=59))
    headers = bearer(vendor, settings, "subscriptions")
    assert vendor.get(url, params={"tz": AGENCY_TZ}, headers=headers).status_code == 404
    clock.advance(timedelta(minutes=1))
    assert vendor.get(url, params={"tz": AGENCY_TZ}, headers=headers).status_code == 200


def test_social_duplicates_repeat_an_item_across_pages(
    sim: Simulator, vendor: TestClient, settings: Settings
) -> None:
    sim.history_days = 6
    Emitter(sim).prepare()
    headers = bearer(vendor, settings, "snapchat")
    url = posts_url(sim, "snapchat")
    first = vendor.get(url, headers=headers).json()
    start(vendor, "snapchat", "duplicates", minutes=1)
    second = vendor.get(url, params={"cursor": first["cursor"]}, headers=headers).json()
    assert second["data"][0]["id"] == first["data"][-1]["id"]


def test_social_drops_leave_rows_out_of_a_response(
    sim: Simulator, vendor: TestClient, settings: Settings, clock: FakeClock
) -> None:
    today = local_day(clock.now())
    ref = sim.creators[0].accounts[0].ref
    start(vendor, "instagram", "drops", minutes=1)
    rows = vendor.get(
        f"/social/v1/instagram/accounts/{ref}/metrics",
        params={
            "from": (today - timedelta(days=3)).isoformat(),
            "to": today.isoformat(),
            "tz": AGENCY_TZ,
        },
        headers=bearer(vendor, settings, "instagram"),
    ).json()["data"]
    assert rows == []


def test_the_portal_change_switch_is_accepted_for_the_subscription_platform(
    vendor: TestClient,
) -> None:
    fault = start(vendor, "subscriptions", "portal_change", minutes=2)
    assert fault["active"] is True and fault["kind"] == "portal_change"
