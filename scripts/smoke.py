"""Smoke test for a running Callboard. Standard library only, so it runs anywhere Python does.

    python scripts/smoke.py --base-url http://127.0.0.1:8000

It asks seven questions, in order, the way a person checking a deploy would:

    health      does the process answer
    release     which version and commit is live
    ready       does the database answer, is the scheduler alive, is the queue moving
    sign in     can a person get a session
    roll up     does every figure on the portfolio carry its whole contract
    freshness   is any integration stale without the console saying so
    sign out    is the session that was written removed again

CI runs it against the image it has just built. The outside monitor runs it against the live
service every fifteen minutes and posts the result back with --report.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from http.cookiejar import CookieJar
from typing import Any, Protocol

CONTRACT = frozenset(
    {
        "value", "unit", "status", "reason", "source", "period_start", "period_end", "timezone",
        "basis", "pulled_at", "run_id", "cells", "excluded", "exclusions", "estimate", "restated",
    }
)  # fmt: skip
STATUSES = frozenset({"verified", "unverified", "mismatch", "stale"})
FRESH_WITHIN = timedelta(minutes=45)
SMOKE_ROLE = "ops_manager"


@dataclass(frozen=True)
class Reply:
    status: int
    body: Any


class Http(Protocol):
    def __call__(
        self,
        method: str,
        path: str,
        body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Reply: ...


class UrlHttp:
    """Plain HTTP with a cookie jar, so the session cookie is kept between calls."""

    def __init__(self, base_url: str, timeout: float = 20.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(CookieJar()))

    def __call__(
        self,
        method: str,
        path: str,
        body: Mapping[str, Any] | None = None,
        headers: Mapping[str, str] | None = None,
    ) -> Reply:
        data = json.dumps(body).encode() if body is not None else None
        request = urllib.request.Request(self.base_url + path, data=data, method=method)
        request.add_header("Accept", "application/json")
        request.add_header("User-Agent", "callboard-smoke")
        if data is not None:
            request.add_header("Content-Type", "application/json")
        for name, value in (headers or {}).items():
            request.add_header(name, value)
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                return Reply(response.status, _parse(response.read()))
        except urllib.error.HTTPError as error:
            return Reply(error.code, _parse(error.read()))


def _parse(raw: bytes) -> Any:
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


class Failed(Exception):
    """A check did not hold. The message is what the report shows."""


@dataclass
class Check:
    name: str
    ok: bool
    detail: str
    ms: int


@dataclass
class Result:
    ok: bool
    commit: str | None
    checks: list[Check] = field(default_factory=list)

    def failed(self) -> list[str]:
        return [check.name for check in self.checks if not check.ok]


def expect(condition: bool, message: str) -> None:
    if not condition:
        raise Failed(message)


def figures_in(payload: Any) -> list[dict[str, Any]]:
    """Every figure anywhere in a response, however deeply it sits."""
    if isinstance(payload, dict):
        if {"value", "status", "source"} <= set(payload):
            return [payload]
        return [figure for value in payload.values() for figure in figures_in(value)]
    if isinstance(payload, list):
        return [figure for value in payload for figure in figures_in(value)]
    return []


def check_health(http: Http) -> str:
    reply = http("GET", "/healthz")
    expect(reply.status == 200, f"/healthz answered {reply.status}")
    expect(reply.body == {"status": "ok"}, "/healthz did not say ok")
    return "the process answers"


def check_release(http: Http, expect_commit: str | None, found: dict[str, str]) -> str:
    reply = http("GET", "/status")
    expect(reply.status == 200, f"/status answered {reply.status}")
    commit = str(reply.body.get("commit") or "unknown")
    found["commit"] = commit
    if expect_commit:
        same = commit.startswith(expect_commit[:7]) or expect_commit.startswith(commit[:7])
        expect(same, f"commit {commit[:12]} is live, expected {expect_commit[:12]}")
    return f"version {reply.body.get('version')}, commit {commit[:12]}"


def check_ready(http: Http) -> str:
    reply = http("GET", "/readyz")
    body = reply.body or {}
    since, lag = body.get("scheduler_seconds"), body.get("queue_lag_seconds")
    expect(
        reply.status == 200 and body.get("ready") is True,
        f"not ready: scheduler ticked {since} s ago, queue lag {lag} s",
    )
    return f"scheduler ticked {since} s ago, queue lag {lag} s"


def check_sign_in(http: Http, origin: str, environ: Mapping[str, str]) -> str:
    """Through the demo route when the deployment offers it, else with a monitor account
    named in SMOKE_EMAIL and SMOKE_PASSWORD."""
    same_origin = {"Origin": origin}
    email, password = environ.get("SMOKE_EMAIL"), environ.get("SMOKE_PASSWORD")
    if email and password:
        reply = http("POST", "/api/session", {"email": email, "password": password}, same_origin)
        expect(reply.status == 200, f"password sign in answered {reply.status}")
        how = "with the monitor account"
    else:
        options = http("GET", "/api/session/options")
        expect(options.status == 200, f"/api/session/options answered {options.status}")
        expect(
            options.body.get("demo_mode") is True,
            "demo mode is off and no SMOKE_EMAIL and SMOKE_PASSWORD are set",
        )
        people = http("GET", "/api/session/demo")
        expect(people.status == 200, f"/api/session/demo answered {people.status}")
        wanted = [person for person in people.body if person["role"] == SMOKE_ROLE]
        expect(bool(wanted), f"no demo person has the role {SMOKE_ROLE}")
        reply = http("POST", "/api/session/demo", {"person_id": wanted[0]["id"]}, same_origin)
        expect(reply.status == 200, f"demo sign in answered {reply.status}")
        how = "through the demo route"
    me = http("GET", "/api/session")
    expect(me.status == 200, f"the session was not kept: /api/session answered {me.status}")
    expect(me.body["id"] == reply.body["id"], "the session belongs to someone else")
    return f"signed in {how} as {me.body['role']}"


def check_rollup(http: Http) -> str:
    reply = http("GET", "/api/portfolio")
    expect(reply.status == 200, f"/api/portfolio answered {reply.status}")
    figures = figures_in(reply.body)
    expect(bool(figures), "the portfolio holds no figures")
    for figure in figures:
        missing = sorted(CONTRACT - set(figure))
        expect(not missing, f"a figure lacks {', '.join(missing)}")
        expect(figure["status"] in STATUSES, f"a figure has the status {figure['status']!r}")
        expect(bool(figure["source"]) and bool(figure["timezone"]), "a figure names no source")
        if figure["status"] == "verified":
            expect(figure["pulled_at"] is not None, "a verified figure has no pull time")
            expect(figure["excluded"] == 0, "a verified figure leaves cells out")
    verified = sum(1 for figure in figures if figure["status"] == "verified")
    return f"{len(figures)} figures with the whole contract, {verified} verified"


def check_freshness(http: Http) -> str:
    """Stale data is only a failure when the console does not say so. An integration the
    console already shows as degraded or in need of a reconnect has an alert and an owner."""
    reply = http("GET", "/api/systems")
    expect(reply.status == 200, f"/api/systems answered {reply.status}")
    as_of = datetime.fromisoformat(reply.body["as_of"])
    overdue = reply.body["queue"]["oldest_due_seconds"] or 0
    expect(overdue < 900, f"the oldest due job has waited {overdue} s")
    flagged, silent = [], []
    for integration in reply.body["integrations"]:
        last = integration["last_success_at"]
        if integration["state"] != "ok":
            flagged.append(integration["kind"])
        elif last is None or as_of - datetime.fromisoformat(last) > FRESH_WITHIN:
            silent.append(integration["kind"])
    expect(not silent, "stale and not flagged in the console: " + ", ".join(sorted(silent)))
    total = len(reply.body["integrations"])
    note = (
        f", {len(flagged)} flagged in the console ({', '.join(sorted(flagged))})" if flagged else ""
    )
    return f"{total} integrations, none silently stale{note}"


def check_sign_out(http: Http, origin: str) -> str:
    reply = http("DELETE", "/api/session", None, {"Origin": origin})
    expect(reply.status == 204, f"sign out answered {reply.status}")
    after = http("GET", "/api/session")
    expect(after.status == 401, f"the session still works after sign out ({after.status})")
    return "the session that was written is gone"


def run(
    http: Http,
    origin: str,
    *,
    expect_commit: str | None = None,
    environ: Mapping[str, str] | None = None,
    timer: Callable[[], float] = time.perf_counter,
) -> Result:
    environ = os.environ if environ is None else environ
    found: dict[str, str] = {}
    plan: list[tuple[str, Callable[[], str], bool]] = [
        ("health", lambda: check_health(http), False),
        ("release", lambda: check_release(http, expect_commit, found), False),
        ("ready", lambda: check_ready(http), False),
        ("sign in", lambda: check_sign_in(http, origin, environ), False),
        ("roll up", lambda: check_rollup(http), True),
        ("freshness", lambda: check_freshness(http), True),
        ("sign out", lambda: check_sign_out(http, origin), True),
    ]
    checks: list[Check] = []
    signed_in = False
    for name, check, needs_session in plan:
        started = timer()
        if needs_session and not signed_in:
            checks.append(Check(name, False, "not run: sign in failed", 0))
            continue
        try:
            detail, ok = check(), True
        except Failed as failure:
            detail, ok = str(failure), False
        except (OSError, KeyError, TypeError, ValueError, AttributeError) as error:
            # No connection, or an answer in a shape the check did not expect.
            detail, ok = f"{type(error).__name__}: {error}"[:200], False
        if name == "sign in":
            signed_in = ok
        checks.append(Check(name, ok, detail, round((timer() - started) * 1000)))
    return Result(ok=all(check.ok for check in checks), commit=found.get("commit"), checks=checks)


def run_until(
    attempt: Callable[[], Result],
    seconds: float,
    *,
    pause: float = 15.0,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> tuple[Result, int]:
    """Try again until every check passes or the time runs out. Returns the last result and
    how many attempts it took. A deploy needs a minute to come up, and one dropped request
    is not an outage."""
    deadline = clock() + seconds
    attempts = 1
    result = attempt()
    while not result.ok and clock() < deadline:
        sleep(pause)
        attempts += 1
        result = attempt()
    return result, attempts


def report(http: Http, result: Result, source: str, token: str) -> bool:
    """Post the result to the console, so uptime on the Systems page comes from outside."""
    body = {
        "ok": result.ok,
        "source": source,
        "commit": result.commit,
        "checks": [asdict(check) for check in result.checks],
    }
    try:
        reply = http("POST", "/api/ops/monitor", body, {"Authorization": f"Bearer {token}"})
    except OSError:
        return False
    return reply.status == 200


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Smoke test a running Callboard.")
    parser.add_argument("--base-url", default=os.environ.get("LIVE_URL"), help="or set LIVE_URL")
    parser.add_argument("--expect-commit", help="fail unless this commit is the one that is live")
    parser.add_argument(
        "--retry-for", type=float, default=0, help="keep trying for this many seconds"
    )
    parser.add_argument("--json", dest="json_path", help="write the result to this file")
    parser.add_argument(
        "--report", action="store_true", help="post the result; needs MACHINE_TOKEN"
    )
    parser.add_argument("--source", default="manual", help="who is asking, for the report")
    options = parser.parse_args(argv)
    if not options.base_url:
        parser.error("give --base-url or set LIVE_URL")
    base_url = str(options.base_url).rstrip("/")
    http = UrlHttp(base_url)

    def attempt() -> Result:
        return run(UrlHttp(base_url), base_url, expect_commit=options.expect_commit)

    result, attempts = run_until(attempt, options.retry_for)

    print(f"{base_url} at {datetime.now(UTC):%Y-%m-%d %H:%M} UTC")
    for check in result.checks:
        mark = "ok  " if check.ok else "FAIL"
        print(f"  {mark} {check.name:<10} {check.detail} ({check.ms} ms)")
    tries = "" if attempts == 1 else f" on attempt {attempts}"
    print(f"All checks passed{tries}." if result.ok else f"Failed: {', '.join(result.failed())}")

    reported: bool | None = None
    if options.report:
        token = os.environ.get("MACHINE_TOKEN")
        if token:
            reported = report(http, result, options.source, token)
            print("Reported to the console." if reported else "Could not report.")
        else:
            reported = False
            print("MACHINE_TOKEN is not set, so nothing was reported.")
    if options.json_path:
        summary = {
            "ok": result.ok,
            "base_url": base_url,
            "commit": result.commit,
            "reported": reported,
            "attempts": attempts,
            "failed": result.failed(),
            "checks": [asdict(check) for check in result.checks],
        }
        with open(options.json_path, "w", encoding="utf-8") as handle:
            json.dump(summary, handle, indent=2)
    return 0 if result.ok else 1


if __name__ == "__main__":
    sys.exit(main())
