"""End to end tests drive a real browser against a running service.

    BASE_URL=http://127.0.0.1:8000 uv run pytest -m e2e

They are skipped unless BASE_URL names a service. CI runs them against the image it has just
built and started on an empty database. Nothing here touches the database: a test sees only
what a person at the console sees, and uses the fault switches the way an admin does.
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
from playwright.sync_api import Browser, BrowserContext, Page, sync_playwright

BASE_URL = os.environ.get("BASE_URL", "").rstrip("/")
AXE = Path(__file__).resolve().parents[2] / "ui" / "node_modules" / "axe-core" / "axe.min.js"

SignIn = Callable[..., Page]


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    if BASE_URL:
        return
    skip = pytest.mark.skip(reason="Set BASE_URL to a running service to run these.")
    for item in items:
        if item.get_closest_marker("e2e"):
            item.add_marker(skip)


@pytest.fixture(scope="session")
def browser() -> Iterator[Browser]:
    with sync_playwright() as playwright:
        # E2E_BROWSER_CHANNEL=chrome uses an installed Chrome instead of the bundled build.
        channel = os.environ.get("E2E_BROWSER_CHANNEL") or None
        instance = playwright.chromium.launch(channel=channel)
        yield instance
        instance.close()


@pytest.fixture
def open_page(browser: Browser) -> Iterator[Callable[..., Page]]:
    """A page in a fresh browser profile, signed out."""
    contexts: list[BrowserContext] = []

    def new_page(*, width: int = 1440, theme: str = "light") -> Page:
        context = browser.new_context(
            base_url=BASE_URL,
            viewport={"width": width, "height": 900 if width > 500 else 844},
            color_scheme="dark" if theme == "dark" else "light",
        )
        context.set_default_timeout(15_000)
        contexts.append(context)
        return context.new_page()

    yield new_page
    for context in contexts:
        context.close()


def demo_person(page: Page, role: str) -> dict[str, Any]:
    people: list[dict[str, Any]] = page.request.get("/api/session/demo").json()
    return next(person for person in people if person["role"] == role)


@pytest.fixture
def sign_in(open_page: Callable[..., Page]) -> SignIn:
    """Sign in as the first demo person with a role, by pressing their button."""

    def open_as(role: str, *, width: int = 1440, theme: str = "light") -> Page:
        page = open_page(width=width, theme=theme)
        page.goto("/sign-in")
        person = demo_person(page, role)
        page.get_by_role("button", name=f"Sign in as {person['name']}").click()
        page.wait_for_url(lambda url: "/sign-in" not in url)
        return page

    return open_as


def settle(page: Page) -> None:
    """Wait until the page has what it asked for and nothing says it is still loading."""
    page.wait_for_load_state("networkidle")
    page.locator("p.state[role=status]").first.wait_for(state="detached")


def axe_violations(page: Page) -> list[str]:
    """Run axe on the page as it stands and return one line per failing rule."""
    page.evaluate(AXE.read_text(encoding="utf-8"))
    result = page.evaluate("axe.run(document, { resultTypes: ['violations'] })")
    lines = []
    for violation in result["violations"]:
        targets = "; ".join(str(node["target"]) for node in violation["nodes"][:3])
        lines.append(f"{violation['id']} ({violation['impact']}): {violation['help']} at {targets}")
    return lines
