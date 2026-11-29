from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select

from callboard.db import models as m
from callboard.domain.days import day_start, local_day
from callboard.ops import alerts
from callboard.ops.alerts import CHECKS
from callboard.ops.rules import RULES
from callboard.queue import scheduler
from callboard.queue.catalog import SCHEDULES
from tests.support import ORIGIN, Stack, deliver, sale, sign_in

pytestmark = pytest.mark.integration

RUNBOOKS = Path(__file__).resolve().parents[2] / "docs" / "runbooks"
MINUTE = timedelta(minutes=1)


def live(stack: Stack, state: str = "live") -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = stack.console.get("/api/alerts", params={"state": state}).json()
    return found


def of_rule(stack: Stack, rule: str) -> list[dict[str, Any]]:
    return [alert for alert in live(stack) if alert["rule"] == rule]


def check_now(stack: Stack) -> None:
    """One pass over the rules at the current time, the way the job of every minute does it."""
    with stack.ctx.sessions.begin() as db:
        alerts.evaluate(db, stack.clock.now())


def test_every_rule_has_a_check_an_owner_a_backup_and_a_runbook_on_disk(stack: Stack) -> None:
    assert {rule.key for rule in RULES} == set(CHECKS)
    for rule in RULES:
        assert rule.owner != rule.backup
        page = RUNBOOKS / f"{rule.runbook}.md"
        assert page.is_file(), f"no runbook for {rule.key}"
        text = page.read_text()
        for heading in ("## What it means", "## Check first", "## Fix", "## Verify", "## Escalate"):
            assert heading in text, f"{page.name} lacks {heading}"
    assert all((RUNBOOKS / f"{schedule.runbook}.md").is_file() for schedule in SCHEDULES)
    sign_in(stack.console, "ops_manager")
    served = stack.console.get("/api/runbooks/integration-reconnect").json()
    assert served["title"] == "An integration needs to be reconnected"
    assert stack.console.get("/api/runbooks/..%2Fsecrets").status_code == 404


def test_a_broken_integration_opens_an_alert_that_clears_itself_after_the_fix(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "ops_manager")
    assert live(stack) == []

    stack.advance(7 * MINUTE, step=7 * MINUTE)  # a minute before the next YouTube posts pull
    stack.fault("youtube", "token_expiry", strength=2, minutes=5)
    stack.advance(3 * MINUTE, step=MINUTE)  # the pull is refused, then the alerts are checked
    (alert,) = [a for a in live(stack) if a["rule"] == "integration_reconnect"]
    assert alert["title"] == "YouTube needs to be reconnected" and alert["state"] == "open"
    assert (alert["owner"], alert["backup"]) == ("Dana Whitlock", "Avery Lindholm")
    assert alert["runbook"] == "integration-reconnect" and alert["severity"] == "high"
    today = stack.console.get("/api/today").json()
    assert alert["id"] in {a["id"] for a in today["alerts"]}
    youtube = [i for i in today["cannot_confirm"] if i["platform"] == "youtube"]
    assert youtube and "not answering" in youtube[0]["reason"]
    assert not [
        i for i in today["missed"] if i["platform"] == "youtube" and i["day"] == today["day"]
    ]

    stack.clock.advance(MINUTE)
    acknowledged = stack.console.post(
        f"/api/alerts/{alert['id']}/acknowledge", headers=ORIGIN
    ).json()
    assert acknowledged["acknowledged_by"] == "Dana Whitlock"
    assert acknowledged["seconds_to_acknowledge"] is not None

    systems = stack.console.get("/api/systems").json()
    tile = next(i for i in systems["integrations"] if i["kind"] == "youtube")
    assert tile["state"] == "needs_reconnect" and tile["next_action"].startswith("Reconnect it.")
    reconnect = "/api/systems/integrations/youtube/reconnect"
    refused = stack.console.post(
        reconnect, headers=ORIGIN
    ).json()  # the vendor side is still broken
    assert refused["ok"] is False and "still refuses" in refused["message"]
    stack.clock.advance(2 * MINUTE)
    fixed = stack.console.post(reconnect, headers=ORIGIN).json()
    assert fixed["ok"] is True
    stack.advance(2 * MINUTE, step=MINUTE)
    assert [a for a in live(stack) if a["rule"] == "integration_reconnect"] == []
    done = next(a for a in live(stack, "all") if a["id"] == alert["id"])
    assert done["state"] == "resolved" and done["resolved_by"] == "cleared by itself"
    assert done["seconds_to_resolve"] > done["seconds_to_acknowledge"]
    audit = stack.console.get("/api/systems/audit").json()
    assert {"alert.acknowledge", "integration.reconnect"} <= {entry["action"] for entry in audit}


