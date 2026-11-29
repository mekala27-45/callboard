"""The SQL printed in the data dictionary gives the numbers the console shows."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
from typing import Any

import pytest
from sqlalchemy import text

from callboard.ai.provider import spent_today
from callboard.db import models as m
from callboard.domain.days import day_start, local_day
from callboard.trust.cadence import cadence_for_day
from callboard.trust.sweep import sweep
from scripts import data_dictionary as dictionary
from tests.support import Stack, sign_in

pytestmark = pytest.mark.integration

FIGURES = {
    "followers", "views", "link_clicks", "new_subscribers", "gross_revenue", "net_revenue"
}  # fmt: skip


def sql_of(key: str) -> str:
    (metric,) = [metric for metric in dictionary.load()["metric"] if metric["key"] == key]
    statement: str = metric["sql"]
    return statement


def compare_with_the_page(stack: Stack) -> dict[str, Any]:
    page: dict[str, Any] = stack.console.get("/api/portfolio").json()
    assert set(page["totals"]) == FIGURES
    period = {"first": date.fromisoformat(page["first"]), "last": date.fromisoformat(page["last"])}
    with stack.ctx.sessions() as db:
        for key, figure in page["totals"].items():
            value, left_out = db.execute(text(sql_of(key)), period).one()
            assert value == figure["value"], key
            assert left_out == figure["excluded"], key
    return page


def test_the_sql_of_each_figure_gives_the_total_of_the_portfolio_page(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "finance")
    whole = compare_with_the_page(stack)
    assert all(figure["excluded"] == 0 for figure in whole["totals"].values())

    yesterday = local_day(stack.clock.now()) - timedelta(days=1)
    with stack.ctx.sessions() as db:  # the statement for yesterday goes missing
        db.execute(text("DELETE FROM app.statements WHERE day = :day"), {"day": yesterday})
        sweep(db, stack.clock.now())
    part = compare_with_the_page(stack)
    assert part["totals"]["net_revenue"]["excluded"] > 0
    assert part["totals"]["net_revenue"]["value"] < whole["totals"]["net_revenue"]["value"]
    assert part["totals"]["views"]["value"] == whole["totals"]["views"]["value"]


def test_the_cadence_sql_gives_what_the_today_page_counts(stack: Stack) -> None:
    stack.settle()
    stack.advance(timedelta(hours=3))  # some of today has gone out
    now = stack.clock.now()
    today = local_day(now)
    with stack.ctx.sessions() as db:
        rows = db.execute(text(sql_of("cadence")), {"day": today}).all()
        shown = cadence_for_day(db, today, now)
    assert rows and sum(row.published for row in rows) > 0
    assert sorted((row.account_id, row.format, row.planned, row.published) for row in rows) == (
        sorted((row.account_id, row.format, row.planned, row.published) for row in shown)
    )


def test_the_uptime_sql_gives_what_the_status_route_reports(stack: Stack) -> None:
    token = {"Authorization": f"Bearer {stack.ctx.settings.machine_token}"}
    for ok in (True, True, False):
        body: dict[str, Any] = {"ok": ok, "source": "test", "commit": None, "checks": []}
        assert stack.console.post("/api/ops/monitor", json=body, headers=token).status_code < 300
    status = stack.console.get("/status").json()
    with stack.ctx.sessions() as db:
        percent, checks = db.execute(text(sql_of("uptime")), {"now": stack.clock.now()}).one()
    assert checks == status["monitor_checks_7d"] == 3
    assert float(percent) == status["uptime_7d_percent"] == 66.67


def test_the_spend_sql_gives_what_the_budget_is_checked_against(stack: Stack) -> None:
    now = stack.clock.now()
    with stack.ctx.sessions.begin() as db:
        for at, cost in ((now, Decimal("1.250000")), (now - timedelta(days=2), Decimal("9"))):
            db.add(
                m.ModelCall(
                    at=at,
                    purpose="triage",
                    subject="alert:1",
                    model="a-model",
                    step=1,
                    outcome="ok",
                    cost_cents=cost,
                )
            )
    with stack.ctx.sessions() as db:
        start = day_start(local_day(now))
        cents = db.execute(text(sql_of("model_spend")), {"day_start": start}).scalar_one()
        assert cents == spent_today(db, now)
    assert cents == Decimal("1.25")  # the call of two days ago is not of today
