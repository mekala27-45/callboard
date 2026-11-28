"""Account health incidents through the service interface: report, move, scope, timeline."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from callboard.asgi import assemble
from callboard.clock import FakeClock
from callboard.context import Context
from callboard.db import models as m
from callboard.domain.days import local_day
from tests.support import ORIGIN, sign_in

pytestmark = pytest.mark.integration

SUMMARY = "Instagram removed two reels and sent a community guidelines warning."
NOTE = "The platform answered and lifted it."


@pytest.fixture
def console(agency: Context) -> Iterator[TestClient]:
    with TestClient(assemble(agency)) as client:
        yield client


def today_of(agency: Context) -> date:
    return local_day(agency.clock.now())


def report(console: TestClient, account_id: int, due: date, **more: Any) -> Any:
    body = {
        "account_id": account_id,
        "kind": "warning",
        "summary": SUMMARY,
        "follow_up_due": due.isoformat(),
        **more,
    }
    return console.post("/api/health-incidents", json=body, headers=ORIGIN)


def move(console: TestClient, incident_id: int, to: str, **more: Any) -> Any:
    return console.post(
        f"/api/health-incidents/{incident_id}/move",
        json={"to": to, "note": NOTE, **more},
        headers=ORIGIN,
    )


def an_account_of(console: TestClient) -> dict[str, Any]:
    row: dict[str, Any] = console.get("/api/accounts", params={"limit": 1}).json()["rows"][0]
    return row


def test_reporting_an_incident_marks_the_account_and_starts_the_timeline(
    console: TestClient, agency: Context, db: Session
) -> None:
    me = sign_in(console, "operator")
    account = an_account_of(console)
    due = today_of(agency) + timedelta(days=2)
    made = report(console, account["account_id"], due, kind="ban")
    assert made.status_code == 201, made.text
    incident = made.json()
    manager = db.execute(
        select(m.Person.name)
        .join(m.Creator, m.Creator.manager_id == m.Person.id)
        .where(m.Creator.id == account["creator_id"])
    ).scalar_one()
    assert incident["state"] == "open" and incident["kind"] == "ban"
    assert incident["owner"] == manager  # the account manager owns it, whoever reported it
    assert incident["opened_by"] == me["name"] and incident["overdue"] is False
    assert [(e["kind"], e["to_state"], e["body"]) for e in incident["timeline"]] == [
        ("opened", "open", SUMMARY)
    ]
    assert incident["moves"] == []  # an operator reports, a manager moves
    assert an_account_of(console)["health_state"] == "banned"

    sign_in(console, "ops_manager")
    entry = next(
        e
        for e in console.get("/api/systems/audit").json()
        if e["action"] == "health_incident.opened"
    )
    assert entry["before"] == {"health_state": "ok", "access_state": "ok"}
    assert entry["after"]["health_state"] == "banned"
    page = console.get("/api/health-incidents").json()
    assert page["counts"] == {"active": 1, "overdue": 0, "ended": 0}
    assert [row["id"] for row in page["rows"]] == [incident["id"]]


def test_a_report_is_checked_field_by_field(
    console: TestClient, agency: Context, db: Session
) -> None:
    me = sign_in(console, "operator")
    mine = an_account_of(console)["account_id"]
    today = today_of(agency)

    def refused(account_id: int = mine, **body: Any) -> dict[str, str]:
        response = report(console, account_id, today + timedelta(days=1), **body)
        assert response.status_code == 422, response.text
        fields: dict[str, str] = response.json()["fields"]
        return fields

    assert refused(summary="banned") == {"summary": "Say what happened, in a sentence."}
    assert "needs a date" in refused(follow_up_due=None)["follow_up_due"]
    past = (today - timedelta(days=1)).isoformat()
    assert refused(follow_up_due=past) == {"follow_up_due": "The follow up date is in the past."}
    far = (today + timedelta(days=45)).isoformat()
    assert "within 30 days" in refused(follow_up_due=far)["follow_up_due"]
    assert set(refused(kind="rumor")) == {"kind"}  # not one of the five kinds
    not_mine = db.scalars(
        select(m.Ownership.account_id).where(
            m.Ownership.primary_id != me["id"],
            (m.Ownership.backup_id != me["id"]) | m.Ownership.backup_id.is_(None),
        )
    ).first()
    assert not_mine is not None
    assert refused(account_id=not_mine) == {"account_id": "Choose one of your accounts."}
    assert console.get("/api/health-incidents").json()["rows"] == []


def test_the_same_report_sent_twice_opens_one_incident(
    console: TestClient, agency: Context
) -> None:
    sign_in(console, "account_manager")
    account = an_account_of(console)["account_id"]
    due = today_of(agency) + timedelta(days=3)
    key = {"Idempotency-Key": "report-7f3a"}
    first = console.post(
        "/api/health-incidents",
        json={"account_id": account, "kind": "warning", "summary": SUMMARY,
              "follow_up_due": due.isoformat()},
        headers={**ORIGIN, **key},
    )  # fmt: skip
    again = console.post(
        "/api/health-incidents",
        json={"account_id": account, "kind": "warning", "summary": SUMMARY,
              "follow_up_due": due.isoformat()},
        headers={**ORIGIN, **key},
    )  # fmt: skip
    assert first.status_code == 201 and again.status_code == 201
    assert first.json()["id"] == again.json()["id"]
    assert console.get("/api/health-incidents").json()["counts"]["active"] == 1


def test_an_incident_moves_along_the_allowed_path_with_what_each_step_needs(
    console: TestClient, agency: Context
) -> None:
    sign_in(console, "account_manager")
    account = an_account_of(console)
    today = today_of(agency)
    soon = (today + timedelta(days=5)).isoformat()
    incident = report(console, account["account_id"], today + timedelta(days=1)).json()
    assert incident["moves"] == [
        "appeal_sent", "closed", "recovered", "replaced", "waiting_on_creator",
        "waiting_on_platform",
    ]  # fmt: skip

    no_case = move(console, incident["id"], "appeal_sent", follow_up_due=soon)
    assert no_case.status_code == 422
    assert set(no_case.json()["fields"]) == {"platform_reference"}
    no_date = move(console, incident["id"], "appeal_sent", platform_reference="CASE-4411")
    assert set(no_date.json()["fields"]) == {"follow_up_due"}

    sent = move(
        console, incident["id"], "appeal_sent", platform_reference="CASE-4411", follow_up_due=soon
    )
    assert sent.status_code == 200, sent.text
    assert sent.json()["state"] == "appeal_sent" and sent.json()["follow_up_due"] == soon
    assert sent.json()["platform_reference"] == "CASE-4411"

    back = move(console, incident["id"], "open", follow_up_due=soon)
    assert back.status_code == 422 and "cannot move there" in back.json()["fields"]["to"]

    recovered = move(console, incident["id"], "recovered").json()
    assert recovered["state"] == "recovered" and recovered["ended_at"] is not None
    assert recovered["moves"] == ["closed", "open"]
    assert an_account_of(console)["health_state"] == "ok"
    assert [(e["kind"], e["from_state"], e["to_state"]) for e in recovered["timeline"]] == [
        ("opened", None, "open"),
        ("moved", "open", "appeal_sent"),
        ("moved", "appeal_sent", "recovered"),
    ]

    closed = move(console, incident["id"], "closed")
    assert closed.json()["moves"] == []
    final = move(console, incident["id"], "open", follow_up_due=soon)
    assert final.status_code == 422 and final.json()["fields"]["to"].endswith("It is final.")
    page = console.get("/api/health-incidents", params={"show": "ended"}).json()
    assert page["counts"] == {"active": 0, "overdue": 0, "ended": 1}
    assert [row["state"] for row in page["rows"]] == ["closed"]


def test_an_operator_may_report_and_add_a_note_but_not_move_an_incident(
    console: TestClient, agency: Context
) -> None:
    sign_in(console, "operator")
    account = an_account_of(console)["account_id"]
    incident = report(console, account, today_of(agency) + timedelta(days=1)).json()
    refused = move(console, incident["id"], "recovered")
    assert refused.status_code == 403
    short = console.post(
        f"/api/health-incidents/{incident['id']}/notes", json={"body": "hm"}, headers=ORIGIN
    )
    assert short.status_code == 422 and set(short.json()["fields"]) == {"body"}
    noted = console.post(
        f"/api/health-incidents/{incident['id']}/notes",
        json={"body": "The creator says the reels were reposts of her own work."},
        headers=ORIGIN,
    )
    assert noted.status_code == 200
    assert [e["kind"] for e in noted.json()["timeline"]] == ["opened", "note"]
    assert noted.json()["state"] == "open"


def test_an_incident_outside_your_scope_does_not_exist(
    console: TestClient, agency: Context, db: Session
) -> None:
    sign_in(console, "ops_manager")
    row = db.execute(select(m.Account.id, m.Account.creator_id).order_by(m.Account.id)).first()
    assert row is not None
    incident = report(console, row.id, today_of(agency) + timedelta(days=1)).json()
    manager_of_it = db.scalars(
        select(m.Creator.manager_id).where(m.Creator.id == row.creator_id)
    ).one()

    managers = [
        p for p in console.get("/api/session/demo").json() if p["role"] == "account_manager"
    ]
    outsider = next(nth for nth, p in enumerate(managers) if p["id"] != manager_of_it)
    sign_in(console, "account_manager", outsider)
    assert console.get(f"/api/health-incidents/{incident['id']}").status_code == 404
    assert move(console, incident["id"], "recovered").status_code == 404
    note = console.post(
        f"/api/health-incidents/{incident['id']}/notes",
        json={"body": "Trying to write on an incident that is not mine."},
        headers=ORIGIN,
    )
    assert note.status_code == 404
    assert console.get("/api/health-incidents").json()["rows"] == []
    sign_in(console, "finance")
    assert console.get("/api/health-incidents").status_code == 403


def test_a_follow_up_is_overdue_once_its_day_has_passed(
    console: TestClient, agency: Context, clock: FakeClock
) -> None:
    sign_in(console, "account_manager")
    account = an_account_of(console)["account_id"]
    incident = report(console, account, today_of(agency) + timedelta(days=1)).json()
    assert console.get("/api/health-incidents", params={"show": "overdue"}).json()["rows"] == []

    clock.advance(timedelta(days=2))
    sign_in(console, "account_manager")  # the session of two days ago has ended
    page = console.get("/api/health-incidents", params={"show": "overdue"}).json()
    assert [(row["id"], row["overdue"]) for row in page["rows"]] == [(incident["id"], True)]
    assert page["counts"] == {"active": 1, "overdue": 1, "ended": 0}
    # Setting a new date is a move, so it needs a note that says what happened.
    soon = (today_of(agency) + timedelta(days=3)).isoformat()
    waiting = move(console, incident["id"], "waiting_on_platform", follow_up_due=soon)
    assert waiting.status_code == 200 and waiting.json()["overdue"] is False


def test_a_replaced_account_keeps_the_mark_of_what_ended_it(
    console: TestClient, agency: Context
) -> None:
    sign_in(console, "account_manager")
    account = an_account_of(console)["account_id"]
    due = today_of(agency) + timedelta(days=1)
    ban = report(console, account, due, kind="ban").json()
    locked = report(console, account, due, kind="access_failure").json()
    row = an_account_of(console)
    assert (row["health_state"], row["access_state"]) == ("banned", "locked_out")

    assert move(console, locked["id"], "recovered").status_code == 200
    assert an_account_of(console)["access_state"] == "ok"
    replaced = move(console, ban["id"], "replaced").json()
    assert replaced["moves"] == []
    assert an_account_of(console)["health_state"] == "banned"  # it did not recover
