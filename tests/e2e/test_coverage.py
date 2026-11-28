"""Who covers an account when its operator is out, and trouble with one account."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import BASE_URL, SignIn, axe_violations, settle

pytestmark = pytest.mark.e2e

OURS = {"Origin": BASE_URL}
NOTE = "Posts go out at nine and at five. The creator approves reels the evening before."


def accounts(page: Page, **params: Any) -> dict[str, Any]:
    answer: dict[str, Any] = page.request.get(
        "/api/accounts", params={"limit": 200, **params}
    ).json()
    return answer


@pytest.fixture
def manager(sign_in: SignIn) -> Iterator[Page]:
    """An operations manager, and nobody marked out before or after the test."""
    page = sign_in("ops_manager")

    def everyone_in() -> None:
        for absence in page.request.get("/api/absences").json():
            page.request.delete(f"/api/absences/{absence['id']}", headers=OURS)

    everyone_in()
    yield page
    everyone_in()


def test_marking_an_operator_out_shows_the_gap_and_a_reassignment_closes_it(
    manager: Page,
) -> None:
    page = manager
    operators = accounts(page)["operators"]
    out, cover = operators[0], operators[1]
    theirs = [
        r for r in accounts(page, operator=out["id"])["rows"] if r["primary"]["id"] == out["id"]
    ]
    alone = [row["handle"] for row in theirs[:2]]
    assert len(alone) == 2

    # Make the gap a manager could make by accident: two accounts with no backup.
    page.goto(f"/accounts?operator={out['id']}")
    settle(page)
    for handle in alone:
        row = page.locator("tbody tr").filter(
            has=page.get_by_role("rowheader", name=handle, exact=True)
        )
        row.get_by_role("checkbox").first.check()
    page.get_by_role("button", name="Reassign", exact=True).click()
    dialog = page.get_by_role("dialog", name="Reassign 2 accounts")
    dialog.get_by_label("Backup operator").select_option("none")
    dialog.get_by_role("button", name="Reassign 2 accounts").click()
    # The service refuses a change with no handoff note, and the field says so.
    expect(dialog.get_by_label("Handoff note")).to_be_focused()
    dialog.get_by_label("Handoff note").fill(NOTE)
    dialog.get_by_role("button", name="Reassign 2 accounts").click()
    expect(page.get_by_text(re.compile("^Reassigned|^Nothing changed"))).to_be_visible()

    # Mark the operator out. The page says how many accounts that leaves with nobody.
    expected = accounts(page, operator=out["id"], cover="no_backup")["total"]
    form = page.get_by_role("form", name="Mark an operator out")
    form.get_by_label("Operator").select_option(str(out["id"]))
    form.get_by_label("Note").fill("Out sick")
    form.get_by_role("button", name="Mark out").click()
    gap = page.get_by_text(re.compile(r"\d+ accounts? ha(s|ve) nobody to post on"))
    expect(gap).to_be_visible()
    assert accounts(page)["uncovered"] == expected >= 2
    assert axe_violations(page) == []

    # Give those accounts a backup who is in. The gap closes.
    page.goto("/accounts?cover=uncovered")
    settle(page)
    page.get_by_label("Select every account in the list").check()
    page.get_by_role("button", name="Reassign", exact=True).click()
    dialog = page.get_by_role("dialog", name=re.compile("^Reassign"))
    dialog.get_by_label("Backup operator").select_option(str(cover["id"]))
    dialog.get_by_label("Handoff note").fill(NOTE)
    assert axe_violations(page) == []
    dialog.get_by_role("button", name=re.compile("^Reassign")).click()
    expect(page.get_by_text(re.compile("^Reassigned"))).to_be_visible()
    expect(page.get_by_text(re.compile("Every account has someone in on"))).to_be_visible()
    assert accounts(page)["uncovered"] == 0


def test_an_incident_is_reported_moved_and_marks_the_account_until_it_recovers(
    sign_in: SignIn,
) -> None:
    page = sign_in("account_manager")
    page.goto("/health")
    settle(page)
    page.get_by_role("button", name="Report an incident").click()
    dialog = page.get_by_role("dialog", name="Report an incident")
    account = accounts(page)["rows"][0]
    dialog.get_by_label("Account").select_option(str(account["account_id"]))
    dialog.get_by_label("Kind").select_option("restriction")
    dialog.get_by_label("What happened").fill(
        "The platform limited the reach of the account after a copyright claim."
    )
    assert axe_violations(page) == []
    dialog.get_by_role("button", name="Report the incident").click()

    expect(page.get_by_role("heading", level=1)).to_have_text(f"Restriction on {account['handle']}")
    settle(page)
    assert axe_violations(page) == []
    marked = accounts(page)["rows"][0]
    assert marked["health_state"] == "restricted"

    # An appeal needs the case number the platform gave. The field says so.
    move = page.get_by_role("region", name="Move the incident")
    move.get_by_label("New state").select_option("appeal_sent")
    move.get_by_label("What happened").fill("Sent the appeal through the support form.")
    move.get_by_role("button", name="Move it").click()
    case = move.get_by_label("Case number from the platform")
    expect(case).to_have_attribute("aria-invalid", "true")
    case.fill("CASE-4411")
    move.get_by_role("button", name="Move it").click()
    expect(page.get_by_text("The incident is now appeal sent.")).to_be_visible()

    move.get_by_label("New state").select_option("recovered")
    move.get_by_label("What happened").fill("The platform lifted the restriction.")
    move.get_by_role("button", name="Move it").click()
    expect(page.get_by_text("The incident is now recovered.")).to_be_visible()
    timeline = page.get_by_role("region", name="Timeline").get_by_role("listitem")
    expect(timeline).to_have_count(3)
    # Recovered takes the mark of this incident off the account. Another incident on the
    # same account, such as the warning the page sweep keeps open, may still mark it.
    assert accounts(page)["rows"][0]["health_state"] != "restricted"