def test_a_dead_letter_raises_an_alert_until_a_person_handles_it(stack: Stack) -> None:
    sign_in(stack.console, "ops_manager")
    now = stack.clock.now()
    deliver(stack, "subscriptions", [{**sale(1, now), "creator": "cr_999"}], "dl_bad")
    stack.advance(2 * MINUTE, step=MINUTE)
    (alert,) = [a for a in live(stack) if a["rule"] == "dead_letters"]
    assert alert["title"] == "1 dead letter from subscriptions"
    (letter,) = stack.console.get("/api/systems").json()["dead_letters"]
    assert "cr_999" in letter["reason"]

    replayed = stack.console.post(
        f"/api/systems/dead-letters/{letter['id']}/replay", headers=ORIGIN
    )
    assert replayed.json()["ok"] is True
    stack.advance(2 * MINUTE, step=MINUTE)
    # It failed the same way again, so a fresh letter says so and the alert stays.
    (again,) = stack.console.get("/api/systems").json()["dead_letters"]
    assert again["id"] != letter["id"]
    assert [a["state"] for a in live(stack) if a["rule"] == "dead_letters"] == ["open"]


def test_a_letter_marked_handled_stops_counting_and_the_alert_clears_itself(stack: Stack) -> None:
    sign_in(stack.console, "ops_manager")
    deliver(stack, "subscriptions", [{**sale(1, stack.clock.now()), "creator": "cr_999"}], "dl_bad")
    stack.advance(2 * MINUTE, step=MINUTE)
    (letter,) = stack.console.get("/api/systems").json()["dead_letters"]
    handled = stack.console.post(
        f"/api/systems/dead-letters/{letter['id']}/handled", headers=ORIGIN
    )
    assert handled.json()["ok"] is True
    again = stack.console.post(f"/api/systems/dead-letters/{letter['id']}/handled", headers=ORIGIN)
    assert again.status_code == 404  # it is closed; there is nothing left to handle
    stack.advance(2 * MINUTE, step=MINUTE)
    assert stack.console.get("/api/systems").json()["dead_letters"] == []
    assert [a for a in live(stack) if a["rule"] == "dead_letters"] == []
    audit = stack.console.get("/api/systems/audit").json()
    assert "dead_letter.handled" in {entry["action"] for entry in audit}


def test_a_person_can_close_an_alert_and_it_stays_closed_for_a_day(stack: Stack) -> None:
    sign_in(stack.console, "ops_manager")
    now = stack.clock.now()
    deliver(stack, "subscriptions", [{**sale(1, now), "creator": "cr_999"}], "dl_bad")
    stack.advance(2 * MINUTE, step=MINUTE)
    (alert,) = [a for a in live(stack) if a["rule"] == "dead_letters"]
    closed = stack.console.post(f"/api/alerts/{alert['id']}/resolve", headers=ORIGIN).json()
    assert closed["state"] == "resolved" and closed["resolved_by"] == "Dana Whitlock"
    again = stack.console.post(f"/api/alerts/{alert['id']}/resolve", headers=ORIGIN)
    assert again.status_code == 409
    stack.advance(10 * MINUTE, step=5 * MINUTE)
    assert [a for a in live(stack) if a["rule"] == "dead_letters"] == []  # not reopened under them


def test_the_outside_monitor_reports_and_a_failure_or_silence_raises_an_alert(stack: Stack) -> None:
    sign_in(stack.console, "admin")
    token = {"Authorization": f"Bearer {stack.ctx.settings.machine_token}"}

    def report(ok: bool) -> None:
        checks = [{"name": "health", "ok": True}, {"name": "sign in", "ok": ok}]
        body = {"ok": ok, "source": "github-actions", "commit": "abc", "checks": checks}
        assert stack.console.post("/api/ops/monitor", json=body, headers=token).status_code == 200

    stack.advance(2 * MINUTE, step=MINUTE)
    assert [a for a in live(stack) if a["rule"] == "monitor_failed"] == []  # never reported yet
    report(True)
    report(False)
    stack.advance(2 * MINUTE, step=MINUTE)
    (failed,) = [a for a in live(stack) if a["rule"] == "monitor_failed"]
    assert failed["detail"]["failed"] == ["sign in"]
    report(True)
    stack.advance(2 * MINUTE, step=MINUTE)
    assert [a for a in live(stack) if a["rule"] == "monitor_failed"] == []
    uptime = stack.console.get("/api/systems").json()["uptime"]
    assert (uptime["checks"], uptime["passed"], uptime["last_ok"]) == (3, 2, True)

    stack.advance(timedelta(minutes=50), step=timedelta(minutes=25))
    (silent,) = [a for a in live(stack) if a["rule"] == "monitor_failed"]
    assert silent["title"] == "The outside monitor has stopped reporting"


