"""What the browser job hands in: the file, and its report. The alert when it fails."""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any

import pytest
from sqlalchemy import select, text

from callboard.db import models as m
from callboard.domain.days import local_day
from tests.support import Stack, sign_in

pytestmark = pytest.mark.integration

MINUTE = timedelta(minutes=1)


def machine(stack: Stack) -> dict[str, str]:
    return {"Authorization": f"Bearer {stack.ctx.settings.machine_token}"}


def from_the_portal(stack: Stack, day: date) -> str:
    token = stack.ctx.settings.machine_token
    stack.vendor.post("/portal/session", data={"login": "service", "password": token})
    return stack.vendor.get(f"/portal/statements/{day}/download").text


def live(stack: Stack) -> list[dict[str, Any]]:
    alerts: list[dict[str, Any]] = stack.console.get("/api/alerts").json()
    return alerts


def test_both_routes_need_the_machine_token(stack: Stack) -> None:
    sign_in(stack.console, "admin")  # a person, even an admin, is not the machine
    body = {"day": "2026-11-27", "body": "x"}
    assert stack.console.post("/api/ops/statement", json=body).status_code == 401
    report = {"ok": True, "step": "handed in"}
    assert stack.console.post("/api/ops/statement-job", json=report).status_code == 401
    wrong = {"Authorization": "Bearer not-the-token"}
    assert stack.console.post("/api/ops/statement", json=body, headers=wrong).status_code == 401


def test_a_statement_the_pipeline_already_holds_changes_nothing(stack: Stack) -> None:
    stack.settle()
    yesterday = local_day(stack.clock.now()) - timedelta(days=1)
    answer = stack.console.post(
        "/api/ops/statement",
        json={"day": yesterday.isoformat(), "body": from_the_portal(stack, yesterday)},
        headers=machine(stack),
    )
    assert answer.status_code == 200
    assert answer.json()["message"] == "The pipeline already holds this statement."
    with stack.ctx.sessions() as db:
        versions = db.scalars(select(m.Statement.version).where(m.Statement.day == yesterday)).all()
    assert versions == [1]


def test_a_statement_from_the_portal_is_stored_and_verifies_the_revenue_of_its_day(
    stack: Stack,
) -> None:
    stack.settle()
    yesterday = local_day(stack.clock.now()) - timedelta(days=1)
    file = from_the_portal(stack, yesterday)
    with stack.ctx.sessions.begin() as db:  # as if the pull through the interface never came
        db.execute(
            text(
                "DELETE FROM app.statement_lines WHERE statement_id IN "
                "(SELECT id FROM app.statements WHERE day = :day)"
            ),
            {"day": yesterday},
        )
        db.execute(text("DELETE FROM app.statements WHERE day = :day"), {"day": yesterday})
    answer = stack.console.post(
        "/api/ops/statement",
        json={"day": yesterday.isoformat(), "body": file},
        headers=machine(stack),
    )
    assert answer.status_code == 200 and "is queued" in answer.json()["message"]
    stack.settle()
    with stack.ctx.sessions() as db:
        stored = db.scalars(select(m.Statement).where(m.Statement.day == yesterday)).one()
        open_cells = db.scalar(
            text(
                "SELECT count(*) FROM app.figure_status "
                "WHERE kind = 'revenue' AND day = :day AND status <> 'verified'"
            ),
            {"day": yesterday},
        )
        actions = set(db.scalars(select(m.AuditEntry.action)))
    assert stored.source == "portal" and stored.current and stored.row_count > 0
    assert open_cells == 0
    assert "statement.upload" in actions


@pytest.mark.parametrize(
    ("damage", "says"),
    [
        (lambda body: "\n".join(body.rstrip("\n").split("\n")[:-1]) + "\n", "no trailer line"),
        (lambda body: body.replace("\n", "\nev_extra,cr_001,tip,500,100,400,x\n", 1), "columns"),
        (
            lambda body: (
                "\n".join(body.rstrip("\n").split("\n")[:3] + body.rstrip("\n").split("\n")[4:])
                + "\n"
            ),
            "checksum does not match",
        ),
    ],
)
def test_a_file_that_is_cut_off_or_altered_is_refused_and_nothing_of_it_is_kept(
    stack: Stack, damage: Any, says: str
) -> None:
    stack.settle()
    yesterday = local_day(stack.clock.now()) - timedelta(days=1)
    broken = damage(from_the_portal(stack, yesterday))
    answer = stack.console.post(
        "/api/ops/statement",
        json={"day": yesterday.isoformat(), "body": broken},
        headers=machine(stack),
    )
    assert answer.status_code == 422
    assert says in str(answer.json())
    with stack.ctx.sessions() as db:
        queued = db.scalars(select(m.Job).where(m.Job.type == "store_uploaded_statement")).all()
    assert queued == []


def test_a_failed_run_opens_an_alert_with_an_owner_and_the_next_good_run_clears_it(
    stack: Stack,
) -> None:
    stack.settle()
    sign_in(stack.console, "ops_manager")
    assert [a for a in live(stack) if a["rule"] == "statement_job_failed"] == []
    failed = {
        "ok": False,
        "step": "sign in",
        "detail": "The sign in page does not show the fields Login and Password.",
    }
    assert stack.console.post("/api/ops/statement-job", json=failed, headers=machine(stack)).json()[
        "ok"
    ]
    stack.advance(2 * MINUTE, step=MINUTE)
    (alert,) = [a for a in live(stack) if a["rule"] == "statement_job_failed"]
    assert alert["title"] == "The statement job failed at the step: sign in"
    assert (alert["owner"], alert["backup"]) == ("Dana Whitlock", "Avery Lindholm")
    assert alert["runbook"] == "statement-job-failed" and alert["severity"] == "medium"

    good = {"ok": True, "step": "handed in", "day": "2026-11-27", "rows": 12}
    stack.console.post("/api/ops/statement-job", json=good, headers=machine(stack))
    stack.advance(2 * MINUTE, step=MINUTE)
    assert [a for a in live(stack) if a["rule"] == "statement_job_failed"] == []

    # A job that goes quiet for more than a day is a failure too.
    stack.advance(timedelta(hours=27), step=timedelta(hours=9))
    sign_in(stack.console, "ops_manager")
    (quiet,) = [a for a in live(stack) if a["rule"] == "statement_job_failed"]
    assert quiet["title"] == "The statement job has not reported for more than a day"
