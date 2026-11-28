from __future__ import annotations

import hashlib
from datetime import timedelta

import pytest
from fastapi import HTTPException, Request
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from callboard.clock import FakeClock
from callboard.domain.days import day_close, local_day
from callboard.settings import AGENCY_TZ, Settings
from callboard.upstream.app import create_upstream_app
from callboard.upstream.emitter import Emitter
from callboard.upstream.models import Delivery, TruthClick, TruthRevenue
from callboard.upstream.simulator import Simulator
from callboard.upstream.statement import vendor_fee
from callboard.upstream.truth import revenue_for_day
from callboard.world import WorldAccount
from tests.support import bearer

pytestmark = pytest.mark.integration


def account(sim: Simulator, platform: str, primary: bool = True) -> WorldAccount:
    return next(
        a for a in sim.creators[0].accounts if a.platform == platform and a.primary is primary
    )


def metrics_url(sim: Simulator, platform: str = "instagram") -> str:
    return f"/social/v1/{platform}/accounts/{account(sim, platform).ref}/metrics"


def posts_url(sim: Simulator, platform: str = "instagram") -> str:
    return f"/social/v1/{platform}/accounts/{account(sim, platform).ref}/posts"


def test_the_same_seed_gives_the_same_truth(sim: Simulator) -> None:
    creator, day = sim.creators[0], local_day(sim.clock.now())
    assert revenue_for_day(sim.seed, creator, day) == revenue_for_day(sim.seed, creator, day)
    assert revenue_for_day(sim.seed, creator, day) != revenue_for_day(sim.seed + 1, creator, day)


def test_a_token_needs_the_right_secret(vendor: TestClient) -> None:
    response = vendor.post(
        "/oauth/token",
        json={"grant_type": "client_credentials", "client_id": "instagram", "client_secret": "no"},
    )
    assert response.status_code == 401
    assert response.json()["error"] == "invalid_client"


def test_a_token_works_only_for_its_own_integration(
    vendor: TestClient, settings: Settings, sim: Simulator
) -> None:
    today = local_day(sim.clock.now()).isoformat()
    query = {"from": today, "to": today, "tz": AGENCY_TZ}
    instagram = bearer(vendor, settings, "instagram")
    assert vendor.get(metrics_url(sim), params=query, headers=instagram).status_code == 200
    refused = vendor.get(metrics_url(sim, "tiktok"), params=query, headers=instagram)
    assert refused.status_code == 401
    assert vendor.get(metrics_url(sim), params=query).status_code == 401


def test_a_token_expires_after_an_hour(
    vendor: TestClient, settings: Settings, sim: Simulator, clock: FakeClock
) -> None:
    headers = bearer(vendor, settings, "instagram")
    clock.advance(timedelta(minutes=61))
    response = vendor.get(posts_url(sim), headers=headers)
    assert response.status_code == 401
    assert response.json()["error"] == "invalid_token"


def test_the_sixty_first_request_in_a_minute_is_refused_with_a_wait(
    vendor: TestClient, settings: Settings, sim: Simulator, clock: FakeClock
) -> None:
    headers = bearer(vendor, settings, "instagram")
    for _ in range(60):
        assert vendor.get(posts_url(sim), headers=headers).status_code == 200
    clock.advance(timedelta(seconds=15))
    refused = vendor.get(posts_url(sim), headers=headers)
    assert refused.status_code == 429
    assert refused.headers["Retry-After"] == "45"
    clock.advance(timedelta(seconds=45))
    assert vendor.get(posts_url(sim), headers=headers).status_code == 200


def test_metrics_cover_closed_days_only_in_the_agency_time_zone(
    vendor: TestClient, settings: Settings, sim: Simulator
) -> None:
    today = local_day(sim.clock.now())
    headers = bearer(vendor, settings, "instagram")
    query = {"from": (today - timedelta(days=30)).isoformat(), "to": today.isoformat()}
    response = vendor.get(metrics_url(sim), params={**query, "tz": AGENCY_TZ}, headers=headers)
    body = response.json()
    assert [row["day"] for row in body["data"]] == [
        (today - timedelta(days=n)).isoformat() for n in (3, 2, 1)
    ]
    assert body["tz"] == AGENCY_TZ and body["next_cursor"] is None
    assert all(row["followers"] > 0 and row["views"] > 0 for row in body["data"])
    other_zone = vendor.get(metrics_url(sim), params={**query, "tz": "UTC"}, headers=headers)
    assert other_zone.status_code == 400


def test_posts_are_paged_fifty_at_a_time_and_the_cursor_resumes(
    vendor: TestClient, settings: Settings, sim: Simulator, clock: FakeClock
) -> None:
    sim.history_days = 6
    Emitter(sim).prepare()
    headers = bearer(vendor, settings, "snapchat")
    url = posts_url(sim, "snapchat")
    first = vendor.get(url, headers=headers).json()
    assert len(first["data"]) == 50 and first["has_more"] is True
    second = vendor.get(url, params={"cursor": first["cursor"]}, headers=headers).json()
    assert second["has_more"] is False
    seen = [post["id"] for post in first["data"] + second["data"]]
    assert len(seen) == len(set(seen)) > 50
    times = [post["published_at"] for post in first["data"] + second["data"]]
    assert times == sorted(times)

    nothing_new = vendor.get(url, params={"cursor": second["cursor"]}, headers=headers).json()
    assert nothing_new["data"] == []
    clock.advance(timedelta(hours=6))
    headers = bearer(vendor, settings, "snapchat")  # the first token has expired by now
    later = vendor.get(url, params={"cursor": nothing_new["cursor"]}, headers=headers).json()
    assert later["data"] and not set(seen) & {post["id"] for post in later["data"]}


