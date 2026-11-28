"""The ownership map, absences and reassignment, through the service interface."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from callboard.asgi import assemble
from callboard.context import Context
from callboard.db import models as m
from callboard.domain.days import local_day
from tests.support import ORIGIN, sign_in

pytestmark = pytest.mark.integration

NOTE = "Posts go out at 9 and at 5. The creator approves reels the evening before."


@pytest.fixture
def console(agency: Context) -> Iterator[TestClient]:
    with TestClient(assemble(agency)) as client:
        yield client


def all_accounts(console: TestClient, **params: Any) -> dict[str, Any]:
    response = console.get("/api/accounts", params={"limit": 200, **params})
    assert response.status_code == 200, response.text
    page: dict[str, Any] = response.json()
    return page


def an_operator_with_a_gap(console: TestClient, db: Session) -> tuple[int, list[int], int]:
    """An operator who is the only owner of two accounts, those accounts, and another
    operator who could take them. The small test agency has a backup everywhere, so the
    gap is made here, the way a manager would make one: by clearing the backup."""
    stored = db.execute(select(m.Ownership).order_by(m.Ownership.account_id)).scalars().all()
    operator = stored[0].primary_id
    accounts = [o.account_id for o in stored if o.primary_id == operator][:2]
    assert len(accounts) == 2
    cleared = console.post(
        "/api/accounts/reassign",
        json={"account_ids": accounts, "clear_backup": True, "handoff_note": NOTE},
        headers=ORIGIN,
    )
    assert cleared.status_code == 200, cleared.text
    other = db.scalars(
        select(m.Person.id).where(m.Person.role == "operator", m.Person.id != operator)
    ).first()
    assert other is not None
    return operator, accounts, other


def test_the_map_lists_every_account_with_its_people_and_says_who_covers(
    console: TestClient, db: Session
) -> None:
    sign_in(console, "ops_manager")
    page = all_accounts(console)
    stored = db.execute(select(m.Ownership)).scalars().all()
    assert page["total"] == len(stored) == len(page["rows"])
    assert page["uncovered"] == 0  # nobody is out
    assert page["without_backup"] == 0
    row = page["rows"][0]
    assert row["handle"].endswith("_demo") and row["primary"]["name"]
    assert row["covered"] is True and row["cover"] == "The primary operator is in."
    load = {person["id"]: person for person in page["operators"]}
    for person_id, person in load.items():
        assert person["primary_for"] == sum(1 for o in stored if o.primary_id == person_id)
        assert person["backup_for"] == sum(1 for o in stored if o.backup_id == person_id)


def test_the_map_comes_in_pages_that_do_not_overlap(console: TestClient) -> None:
    sign_in(console, "ops_manager")
    everything = [row["account_id"] for row in all_accounts(console)["rows"]]
    seen: list[int] = []
    cursor = 0
    for _ in range(len(everything)):
        page = console.get("/api/accounts", params={"limit": 7, "cursor": cursor}).json()
        seen += [row["account_id"] for row in page["rows"]]
        assert page["total"] == len(everything)  # the count is of the whole list
        if page["next_cursor"] is None:
            break
        cursor = page["next_cursor"]
    assert seen == everything


def test_marking_a_person_out_shows_which_accounts_have_nobody(
    console: TestClient, agency: Context, db: Session
) -> None:
    today = local_day(agency.clock.now())
    sign_in(console, "ops_manager")
    operator, alone, _other = an_operator_with_a_gap(console, db)
    assert all_accounts(console)["without_backup"] == 2
    assert [r["account_id"] for r in all_accounts(console, cover="no_backup")["rows"]] == alone
    made = console.post(
        "/api/absences",
        json={
            "person_id": operator,
            "first_day": today.isoformat(),
            "last_day": (today + timedelta(days=2)).isoformat(),
            "note": "Out sick",
        },
        headers=ORIGIN,
    )
    assert made.status_code == 201, made.text
    assert made.json()["uncovered_accounts"] == len(alone)

    gaps = all_accounts(console, cover="uncovered")
    assert sorted(row["account_id"] for row in gaps["rows"]) == alone
    for row in gaps["rows"]:
        assert row["primary"]["out"] is True and row["covered"] is False
        assert row["cover"] == "The primary operator is out and there is no backup."
    # The accounts with a backup are covered by that backup.
    backed = [r for r in all_accounts(console, operator=operator)["rows"] if r["backup"]]
    assert all(r["covered"] for r in backed if r["primary"]["id"] == operator)
    # The day after the absence ends, everything is covered again.
    later = all_accounts(console, day=(today + timedelta(days=3)).isoformat())
    assert later["uncovered"] == 0
    listed = console.get("/api/absences").json()
    assert [(a["person_id"], a["uncovered_accounts"]) for a in listed] == [(operator, len(alone))]


def test_an_absence_is_checked_field_by_field(
    console: TestClient, agency: Context, db: Session
) -> None:
    admin = db.scalars(select(m.Person.id).where(m.Person.role == "admin")).one()
    today = local_day(agency.clock.now())
    sign_in(console, "ops_manager")
    operator, _alone, _other = an_operator_with_a_gap(console, db)

    def refused(person: int, first: int, last: int) -> dict[str, str]:
        response = console.post(
            "/api/absences",
            json={
                "person_id": person,
                "first_day": (today + timedelta(days=first)).isoformat(),
                "last_day": (today + timedelta(days=last)).isoformat(),
            },
            headers=ORIGIN,
        )
        assert response.status_code == 422, response.text
        fields: dict[str, str] = response.json()["fields"]
        return fields

    assert set(refused(admin, 0, 1)) == {"person_id"}  # coverage is about operators
    assert refused(operator, 3, 1) == {"last_day": "The last day is before the first day."}
    assert refused(operator, -5, -2) == {"last_day": "That absence is already over."}
    assert "60 days" in refused(operator, 0, 90)["last_day"]

    span = {"first_day": today.isoformat(), "last_day": (today + timedelta(days=4)).isoformat()}
    first = console.post("/api/absences", json={"person_id": operator, **span}, headers=ORIGIN)
    assert first.status_code == 201
    again = console.post("/api/absences", json={"person_id": operator, **span}, headers=ORIGIN)
    assert again.status_code == 409
    assert "is already marked out from" in again.json()["message"]
    removed = console.delete(f"/api/absences/{first.json()['id']}", headers=ORIGIN)
    assert removed.status_code == 204 and console.get("/api/absences").json() == []


def test_reassigning_gives_the_accounts_cover_again_and_is_audited(
    console: TestClient, agency: Context, db: Session
) -> None:
    today = local_day(agency.clock.now())
    sign_in(console, "ops_manager")
    operator, alone, other = an_operator_with_a_gap(console, db)
    span = {"first_day": today.isoformat(), "last_day": today.isoformat()}
    console.post("/api/absences", json={"person_id": operator, **span}, headers=ORIGIN)
    assert all_accounts(console)["uncovered"] == len(alone)

    done = console.post(
        "/api/accounts/reassign",
        json={"account_ids": alone, "backup_id": other, "handoff_note": NOTE},
        headers=ORIGIN,
    )
    assert done.status_code == 200, done.text
    assert done.json()["changed"] == len(alone) and done.json()["uncovered_today"] == 0
    for row in all_accounts(console, operator=operator)["rows"]:
        if row["account_id"] in alone:
            assert row["backup"]["id"] == other and row["handoff_note"] == NOTE
            assert row["covered"] is True
            assert row["cover"] == "The primary operator is out. The backup covers."
    entries = [
        e for e in console.get("/api/systems/audit").json() if e["action"] == "ownership.reassigned"
    ]
    # Newest first: the two that gave the accounts a backup, then the two that cleared it.
    assert len(entries) == 2 * len(alone)
    assert entries[0]["before"] == {"primary_id": operator, "backup_id": None}
    assert entries[0]["after"]["backup_id"] == other
    assert entries[0]["after"]["handoff_note"] == NOTE

    same = console.post(
        "/api/accounts/reassign",
        json={"account_ids": alone, "backup_id": other, "handoff_note": NOTE},
        headers=ORIGIN,
    )
    assert same.json()["changed"] == 0 and "Nothing changed" in same.json()["message"]


def test_a_reassignment_that_breaks_a_rule_on_one_account_changes_none(
    console: TestClient, agency: Context, db: Session
) -> None:
    stored = db.execute(select(m.Ownership).order_by(m.Ownership.account_id)).scalars().all()
    first = stored[0]
    second = next(o for o in stored if o.primary_id != first.primary_id)
    both = [first.account_id, second.account_id]
    before = {o.account_id: (o.primary_id, o.backup_id) for o in stored}
    today = local_day(agency.clock.now())
    sign_in(console, "ops_manager")

    def refused(**body: Any) -> dict[str, str]:
        response = console.post(
            "/api/accounts/reassign",
            json={"account_ids": both, "handoff_note": NOTE, **body},
            headers=ORIGIN,
        )
        assert response.status_code == 422, response.text
        fields: dict[str, str] = response.json()["fields"]
        return fields

    # The primary of the first account cannot become its own backup, so neither changes.
    clash = refused(backup_id=first.primary_id)
    assert "A backup has to be someone else." in clash["backup_id"]
    assert set(refused()) == {"primary_id"}  # nothing was asked for
    assert set(refused(backup_id=second.primary_id, clear_backup=True)) == {"backup_id"}
    assert set(refused(primary_id=second.primary_id, handoff_note="ok")) == {"handoff_note"}
    admin = db.scalars(select(m.Person.id).where(m.Person.role == "admin")).one()
    assert refused(primary_id=admin) == {"primary_id": "Choose an operator."}

    span = {"first_day": today.isoformat(), "last_day": today.isoformat()}
    console.post("/api/absences", json={"person_id": second.primary_id, **span}, headers=ORIGIN)
    assert "is out today" in refused(primary_id=second.primary_id)["primary_id"]

    unknown = console.post(
        "/api/accounts/reassign",
        json={
            "account_ids": [*both, 999_999],
            "primary_id": first.primary_id,
            "handoff_note": NOTE,
        },
        headers=ORIGIN,
    )
    assert unknown.status_code == 404
    db.expire_all()
    after = db.execute(select(m.Ownership)).scalars().all()
    assert {o.account_id: (o.primary_id, o.backup_id) for o in after} == before


def test_an_operator_sees_only_their_accounts_and_cannot_change_who_owns_them(
    console: TestClient, db: Session
) -> None:
    me = sign_in(console, "operator")
    mine = set(
        db.scalars(
            select(m.Ownership.account_id).where(
                (m.Ownership.primary_id == me["id"]) | (m.Ownership.backup_id == me["id"])
            )
        )
    )
    page = all_accounts(console)
    assert {row["account_id"] for row in page["rows"]} == mine and mine
    someone_elses = db.scalars(
        select(m.Ownership.account_id).where(m.Ownership.account_id.notin_(mine))
    ).first()
    for method, path, body in (
        ("POST", "/api/accounts/reassign", {"account_ids": [someone_elses], "handoff_note": NOTE}),
        ("POST", "/api/absences", {"person_id": me["id"], "first_day": "2026-12-01",
                                   "last_day": "2026-12-02"}),
        ("DELETE", "/api/absences/1", None),
    ):  # fmt: skip
        response = console.request(method, path, json=body, headers=ORIGIN)
        assert response.status_code == 403, f"{method} {path}"
    sign_in(console, "finance")
    assert console.get("/api/accounts").status_code == 403
