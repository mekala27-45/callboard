"""The smoke test, run against the whole stack in one process.

The same script checks every image in CI and the live service every fifteen minutes, so it
gets its own tests: it must pass on a healthy system and fail for the right reason on a sick
one.
"""

from __future__ import annotations

import itertools
from collections.abc import Callable, Mapping
from datetime import timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from callboard.db import models as m
from callboard.web.security import hash_password
from scripts import smoke
from tests.support import Stack

pytestmark = pytest.mark.integration

ORIGIN = "http://testserver"
NAMES = ["health", "release", "ready", "sign in", "roll up", "freshness", "sign out"]


class ClientHttp:
    """The in process client, speaking the small interface the smoke test asks for."""

    def __init__(self, client: TestClient) -> None:
        self.client = client

    def __call__(
        self,
        method: str,
        path: str,
        body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> smoke.Reply:
        response = self.client.request(method, path, json=body, headers=dict(headers or {}))
        try:
            parsed = response.json() if response.content else None
        except ValueError:
            parsed = None
        return smoke.Reply(response.status_code, parsed)


def run(stack: Stack, **more: Any) -> smoke.Result:
    stack.console.cookies.clear()
    more.setdefault("environ", {})
    return smoke.run(ClientHttp(stack.console), ORIGIN, **more)


def detail(result: smoke.Result, name: str) -> str:
    return next(check.detail for check in result.checks if check.name == name)


def set_integration(stack: Stack, kind: str, state: str, minutes_ago: int | None) -> None:
    last = None if minutes_ago is None else stack.clock.now() - timedelta(minutes=minutes_ago)
    with stack.ctx.sessions.begin() as db:
        db.execute(
            text(
                "UPDATE app.integrations SET state = :state, last_success_at = :last "
                "WHERE kind = :kind"
            ),
            {"state": state, "last": last, "kind": kind},
        )


def test_a_healthy_system_passes_every_check_and_keeps_no_session(stack: Stack) -> None:
    stack.settle()
    result = run(stack, expect_commit="test")
    assert [check.name for check in result.checks] == NAMES
    assert result.ok and result.failed() == [] and result.commit == "test"
    assert detail(result, "sign in") == "signed in through the demo route as ops_manager"
    assert "figures with the whole contract" in detail(result, "roll up")
    assert detail(result, "freshness") == "7 integrations, none silently stale"
    assert stack.console.get("/api/session").status_code == 401
    with stack.ctx.sessions() as db:
        assert db.query(m.SessionRow).count() == 0  # the one write it made is cleaned up


def test_a_stopped_scheduler_fails_the_ready_check_and_nothing_else(stack: Stack) -> None:
    stack.settle()
    stack.clock.advance(timedelta(minutes=5))  # nothing runs: no scheduler, no worker
    result = run(stack)
    assert result.failed() == ["ready"]
    assert detail(result, "ready") == "not ready: scheduler ticked 300 s ago, queue lag 0 s"


def test_staleness_fails_only_when_the_console_is_silent_about_it(stack: Stack) -> None:
    stack.settle()
    set_integration(stack, "youtube", "ok", minutes_ago=120)
    silent = run(stack)
    assert silent.failed() == ["freshness"]
    assert detail(silent, "freshness") == "stale and not flagged in the console: youtube"

    # The same age, but the console says the integration needs a reconnect. That has an
    # alert, an owner and a runbook, so the outside check has nothing to add.
    set_integration(stack, "youtube", "needs_reconnect", minutes_ago=120)
    flagged = run(stack)
    assert flagged.ok
    assert detail(flagged, "freshness").endswith("1 flagged in the console (youtube)")

    set_integration(stack, "youtube", "ok", minutes_ago=None)  # never pulled, and no flag
    assert run(stack).failed() == ["freshness"]


def test_another_commit_than_the_expected_one_fails_the_release_check(stack: Stack) -> None:
    stack.settle()
    result = run(stack, expect_commit="0123abc4567")
    assert result.failed() == ["release"] and result.commit == "test"
    assert detail(result, "release") == "commit test is live, expected 0123abc4567"


def test_a_monitor_account_signs_in_with_a_password_and_a_wrong_one_stops_the_run(
    stack: Stack,
) -> None:
    stack.settle()
    with stack.ctx.sessions.begin() as db:
        db.add(
            m.Person(
                email="monitor@kestrellane.example",
                name="Outside Monitor",
                role="ops_manager",
                password_hash=hash_password("a long monitor passphrase"),
                created_at=stack.clock.now(),
            )
        )
    account = {"SMOKE_EMAIL": "monitor@kestrellane.example"}
    good = run(stack, environ={**account, "SMOKE_PASSWORD": "a long monitor passphrase"})
    assert good.ok
    assert detail(good, "sign in") == "signed in with the monitor account as ops_manager"

    bad = run(stack, environ={**account, "SMOKE_PASSWORD": "not it"})
    assert bad.failed() == ["sign in", "roll up", "freshness", "sign out"]
    assert detail(bad, "sign in") == "password sign in answered 401"
    assert detail(bad, "roll up") == "not run: sign in failed"


def test_the_result_is_posted_to_the_console_with_the_machine_token(stack: Stack) -> None:
    stack.settle()
    http = ClientHttp(stack.console)
    result = run(stack)
    assert smoke.report(http, result, "test-run", "not the token") is False
    assert smoke.report(http, result, "test-run", stack.ctx.settings.machine_token) is True
    with stack.ctx.sessions() as db:
        stored = db.query(m.MonitorCheck).one()
        assert (stored.ok, stored.source, stored.commit) == (True, "test-run", "test")
        assert [check["name"] for check in stored.checks] == NAMES


def ticking(step: float = 15.0) -> Callable[[], float]:
    """A clock that moves one step every time it is read, starting at zero."""
    ticks = itertools.count(0.0, step)
    return lambda: next(ticks)


def test_a_failing_run_is_tried_again_until_it_passes_or_the_time_is_up(stack: Stack) -> None:
    stack.settle()
    naps: list[float] = []

    def heal_on_the_second_nap(seconds: float) -> None:
        naps.append(seconds)
        if len(naps) == 2:
            set_integration(stack, "youtube", "ok", minutes_ago=1)

    set_integration(stack, "youtube", "ok", minutes_ago=None)
    result, attempts = smoke.run_until(
        lambda: run(stack), 120, sleep=heal_on_the_second_nap, clock=ticking()
    )
    assert result.ok and attempts == 3 and naps == [15.0, 15.0]

    set_integration(stack, "youtube", "ok", minutes_ago=None)
    naps.clear()
    result, attempts = smoke.run_until(lambda: run(stack), 30, sleep=naps.append, clock=ticking())
    assert result.failed() == ["freshness"] and attempts == 2  # at 0 and 15 s; at 30 time is up
    assert naps == [15.0]

    result, attempts = smoke.run_until(lambda: run(stack), 0, sleep=naps.append, clock=ticking())
    assert result.failed() == ["freshness"] and attempts == 1  # no second try unless asked for
