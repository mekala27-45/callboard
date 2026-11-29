"""The partner portal of the simulator, and what the portal change fault does to it."""

from __future__ import annotations

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from callboard.clock import FakeClock
from callboard.domain.days import local_day
from callboard.ingest.statement import StatementCorrupt, parse_statement
from callboard.settings import AGENCY_TZ, Settings

pytestmark = pytest.mark.contract


def signed_in(vendor: TestClient, settings: Settings) -> TestClient:
    answer = vendor.post(
        "/portal/session", data={"login": "service", "password": settings.machine_token}
    )
    assert answer.status_code == 200 and "<h1>Statements</h1>" in answer.text
    return vendor


def fault(vendor: TestClient, strength: int) -> None:
    made = vendor.post(
        "/admin/faults",
        json={"integration": "subscriptions", "kind": "portal_change", "strength": strength},
    )
    assert made.status_code == 201, made.text


def test_the_sign_in_page_has_labelled_fields_and_says_it_is_simulated(vendor: TestClient) -> None:
    page = vendor.get("/portal").text
    assert '<label for="login">Login</label>' in page
    assert '<label for="password">Password</label>' in page
    assert '<button type="submit">Sign in</button>' in page
    assert "Demo data. Fictional agency." in page


def test_only_the_service_login_with_the_machine_token_gets_in(
    vendor: TestClient, settings: Settings
) -> None:
    assert "<h1>Partner portal</h1>" in vendor.get("/portal/statements").text  # sent back
    for login, password in (("service", "wrong"), ("admin", settings.machine_token), ("", "")):
        refused = vendor.post("/portal/session", data={"login": login, "password": password})
        assert refused.status_code == 401 and "do not match" in refused.text
    assert "<h1>Partner portal</h1>" in vendor.get("/portal/statements").text
    signed_in(vendor, settings)
    cookie = vendor.cookies.get("portal_session") or ""
    assert settings.machine_token not in cookie


def test_the_newest_statement_downloads_whole_with_a_trailer_that_matches(
    vendor: TestClient, settings: Settings, clock: FakeClock
) -> None:
    yesterday = local_day(clock.now()) - timedelta(days=1)
    page = signed_in(vendor, settings).get("/portal/statements").text
    assert f"Download the statement for {yesterday}</a>" in page
    file = vendor.get(f"/portal/statements/{yesterday}/download")
    assert (
        file.headers["content-disposition"] == f'attachment; filename="statement-{yesterday}.csv"'
    )
    parsed = parse_statement(file.text, expected_day=yesterday, expected_tz=AGENCY_TZ)
    assert parsed.lines
    through_the_interface = parsed.checksum
    assert len(through_the_interface) == 64
    today = local_day(clock.now())
    assert vendor.get(f"/portal/statements/{today}/download").status_code == 404


def test_a_session_ends_after_half_an_hour(
    vendor: TestClient, settings: Settings, clock: FakeClock
) -> None:
    signed_in(vendor, settings)
    clock.advance(timedelta(minutes=31))
    assert "<h1>Partner portal</h1>" in vendor.get("/portal/statements").text


def test_at_strength_one_the_download_arrives_cut_off_and_the_parser_refuses_it(
    vendor: TestClient, settings: Settings, clock: FakeClock
) -> None:
    yesterday = local_day(clock.now()) - timedelta(days=1)
    signed_in(vendor, settings)
    whole = vendor.get(f"/portal/statements/{yesterday}/download").text
    fault(vendor, 1)
    cut = vendor.get(f"/portal/statements/{yesterday}/download").text
    assert len(cut) < len(whole) and whole.startswith(cut.rstrip("\n"))
    with pytest.raises(StatementCorrupt, match="no trailer line"):
        parse_statement(cut, expected_day=yesterday, expected_tz=AGENCY_TZ)
    # The page itself is as it was.
    assert "Download the statement for" in vendor.get("/portal/statements").text


def test_from_strength_two_the_page_has_other_labels_and_other_link_names(
    vendor: TestClient, settings: Settings
) -> None:
    signed_in(vendor, settings)
    fault(vendor, 2)
    sign_in = vendor.get("/portal").text
    assert "Account ID" in sign_in and "Passphrase" in sign_in and ">Continue<" in sign_in
    assert ">Login<" not in sign_in and ">Sign in<" not in sign_in
    listing = vendor.get("/portal/statements").text
    assert "Export CSV" in listing and "Download the statement for" not in listing