def test_a_post_planned_for_later_today_is_not_listed_yet(
    vendor: TestClient, settings: Settings, sim: Simulator
) -> None:
    headers = bearer(vendor, settings, "x")
    body = vendor.get(posts_url(sim, "x"), headers=headers).json()
    assert body["data"]
    assert max(post["published_at"] for post in body["data"]) <= body["as_of"]


def test_the_statement_is_not_out_until_two_hours_after_the_day_closes(
    vendor: TestClient, settings: Settings, sim: Simulator, clock: FakeClock
) -> None:
    today = local_day(sim.clock.now())
    headers = bearer(vendor, settings, "subscriptions")
    url = "/subscriptions/v1/statements/{day}"
    query = {"tz": AGENCY_TZ}
    yesterday = (today - timedelta(days=1)).isoformat()
    assert vendor.get(url.format(day=yesterday), params=query, headers=headers).status_code == 200
    not_yet = vendor.get(url.format(day=today.isoformat()), params=query, headers=headers)
    assert not_yet.status_code == 404 and not_yet.json()["error"] == "not_published"

    clock.set(day_close(today) + timedelta(hours=1, minutes=59))
    headers = bearer(vendor, settings, "subscriptions")
    assert vendor.get(url.format(day=today), params=query, headers=headers).status_code == 404
    clock.advance(timedelta(minutes=1))
    assert vendor.get(url.format(day=today), params=query, headers=headers).status_code == 200


def test_the_statement_lists_every_event_and_its_trailer_checks_out(
    vendor: TestClient, settings: Settings, sim: Simulator
) -> None:
    day = local_day(sim.clock.now()) - timedelta(days=1)
    headers = bearer(vendor, settings, "subscriptions")
    response = vendor.get(
        f"/subscriptions/v1/statements/{day}", params={"tz": AGENCY_TZ}, headers=headers
    )
    assert response.headers["content-type"].startswith("text/csv")
    header, columns, *lines, trailer, _blank = response.text.split("\n")
    assert f"day={day}" in header and f"timezone={AGENCY_TZ}" in header
    assert columns == "event_id,creator,type,gross_cents,fee_cents,net_cents,occurred_at"
    digest = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    assert trailer == f"# rows={len(lines)} sha256={digest}"

    with sim.sessions() as db:
        truth = {
            row.event_id: row.gross_cents
            for row in db.scalars(select(TruthRevenue).where(TruthRevenue.day == day))
        }
    assert len(lines) == len(truth) > 0
    for line in lines:
        event_id, _creator, _type, gross, fee, net, _at = line.split(",")
        assert truth[event_id] == int(gross)
        assert int(fee) == vendor_fee(int(gross)) and int(net) == int(gross) - int(fee)


@pytest.mark.parametrize(
    ("gross", "fee"), [(999, 200), (1499, 300), (500, 100), (-999, -200), (2, 0), (3, 1)]
)
def test_the_vendor_keeps_twenty_percent_rounded_half_away_from_zero(gross: int, fee: int) -> None:
    assert vendor_fee(gross) == fee


def test_the_link_summary_counts_clicks_per_link_for_a_closed_day(
    vendor: TestClient, settings: Settings, sim: Simulator
) -> None:
    today = local_day(sim.clock.now())
    day = today - timedelta(days=1)
    headers = bearer(vendor, settings, "links")
    body = vendor.get(
        "/links/v1/summary", params={"day": day.isoformat(), "tz": AGENCY_TZ}, headers=headers
    ).json()
    with sim.sessions() as db:
        truth = db.scalar(select(func.count()).select_from(TruthClick).where(TruthClick.day == day))
    assert len(body["data"]) == len(sim.account_by_ref)
    assert sum(row["clicks"] for row in body["data"]) == truth
    open_day = vendor.get(
        "/links/v1/summary", params={"day": today.isoformat(), "tz": AGENCY_TZ}, headers=headers
    )
    assert open_day.status_code == 404 and open_day.json()["error"] == "not_ready"


def test_redelivery_queues_known_events_and_reports_the_rest(
    vendor: TestClient, settings: Settings, sim: Simulator
) -> None:
    day = local_day(sim.clock.now()) - timedelta(days=1)
    with sim.sessions() as db:
        known = db.scalars(select(TruthRevenue.event_id).where(TruthRevenue.day == day)).first()
    headers = bearer(vendor, settings, "subscriptions")
    response = vendor.post(
        "/subscriptions/v1/redeliveries",
        json={"event_ids": [known, "ev_never_happened"]},
        headers=headers,
    )
    assert response.status_code == 202
    assert response.json() == {"accepted": 1, "unknown": ["ev_never_happened"]}
    with sim.sessions() as db:
        queued = db.scalars(select(Delivery)).all()
    assert [(d.kind, d.status, d.events[0]["id"]) for d in queued] == [
        ("redelivery", "pending", known)
    ]


def test_the_admin_routes_ask_the_guard_they_were_given(sim: Simulator) -> None:
    def refuse(_request: Request) -> str:
        raise HTTPException(status_code=403, detail="Admins only.")

    with TestClient(create_upstream_app(sim, refuse)) as locked:
        assert locked.get("/admin/faults").status_code == 403
        assert locked.post("/admin/tick").status_code == 403
        assert locked.get("/health").status_code == 200
