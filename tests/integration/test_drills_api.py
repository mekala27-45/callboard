"""Drills: the list, a completion with its checks, and a completion from a workflow."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from callboard.context import Context
from callboard.domain.drills import BY_KEY, DRILLS, problems
from callboard.upstream.faults import APPLIES_TO, FaultKind
from tests.support import ORIGIN, Stack, sign_in

pytestmark = pytest.mark.integration


def test_every_drill_points_at_a_fault_the_simulator_has_and_a_runbook_on_disk() -> None:
    from pathlib import Path

    runbooks = Path(__file__).resolve().parents[2] / "docs" / "runbooks"
    assert len(BY_KEY) == len(DRILLS) == 6
    for drill in DRILLS:
        assert drill.steps and drill.expect and drill.recover, drill.key
        if drill.fault:
            assert drill.fault.integration in APPLIES_TO[FaultKind(drill.fault.kind)], drill.key
            assert 1 <= drill.fault.strength <= 3
        if drill.runbook:
            assert (runbooks / f"{drill.runbook}.md").is_file(), drill.key


@pytest.mark.parametrize(
    ("minutes", "note", "wrong"),
    [
        (12, "The alert opened after forty seconds and cleared after the reconnect.", set()),
        (0, "The alert opened after forty seconds.", {"minutes"}),
        (1441, "The alert opened after forty seconds.", {"minutes"}),
        (12, "ok", {"note"}),
        (-3, "   ", {"minutes", "note"}),
    ],
)
def test_a_completion_needs_its_minutes_and_a_sentence(
    minutes: int, note: str, wrong: set[str]
) -> None:
    assert set(problems(minutes, note)) == wrong


def test_a_person_records_a_drill_and_the_page_shows_who_and_when(stack: Stack) -> None:
    sign_in(stack.console, "account_manager")
    listed = stack.console.get("/api/drills").json()
    assert [drill["key"] for drill in listed][:2] == [
        "vendor_refuses_token",
        "delivery_arrives_again",
    ]
    first = listed[0]
    assert first["fault"] == {
        "integration": "youtube",
        "kind": "token_expiry",
        "strength": 2,
        "minutes": 5,
    }
    assert first["runbook"] == "integration-reconnect" and first["times_completed"] == 0

    refused = stack.console.post(
        "/api/drills/vendor_refuses_token/completions",
        json={"minutes": 0, "note": "ok"},
        headers=ORIGIN,
    )
    assert refused.status_code == 422 and set(refused.json()["fields"]) == {"minutes", "note"}
    unknown = stack.console.post(
        "/api/drills/no_such_drill/completions",
        json={"minutes": 5, "note": "A sentence about what I saw."},
        headers=ORIGIN,
    )
    assert unknown.status_code == 404

    note = (
        "YouTube said needs reconnect within a minute, and the alert cleared after the reconnect."
    )
    made = stack.console.post(
        "/api/drills/vendor_refuses_token/completions",
        json={"minutes": 9, "note": note},
        headers=ORIGIN,
    )
    assert made.status_code == 201
    assert (made.json()["by"], made.json()["minutes"]) == ("Marcus Bell", 9)
    again = stack.console.get("/api/drills").json()[0]
    assert again["times_completed"] == 1 and again["completions"][0]["note"] == note

    sign_in(stack.console, "admin")
    audit = stack.console.get("/api/systems/audit").json()
    assert "drill.complete" in {entry["action"] for entry in audit}


def test_an_operator_and_finance_do_not_see_the_drills(stack: Stack) -> None:
    for role in ("operator", "finance"):
        sign_in(stack.console, role)
        assert stack.console.get("/api/drills").status_code == 403, role


def test_a_workflow_records_its_drill_with_the_machine_token(
    client: TestClient, ctx: Context
) -> None:
    body = {
        "drill": "restore",
        "minutes": 4,
        "passed": True,
        "note": "58 tables, every count and checksum equal.",
    }
    assert client.post("/api/ops/drill", json=body).status_code == 401
    token = {"Authorization": f"Bearer {ctx.settings.machine_token}"}
    made = client.post("/api/ops/drill", json=body, headers=token)
    assert made.status_code == 201 and made.json()["by"] == "a workflow"
    failed = client.post(
        "/api/ops/drill",
        json={**body, "passed": False, "note": "The table revenue_events has 3 rows fewer."},
        headers=token,
    )
    assert failed.status_code == 201 and failed.json()["passed"] is False
    assert (
        client.post("/api/ops/drill", json={**body, "drill": "nope"}, headers=token).status_code
        == 404
    )