def test_a_late_statement_and_an_expiring_credential_raise_alerts(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "finance")
    today = local_day(stack.clock.now())
    for platform in ("instagram", "tiktok", "x", "snapchat", "youtube"):
        stack.set_schedule(f"posts.{platform}", enabled=False)
    stack.fault("subscriptions", "late_statement", minutes=1, params={"hours": 4})
    target = day_start(today + timedelta(days=1)) + timedelta(hours=4, minutes=5)
    stack.advance(target - stack.clock.now(), step=timedelta(hours=3))
    sign_in(stack.console, "finance")  # the session from yesterday has run out by now
    (late,) = [a for a in live(stack) if a["rule"] == "statement_late"]
    assert late["title"] == f"The statement for {today} is late" and late["owner"] == "Grace Keller"
    stack.advance(timedelta(hours=3), step=timedelta(minutes=45))
    assert [a for a in live(stack) if a["rule"] == "statement_late"] == []

    with stack.ctx.sessions.begin() as db:
        links = db.scalars(select(m.Integration).where(m.Integration.kind == "links")).one()
        links.credential_expires_at = stack.clock.now() + timedelta(days=6)
    stack.advance(2 * MINUTE, step=MINUTE)
    (expiring,) = [a for a in live(stack) if a["rule"] == "token_expiring"]
    assert expiring["severity"] == "low" and expiring["subject"] == "links"


def test_history_gets_an_hour_to_load_before_its_statements_count_as_late(stack: Stack) -> None:
    """Seen on the first real start: three late statement alerts opened and closed within two
    minutes, only because the history load had not reached those days yet."""
    late = CHECKS["statement_late"]
    connected = stack.clock.now()
    with stack.ctx.sessions() as db:  # nothing has been loaded yet
        assert late(db, {}, connected + 2 * MINUTE) == {}
        stuck = late(db, {}, connected + timedelta(minutes=61))
    yesterday = local_day(connected) - timedelta(days=1)
    assert len(stuck) == 3 and f"statement:{yesterday}" in stuck
    assert stuck[f"statement:{yesterday}"][1]["due"] == (connected + timedelta(hours=1)).isoformat()


def test_posting_data_that_stops_arriving_raises_two_alerts_and_blames_nobody(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "ops_manager")
    for _ in range(6):  # a fault lasts ten minutes at most, so six of them overlap
        stack.fault("youtube", "downtime", minutes=10)
        stack.advance(8 * MINUTE, step=4 * MINUTE)

    (stale,) = of_rule(stack, "data_stale")
    assert stale["subject"] == "posts:youtube" and stale["runbook"] == "data-stale"
    assert stale["title"] == "Posting data for YouTube is stale"
    assert stale["detail"]["effect"] == "Today shows cannot confirm for these accounts."
    (missed,) = of_rule(stack, "schedule_missed")
    assert missed["subject"] == "schedule:posts.youtube"
    assert missed["title"] == "The schedule posts.youtube has no good run inside its window"
    assert missed["detail"]["window_minutes"] == 30
    today = stack.console.get("/api/today").json()
    assert [item for item in today["cannot_confirm"] if item["platform"] == "youtube"]
    assert not [
        item
        for item in today["missed"]
        if item["platform"] == "youtube" and item["day"] == today["day"]
    ]

    stack.advance(25 * MINUTE, step=5 * MINUTE)  # the vendor is back and the next pull catches up
    assert of_rule(stack, "data_stale") == [] and of_rule(stack, "schedule_missed") == []
    ended = {alert["id"]: alert for alert in live(stack, "all")}
    assert ended[stale["id"]]["resolved_by"] == "cleared by itself"
    assert ended[missed["id"]]["resolved_by"] == "cleared by itself"


def test_a_queue_that_falls_behind_raises_an_alert_until_it_has_caught_up(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "ops_manager")
    stack.clock.advance(MINUTE)
    assert scheduler.tick(stack.ctx)  # work is queued, and then no worker takes it
    stack.clock.advance(9 * MINUTE)
    check_now(stack)
    assert of_rule(stack, "queue_lag") == []  # nine minutes late is inside the limit
    stack.clock.advance(2 * MINUTE)
    check_now(stack)
    (alert,) = of_rule(stack, "queue_lag")
    assert alert["subject"] == "queue" and alert["title"] == "The queue is falling behind"
    assert alert["detail"]["jobs_overdue"] >= 1 and alert["runbook"] == "queue-lag"

    stack.settle()  # the worker is back
    stack.advance(2 * MINUTE, step=MINUTE)
    assert of_rule(stack, "queue_lag") == []


