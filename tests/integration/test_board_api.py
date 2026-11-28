from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import text

from callboard.db.state import history_start
from callboard.domain.days import local_day
from callboard.trust.figures import Figure
from callboard.trust.sweep import sweep
from tests.support import Stack, sign_in

pytestmark = pytest.mark.integration

CONTRACT = {
    "value", "unit", "status", "reason", "source", "period_start", "period_end", "timezone",
    "basis", "pulled_at", "run_id", "cells", "excluded", "exclusions", "estimate", "restated",
}  # fmt: skip


def figures_in(payload: Any) -> list[dict[str, Any]]:
    """Every figure anywhere in a response."""
    if isinstance(payload, dict):
        if {"value", "status", "source"} <= set(payload):
            return [payload]
        return [f for value in payload.values() for f in figures_in(value)]
    if isinstance(payload, list):
        return [f for value in payload for f in figures_in(value)]
    return []


def test_a_figure_cannot_be_built_without_its_provenance() -> None:
    with pytest.raises(ValidationError) as refused:
        Figure(value=100, unit="count", status="verified")  # type: ignore[call-arg]
    missing = {error["loc"][0] for error in refused.value.errors()}
    assert missing == CONTRACT - {"value", "unit", "status"}
    assert set(Figure.model_json_schema()["required"]) == CONTRACT


def test_every_figure_on_every_page_carries_the_whole_contract(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "admin")
    creator = stack.console.get("/api/creators").json()[0]
    pages = [
        stack.console.get("/api/portfolio").json(),
        stack.console.get(f"/api/creators/{creator['id']}").json(),
    ]
    found = [figure for page in pages for figure in figures_in(page)]
    assert len(found) > 60
    for figure in found:
        assert set(figure) == CONTRACT
        assert figure["timezone"] == "America/New_York" and figure["source"]
        assert figure["basis"] in ("gross", "net", "count")
        assert figure["period_start"] < figure["period_end"]
        if figure["status"] == "verified":
            assert figure["excluded"] == 0 and figure["pulled_at"] is not None


def test_a_figure_names_every_source_it_draws_on(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "admin")
    portfolio = stack.console.get("/api/portfolio").json()
    with stack.ctx.sessions() as db:
        accounts = db.execute(text("SELECT creator_id, platform FROM app.accounts")).all()
    platforms = sorted({account.platform for account in accounts})
    assert len(platforms) > 1
    # Followers across the agency come from every platform, not from the first in the alphabet.
    assert portfolio["totals"]["followers"]["source"] == ", ".join(platforms)
    for row in portfolio["rows"]:
        own = sorted({a.platform for a in accounts if a.creator_id == row["creator_id"]})
        assert row["figures"]["views"]["source"] == ", ".join(own)
    # Revenue has one controlling source, the statement, and says only that.
    assert portfolio["totals"]["net_revenue"]["source"] == "subscription statement"


def test_a_total_leaves_out_what_is_not_verified_and_says_so(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "finance")
    whole = stack.console.get("/api/portfolio").json()
    assert whole["totals"]["net_revenue"]["status"] == "verified"

    yesterday = local_day(stack.clock.now()) - timedelta(days=1)
    with stack.ctx.sessions() as db:  # the statement for yesterday goes missing
        db.execute(text("DELETE FROM app.statements WHERE day = :day"), {"day": yesterday})
        sweep(db, stack.clock.now())
    partial = stack.console.get("/api/portfolio").json()
    total = partial["totals"]["net_revenue"]
    assert total["status"] == "unverified"
    assert total["excluded"] == 3 * 7 and total["cells"] == 3 * 7 * 3
    late = f"The statement for {yesterday:%-d %B} is late. It was due by 4 AM."
    assert total["exclusions"][0]["reason"] == late  # it is 10 AM, six hours past the deadline
    assert total["reason"].startswith("Leaves out 21 of 63 cells.")
    # The verified part is smaller than before, and the rest is offered only as an estimate.
    assert total["value"] < whole["totals"]["net_revenue"]["value"] == total["estimate"]
    assert partial["totals"]["views"]["status"] == "verified"


