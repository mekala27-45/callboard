"""Break a vendor on purpose, watch the console say so, and bring it back."""

from __future__ import annotations

import re
from collections.abc import Iterator

import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import BASE_URL, SignIn, axe_violations, settle

pytestmark = pytest.mark.e2e

# Rules are checked once a minute and the pages ask again every 15 to 30 seconds.
SOON = 60_000
WITHIN_TWO_CHECKS = 150_000


def integration(page: Page, name: str) -> Locator:
    rows = page.get_by_role("region", name="Integrations").locator("tbody tr")
    return rows.filter(has=page.get_by_role("rowheader", name=name, exact=True))


@pytest.fixture
def admin(sign_in: SignIn) -> Iterator[Page]:
    """An admin, and vendors that behave again afterwards, also when the test fails."""
    page = sign_in("admin")
    yield page
    ours = {"Origin": BASE_URL}
    for fault in page.request.get("/upstream/admin/faults").json()["faults"]:
        if fault["active"]:
            page.request.delete(f"/upstream/admin/faults/{fault['id']}", headers=ours)
    for one in page.request.get("/api/systems").json()["integrations"]:
        if one["state"] == "needs_reconnect":
            page.request.post(f"/api/systems/integrations/{one['kind']}/reconnect", headers=ours)


def test_a_refused_token_turns_the_lamp_opens_an_alert_with_owner_and_runbook_and_recovers(
    admin: Page,
) -> None:
    page = admin

    # Break it: YouTube refuses our token and, at this strength, our credentials too.
    page.goto("/chaos")
    settle(page)
    switch = page.get_by_role("region", name="One fault")
    switch.get_by_role("combobox", name="Integration").select_option("youtube")
    switch.get_by_role("combobox", name="Fault").select_option("token_expiry")
    switch.get_by_role("combobox", name="Strength").select_option("2")
    switch.get_by_role("spinbutton", name="Minutes").fill("5")
    switch.get_by_role("button", name="Start the fault").click()
    active = page.get_by_role("region", name="Active faults")
    expect(active.get_by_role("rowheader", name="YouTube")).to_be_visible()

    # Do not wait for the next turn of the schedule. Pull now.
    page.goto("/systems")
    settle(page)
    schedule = page.locator("tbody tr").filter(
        has=page.get_by_role("rowheader", name="posts.youtube", exact=True)
    )
    schedule.get_by_role("button", name="Run now").click()

    # The lamp turns, and the row says what happened.
    youtube = integration(page, "YouTube")
    expect(youtube).to_contain_text("Needs reconnect", timeout=SOON)
    expect(youtube.get_by_role("button", name="Reconnect")).to_be_visible()

    # An alert opens by itself, with a person who owns it and a page that says what to do.
    page.goto("/alerts")
    alert = page.locator("tbody tr").filter(
        has=page.get_by_role("rowheader", name=re.compile("YouTube needs to be reconnected"))
    )
    expect(alert).to_be_visible(timeout=WITHIN_TWO_CHECKS)
    expect(alert).to_contain_text("Open")
    expect(alert).to_contain_text(re.compile(r"\w+ \w+\s*Backup \w+ \w+"))

    # The alert gets a first note: what the stored values confirm, and one proposed action.
    # This environment has no model key, so the rules write it and the note says so.
    note = page.get_by_role("article", name=re.compile("YouTube needs to be reconnected"))
    expect(note).to_be_visible(timeout=WITHIN_TWO_CHECKS)
    expect(note).to_contain_text("Written from the rules, because no model key is set")
    expect(note).to_contain_text("integration:youtube.state = needs_reconnect")
    assert axe_violations(page) == []
    # Nothing has run. A person approves, the worker runs it, and the note says what it did.
    note.get_by_role("button", name="Approve: ask the owner to reconnect").click()
    expect(note).to_contain_text("Approved by", timeout=SOON)
    expect(note).to_contain_text("is asked to reconnect it", timeout=WITHIN_TWO_CHECKS)

    alert.get_by_role("link", name="Open the runbook").click()
    expect(page.get_by_role("heading", level=1)).to_have_text(
        "An integration needs to be reconnected"
    )
    expect(page.get_by_role("heading", name="Fix")).to_be_visible()

    # While the vendor still refuses, a reconnect says so and changes nothing.
    page.goto("/systems")
    settle(page)
    integration(page, "YouTube").get_by_role("button", name="Reconnect").click()
    expect(page.get_by_text("The vendor still refuses our credentials.")).to_be_visible()
    expect(integration(page, "YouTube")).to_contain_text("Needs reconnect")

    # Recover: the vendor behaves again, and a person reconnects, as the runbook says.
    page.goto("/chaos")
    settle(page)
    page.get_by_role("region", name="Active faults").get_by_role("button", name="Clear now").click()
    expect(page.get_by_text("No fault is active. The vendors behave.")).to_be_visible()
    page.goto("/systems")
    settle(page)
    integration(page, "YouTube").get_by_role("button", name="Reconnect").click()
    expect(page.get_by_text("YouTube is connected. Its pulls are queued.")).to_be_visible()
    expect(integration(page, "YouTube")).to_contain_text("OK", timeout=SOON)
    expect(integration(page, "YouTube")).not_to_contain_text("Needs reconnect")

    # The alert resolves itself. Nobody closes it by hand.
    page.goto("/alerts")
    settle(page)
    expect(alert).to_have_count(0, timeout=WITHIN_TWO_CHECKS)
    expect(page.get_by_role("heading", level=1)).to_have_text("Alerts")
    page.get_by_role("button", name="All, with the resolved ones").click()
    resolved = page.locator("tbody tr").filter(
        has=page.get_by_role("rowheader", name=re.compile("YouTube needs to be reconnected"))
    )
    expect(resolved.first).to_contain_text("Resolved")
