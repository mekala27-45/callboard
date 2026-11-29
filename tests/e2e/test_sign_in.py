"""Each demo role signs in with one press and gets its own console."""

from __future__ import annotations

import re
from collections.abc import Callable

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import SignIn, settle

pytestmark = pytest.mark.e2e

# The pages each role is offered, in the order of the navigation. The first is where it lands.
PAGES = {
    "admin": [
        "Today",
        "Portfolio",
        "Accounts",
        "Health",
        "Reports",
        "Systems",
        "Alerts",
        "Drills",
        "Chaos",
    ],
    "ops_manager": [
        "Today",
        "Portfolio",
        "Accounts",
        "Health",
        "Reports",
        "Systems",
        "Alerts",
        "Drills",
    ],
    "account_manager": [
        "Today",
        "Portfolio",
        "Accounts",
        "Health",
        "Reports",
        "Systems",
        "Alerts",
        "Drills",
    ],
    "operator": ["Today", "Accounts", "Health"],
    "finance": ["Portfolio", "Reports", "Alerts"],
}


@pytest.mark.parametrize("role", sorted(PAGES))
def test_a_role_signs_in_with_one_press_and_is_offered_only_its_pages(
    sign_in: SignIn, role: str
) -> None:
    page = sign_in(role)
    settle(page)
    offered = page.get_by_role("navigation", name="Pages").get_by_role("link")
    # The Alerts link may carry the count of open alerts behind its name.
    expect(offered).to_have_text([re.compile(f"^{name}") for name in PAGES[role]])
    expect(page.get_by_role("heading", level=1)).to_have_text(PAGES[role][0])
    expect(page.get_by_text("Demo data. Fictional agency.").first).to_be_visible()


@pytest.mark.parametrize("address", ["/portfolio", "/systems", "/alerts", "/chaos"])
def test_a_page_outside_the_role_looks_like_a_page_that_does_not_exist(
    sign_in: SignIn, address: str
) -> None:
    page = sign_in("operator")
    page.goto(address)
    expect(page.get_by_role("heading", level=1)).to_have_text("Nothing here")


def test_the_service_refuses_what_the_role_may_not_see_whatever_the_page_does(
    sign_in: SignIn,
) -> None:
    page = sign_in("operator")
    assert page.request.get("/api/portfolio").status == 403
    assert page.request.get("/api/systems").status == 403
    assert page.request.get("/api/alerts").status == 403
    # The fault switches do not admit to existing.
    assert page.request.get("/upstream/admin/faults").status == 404


def test_signing_out_ends_the_session(sign_in: SignIn) -> None:
    page = sign_in("ops_manager")
    page.get_by_role("button", name=re.compile("Dana Whitlock")).click()
    page.get_by_role("menuitem", name="Sign out").click()
    expect(page.get_by_role("heading", name="Sign in as a demo person")).to_be_visible()
    assert page.request.get("/api/today").status == 401


def test_an_address_opened_signed_out_comes_back_after_the_sign_in(
    open_page: Callable[..., Page],
) -> None:
    page = open_page()
    page.goto("/portfolio?platform=tiktok")
    expect(page).to_have_url(re.compile(r"/sign-in\?next="))
    page.get_by_role("button", name="Sign in as Dana Whitlock").click()
    expect(page).to_have_url(re.compile(r"/portfolio\?platform=tiktok$"))
    expect(page.get_by_role("heading", level=1)).to_have_text("Portfolio")
    expect(page.get_by_label("Platform")).to_have_value("tiktok")