def test_the_portfolio_filters_live_in_the_request_and_the_coverage_line_is_honest(
    stack: Stack,
) -> None:
    stack.settle()
    sign_in(stack.console, "ops_manager")
    start = history_start_of(stack)
    everything = stack.console.get("/api/portfolio").json()
    assert everything["first"] == start.isoformat()  # the default period is clamped to history
    assert everything["coverage"]["reported"] == everything["coverage"]["total"] == 26

    snapchat = stack.console.get("/api/portfolio", params={"platform": "snapchat"}).json()
    assert snapchat["coverage"]["total"] == 2
    assert snapchat["totals"]["views"]["value"] < everything["totals"]["views"]["value"]
    assert stack.console.get("/api/portfolio", params={"platform": "myspace"}).status_code == 422
    backwards = stack.console.get(
        "/api/portfolio", params={"first": "2026-11-13", "last": "2026-11-12"}
    )
    assert backwards.status_code == 400 and "first" in backwards.json()["fields"]

    with stack.ctx.sessions.begin() as db:  # one account loses its newest snapshot
        db.execute(
            text(
                "DELETE FROM app.figure_status WHERE kind = 'social' AND day = :day "
                "AND account_id = (SELECT min(id) FROM app.accounts)"
            ),
            {"day": local_day(stack.clock.now()) - timedelta(days=1)},
        )
    coverage = stack.console.get("/api/portfolio").json()["coverage"]
    assert (coverage["reported"], coverage["total"]) == (25, 26)
    assert coverage["missing"][0]["reason"] == "Nothing has been pulled for this day yet."


def history_start_of(stack: Stack) -> Any:
    with stack.ctx.sessions() as db:
        return history_start(db)


def test_today_shows_due_and_missed_with_their_owners(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "ops_manager")
    today = stack.console.get("/api/today").json()
    assert today["timezone"] == "America/New_York"
    assert today["counts"]["due"] == len(today["due"]) > 0
    assert today["counts"]["cannot_confirm"] == 0
    item = today["due"][0]
    assert item["owner"] and item["planned"] > item["published"] and "still to go" in item["reason"]
    assert all(i["day"] == today["yesterday"] for i in today["missed"])
    assert sum(load["due"] for load in today["by_operator"]) == today["counts"]["due"]

    # Half an hour with no pull: the list can no longer be trusted, and it says so.
    for platform in ("instagram", "tiktok", "x", "snapchat", "youtube"):
        stack.set_schedule(f"posts.{platform}", enabled=False)
    stack.advance(timedelta(minutes=35), step=timedelta(minutes=35))
    later = stack.console.get("/api/today").json()
    assert later["counts"]["due"] == 0 and later["counts"]["cannot_confirm"] > 0
    assert {i["reason"] for i in later["cannot_confirm"]} == {
        "The posting data is too old to tell."
    }


def test_the_creator_page_has_trends_types_and_the_reconciliation_table(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "account_manager")
    creator = stack.console.get("/api/creators").json()[0]
    page = stack.console.get(f"/api/creators/{creator['id']}").json()
    assert page["shows_revenue"] is True and page["commission_bps"] is not None
    metrics = {series["metric"]: series["points"] for series in page["series"]}
    assert set(metrics) == {
        "followers", "views", "link_clicks", "new_subscribers", "gross_revenue", "net_revenue",
    }  # fmt: skip
    assert len(metrics["net_revenue"]) == 3
    net = sum(point["figure"]["value"] for point in metrics["net_revenue"])
    assert net == page["figures"]["net_revenue"]["value"]
    assert sum(row["net"]["value"] for row in page["by_type"]) == net
    day = page["reconciliation"][0]
    assert day["status"] == "verified" and day["events"] == day["statement_events"] > 0
    assert day["event_gross"] == day["statement_gross"] and day["breaks"] == []
    assert len(page["accounts"]) in (8, 10) and page["accounts"][0]["planned_7d"] > 0


def test_search_finds_creators_handles_and_people_inside_the_viewers_scope(stack: Stack) -> None:
    sign_in(stack.console, "admin")
    hits = stack.console.get("/api/search", params={"q": "mara"}).json()
    assert {hit["kind"] for hit in hits} == {"creator", "account"}
    assert all("mara" in hit["label"].lower() for hit in hits)
    assert [
        h["label"] for h in stack.console.get("/api/search", params={"q": "whitlock"}).json()
    ] == ["Dana Whitlock"]
    assert stack.console.get("/api/search", params={"q": "m"}).status_code == 422
    sign_in(stack.console, "account_manager", 2)  # manages none of the three test creators
    assert stack.console.get("/api/search", params={"q": "mara"}).json() == []


def test_readiness_follows_the_scheduler_and_the_meta_route_feeds_the_filters(stack: Stack) -> None:
    assert stack.console.get("/readyz").status_code == 503  # the scheduler has never ticked
    stack.settle()
    ready = stack.console.get("/readyz")
    assert ready.status_code == 200 and ready.json()["scheduler_seconds"] == 0
    stack.clock.advance(timedelta(minutes=3))
    assert stack.console.get("/readyz").status_code == 503
    sign_in(stack.console, "operator")
    meta = stack.console.get("/api/meta").json()
    assert meta["agency"] == "Kestrel Lane Creators" and meta["notice"].startswith("Demo data.")
    assert len(meta["managers"]) == 3 and meta["platforms"][0] == "instagram"
