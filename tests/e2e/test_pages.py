"""Every page, at a desk width and at a phone width, in both themes."""

from __future__ import annotations

import re
from collections.abc import Callable
from urllib.parse import urlsplit

import pytest
from playwright.sync_api import Page, Route, expect

from tests.e2e.conftest import BASE_URL, SignIn, axe_violations, settle

pytestmark = pytest.mark.e2e

WIDTHS = [1440, 390]
THEMES = ["light", "dark"]


def an_incident(page: Page) -> int:
    """An open account incident to look at. The key makes every run reuse the same one."""
    account = page.request.get("/api/accounts", params={"limit": 1}).json()["rows"][0]
    today = page.request.get("/api/meta").json()["today"]
    made = page.request.post(
        "/api/health-incidents",
        data={
            "account_id": account["account_id"],
            "kind": "warning",
            "summary": "A warning made by the browser tests, to have a page to look at.",
            "follow_up_due": today,
        },
        headers={"Origin": BASE_URL, "Idempotency-Key": "browser-tests-every-page"},
    )
    assert made.status == 201, made.text()
    incident: int = made.json()["id"]
    return incident


def addresses(page: Page) -> list[str]:
    """Every page of the console, with the views that change what is drawn."""
    creator = page.request.get("/api/creators").json()[0]["id"]
    return [
        "/",
        "/?show=missed",
        "/?show=cannot_confirm",
        "/portfolio",
        "/portfolio?estimates=1",
        f"/creators/{creator}",
        "/accounts",
        "/accounts?cover=no_backup",
        "/health",
        "/health?show=ended",
        f"/health/{an_incident(page)}",
        "/reports",
        "/drills",
        "/systems",
        "/alerts",
        "/alerts?show=all",
        "/runbooks/data-stale",
        "/chaos",
        "/an-address-that-leads-nowhere",
    ]


def problems_on(page: Page, address: str) -> list[str]:
    found = [f"{address}: {line}" for line in axe_violations(page)]
    sideways = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
    if sideways > 0:
        found.append(f"{address}: the page scrolls sideways by {sideways} px")
    return found


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("width", WIDTHS)
def test_every_page_passes_axe_and_fits_its_width(sign_in: SignIn, width: int, theme: str) -> None:
    page = sign_in("admin", width=width, theme=theme)
    failures: list[str] = []
    page.on("pageerror", lambda error: failures.append(f"the page threw: {error}"))
    found: list[str] = []
    for address in addresses(page):
        page.goto(address)
        settle(page)
        found += problems_on(page, address)
    assert found == []
    assert failures == []


@pytest.mark.parametrize("theme", THEMES)
@pytest.mark.parametrize("width", WIDTHS)
def test_the_sign_in_page_passes_axe_and_fits_its_width(
    open_page: Callable[..., Page], width: int, theme: str
) -> None:
    page = open_page(width=width, theme=theme)
    page.goto("/sign-in")
    expect(page.get_by_role("heading", name="Sign in as a demo person")).to_be_visible()
    settle(page)
    assert problems_on(page, "/sign-in") == []


def test_a_total_that_leaves_cells_out_passes_axe_too(sign_in: SignIn) -> None:
    # The pages draw this state only while data is missing, so the test makes it: the answer
    # of the service is changed on its way to the page. The first version of this suite
    # passed here on loaded data and failed in CI, where the history was still coming in.
    page = sign_in("ops_manager")

    def leave_cells_out(route: Route) -> None:
        response = route.fetch()
        body = response.json()
        for figure in body["totals"].values():
            figure.update(
                status="unverified",
                reason="Leaves out 1,365 of 1,400 cells. The statement for 27 November is late.",
                cells=1400,
                excluded=1365,
                estimate=(figure["value"] or 0) + 1000,
                exclusions=[
                    {
                        "status": "unverified",
                        "reason": "The statement for 27 November is late.",
                        "cells": 1365,
                    }
                ],
            )
        route.fulfill(response=response, json=body)

    page.route("**/api/portfolio*", leave_cells_out)
    page.goto("/portfolio?estimates=1")
    settle(page)
    expect(page.get_by_text("leaves out 1,365 of 1,400 cells").first).to_be_visible()
    expect(page.get_by_text(re.compile("^estimate")).first).to_be_visible()
    assert axe_violations(page) == []
    page.locator("button.figure").first.click()
    expect(page.get_by_role("dialog")).to_contain_text("Left out of this number")
    assert axe_violations(page) == []


def test_no_page_asks_anything_of_another_site(sign_in: SignIn) -> None:
    # No analytics, no outside script, and the fonts come from the service itself.
    page = sign_in("admin")
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url))
    for address in addresses(page):
        page.goto(address)
        settle(page)
    ours = urlsplit(BASE_URL).netloc
    elsewhere = sorted(
        {url for url in asked if urlsplit(url).scheme in ("http", "https", "ws", "wss")}
        - {url for url in asked if urlsplit(url).netloc == ours}
    )
    assert elsewhere == []
    assert any(url.endswith(".woff2") for url in asked), "the fonts are served by the site"


def test_the_first_stop_of_the_keyboard_skips_to_the_page(sign_in: SignIn) -> None:
    page = sign_in("ops_manager")
    page.goto("/portfolio")
    settle(page)
    page.keyboard.press("Tab")
    skip = page.get_by_role("link", name="Skip to the page")
    expect(skip).to_be_focused()
    expect(skip).to_be_in_viewport()
    page.keyboard.press("Enter")
    expect(page.locator("#main")).to_be_focused()


@pytest.mark.parametrize("theme", THEMES)
def test_every_stop_of_the_keyboard_draws_its_focus(sign_in: SignIn, theme: str) -> None:
    page = sign_in("ops_manager", theme=theme)
    page.goto("/systems")
    settle(page)
    undrawn: list[str] = []
    for _ in range(40):
        page.keyboard.press("Tab")
        stop = page.evaluate(
            """() => {
                const element = document.activeElement;
                const style = getComputedStyle(element);
                return {
                    what: element.tagName + " " + (element.textContent || "").trim().slice(0, 40),
                    drawn: style.outlineStyle !== "none" && parseFloat(style.outlineWidth) >= 2,
                };
            }"""
        )
        if not stop["drawn"]:
            undrawn.append(stop["what"])
    assert undrawn == []


def test_a_table_wider_than_a_phone_scrolls_from_the_keyboard(sign_in: SignIn) -> None:
    page = sign_in("ops_manager", width=390)
    page.goto("/systems")
    settle(page)
    frame = page.get_by_role("group", name="Schedules")
    # A frame that scrolls is a named stop. One that fits is not, so nothing here assumes it.
    expect(frame).to_have_attribute("tabindex", "0")
    frame.focus()
    assert frame.evaluate("element => element.scrollLeft") == 0
    for _ in range(5):
        page.keyboard.press("ArrowRight")
    page.wait_for_function(
        "element => element.scrollLeft > 0", arg=frame.element_handle(), timeout=5_000
    )
