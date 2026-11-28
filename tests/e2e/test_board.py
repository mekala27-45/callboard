"""The board for today, and a number opened to show where it comes from."""

from __future__ import annotations

import re
from datetime import date

import pytest
from playwright.sync_api import expect

from tests.e2e.conftest import SignIn, axe_violations, settle

pytestmark = pytest.mark.e2e


def test_the_board_for_today_names_the_day_and_lists_what_is_due_with_a_reason(
    sign_in: SignIn,
) -> None:
    page = sign_in("ops_manager")
    settle(page)
    expect(page.get_by_role("heading", level=1)).to_have_text("Today")
    # The day is the one the service works with, which is the day in New York.
    today = date.fromisoformat(page.request.get("/api/today").json()["day"])
    expect(page.locator("main")).to_contain_text(f"{today:%A} {today.day} {today:%B}")

    lists = page.get_by_role("group", name="What to show")
    for name in ("Due today", "Missed yesterday", "Cannot confirm"):
        expect(lists.get_by_role("button", name=re.compile(f"^{name}"))).to_be_visible()

    due = page.get_by_role("table", name=re.compile("^Due today"))
    rows = due.locator("tbody tr")
    counted = lists.get_by_role("button", name=re.compile("^Due today")).inner_text()
    assert rows.count() == int(re.sub(r"\D", "", counted))
    if rows.count() > 0:
        first = rows.first
        expect(first.get_by_role("rowheader")).to_contain_text("_demo")
        expect(first).to_contain_text("Due")
        expect(first).to_contain_text(re.compile(r"\d+ of \d+"))


def test_a_list_and_a_filter_stay_in_the_address_and_survive_a_reload(sign_in: SignIn) -> None:
    page = sign_in("ops_manager")
    settle(page)
    page.get_by_role("button", name=re.compile("^Cannot confirm")).click()
    page.get_by_label("Platform").select_option("tiktok")
    expect(page).to_have_url(re.compile(r"show=cannot_confirm&platform=tiktok"))
    page.reload()
    settle(page)
    expect(page.get_by_role("button", name=re.compile("^Cannot confirm"))).to_have_attribute(
        "aria-pressed", "true"
    )
    expect(page.get_by_label("Platform")).to_have_value("tiktok")


def test_a_number_opens_to_show_its_source_period_time_zone_basis_and_status(
    sign_in: SignIn,
) -> None:
    page = sign_in("ops_manager")
    page.goto("/portfolio")
    settle(page)
    figure = page.locator("button.figure").first
    spoken = figure.get_attribute("aria-label") or ""
    # The status is part of the name of the number, for people who do not see the lamp.
    assert re.search(r"(verified|unverified|mismatch|stale)\.", spoken), spoken

    figure.click()
    facts = page.get_by_role("dialog")
    expect(facts).to_be_visible()
    for term in ("Source", "Period", "Time zone", "Basis", "Pulled", "Run", "Cells"):
        expect(facts.get_by_text(term, exact=True)).to_be_visible()
    expect(facts).to_contain_text("America/New_York")
    expect(facts).to_contain_text(re.compile("Verified|Unverified|Mismatch|Stale"))
    assert axe_violations(page) == []

    page.keyboard.press("Escape")
    expect(facts).to_be_hidden()
    expect(figure).to_be_focused()


def test_a_total_says_how_many_cells_it_leaves_out(sign_in: SignIn) -> None:
    page = sign_in("ops_manager")
    page.goto("/portfolio")
    settle(page)
    # Every figure carries its cell count. A total that leaves cells out says so in view,
    # and one that leaves none out does not claim otherwise.
    portfolio = page.request.get("/api/portfolio").json()
    left_out = [f for f in portfolio["totals"].values() if f["excluded"] > 0]
    notes = page.get_by_text(re.compile(r"leaves out [\d,]+ of [\d,]+ cells"))
    if left_out:
        expect(notes.first).to_be_visible()
    else:
        expect(notes).to_have_count(0)


def test_an_operator_sees_no_revenue_anywhere_on_a_creator_page(sign_in: SignIn) -> None:
    page = sign_in("operator")
    settle(page)
    creators = page.request.get("/api/creators").json()
    assert creators, "the operator has at least one creator in scope"
    page.goto(f"/creators/{creators[0]['id']}")
    settle(page)
    expect(page.get_by_role("heading", level=1)).to_have_text(creators[0]["display_name"])
    expect(page.locator("main")).not_to_contain_text(re.compile("revenue", re.IGNORECASE))
    expect(page.locator("main")).not_to_contain_text("$")