def test_a_job_that_failed_three_times_raises_an_alert_and_a_dead_one_shows_for_a_day(
    stack: Stack,
) -> None:
    stack.settle()
    sign_in(stack.console, "ops_manager")
    now = stack.clock.now()
    with stack.ctx.sessions.begin() as db:
        job = m.Job(
            type="pull_metrics",
            status="queued",
            attempts=2,
            run_after=now + timedelta(hours=6),  # waiting for its next try
            last_error="The vendor answered with something we could not read.",
            correlation_id="test",
            created_at=now,
        )
        db.add(job)
        db.flush()
        job_id = job.id
    check_now(stack)
    assert of_rule(stack, "job_failed") == []  # two failures are not three

    with stack.ctx.sessions.begin() as db:
        db.get_one(m.Job, job_id).attempts = 3
    check_now(stack)
    (alert,) = of_rule(stack, "job_failed")
    assert alert["subject"] == f"job:{job_id}" and alert["severity"] == "high"
    assert alert["title"] == "The job pull_metrics failed 3 times"
    assert alert["detail"]["error"] == "The vendor answered with something we could not read."

    with stack.ctx.sessions.begin() as db:  # it runs out of attempts
        dead = db.get_one(m.Job, job_id)
        dead.status, dead.attempts, dead.finished_at = "dead", 5, now
    stack.clock.advance(timedelta(hours=23))
    check_now(stack)
    sign_in(stack.console, "ops_manager")  # the session of this morning has run out
    (still,) = of_rule(stack, "job_failed")
    assert still["id"] == alert["id"] and still["title"] == "The job pull_metrics failed 5 times"
    stack.clock.advance(timedelta(hours=2))
    check_now(stack)
    assert of_rule(stack, "job_failed") == []


def test_a_break_gets_half_an_hour_to_repair_itself_before_it_raises_an_alert(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "finance")
    now = stack.clock.now()
    yesterday = local_day(now) - timedelta(days=1)
    with stack.ctx.sessions.begin() as db:
        creator = db.scalars(select(m.Creator).order_by(m.Creator.id)).first()
        assert creator is not None
        found = m.ReconciliationBreak(
            kind="revenue",
            creator_id=creator.id,
            day=yesterday,
            sub_key="tip",
            missing_ids=["an-event-the-statement-has"],
            state="repair_requested",
            opened_at=now - 29 * MINUTE,
        )
        db.add(found)
        db.flush()
        break_id, ref = found.id, creator.ref
    check_now(stack)
    assert of_rule(stack, "break_open") == []  # the redelivery still has time

    stack.clock.advance(2 * MINUTE)
    check_now(stack)
    (alert,) = of_rule(stack, "break_open")
    assert alert["subject"] == f"break:{break_id}"
    assert alert["title"] == f"Revenue for {ref} on {yesterday} does not add up"
    assert alert["detail"] == {
        "break_id": break_id,
        "day": yesterday.isoformat(),
        "state": "repair_requested",
        "cell": "tip",
    }
    assert (alert["owner"], alert["runbook"]) == ("Grace Keller", "break-open")

    with stack.ctx.sessions.begin() as db:  # the event arrives and both sides agree
        closed = db.get_one(m.ReconciliationBreak, break_id)
        closed.state, closed.closed_at = "closed", stack.clock.now()
    check_now(stack)
    assert of_rule(stack, "break_open") == []


def test_a_break_whose_repair_failed_raises_its_alert_at_once(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "finance")
    now = stack.clock.now()
    with stack.ctx.sessions.begin() as db:
        creator = db.scalars(select(m.Creator).order_by(m.Creator.id)).first()
        assert creator is not None
        db.add(
            m.ReconciliationBreak(
                kind="revenue",
                creator_id=creator.id,
                day=local_day(now) - timedelta(days=1),
                sub_key="renewal",
                missing_ids=["an-event-the-vendor-lost"],
                state="failed",
                opened_at=now - MINUTE,
            )
        )
    check_now(stack)
    (alert,) = of_rule(stack, "break_open")
    assert alert["detail"]["state"] == "failed" and alert["severity"] == "high"
