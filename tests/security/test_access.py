"""Who gets in, and what each role may do. Every decision is made on the server."""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import timedelta
from typing import Any

import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient
from sqlalchemy import select

from callboard.asgi import assemble
from callboard.context import Context
from callboard.db import models as m
from callboard.domain.permissions import MATRIX, Action
from callboard.domain.terms import Role
from callboard.log import JsonFormatter
from callboard.web.security import hash_password
from tests.support import ORIGIN, Stack, sign_in

pytestmark = [pytest.mark.integration, pytest.mark.security]

PUBLIC = {
    ("GET", "/api/session/options"),
    ("GET", "/api/session/demo"),
    ("POST", "/api/session/demo"),
    ("POST", "/api/session"),
    ("DELETE", "/api/session"),
}
EXPECTED: dict[Role, set[str]] = {
    Role.ADMIN: {a.value for a in Action},
    Role.OPS_MANAGER: {a.value for a in Action} - {"use_chaos"},
    Role.ACCOUNT_MANAGER: {
        "view_today", "view_portfolio", "view_creator", "view_revenue", "view_systems", "ack_alert",
        "view_accounts", "view_health", "report_health", "manage_health", "view_reports", "export",
        "record_drill",
    },
    Role.OPERATOR: {"view_today", "view_creator", "view_accounts", "view_health", "report_health"},
    Role.FINANCE: {
        "view_portfolio", "view_creator", "view_revenue", "ack_alert", "retry_repair",
        "view_reports", "export",
    },
}  # fmt: skip
# One real route per action. A role that may not do it gets 403. A role that may gets
# anything else: the page, or a 404 or 409 for the made up id.
ROUTE_FOR: dict[Action, tuple[str, str]] = {
    Action.VIEW_TODAY: ("GET", "/api/today"),
    Action.VIEW_PORTFOLIO: ("GET", "/api/portfolio"),
    Action.VIEW_CREATOR: ("GET", "/api/creators"),
    Action.VIEW_SYSTEMS: ("GET", "/api/systems"),
    Action.VIEW_AUDIT: ("GET", "/api/systems/audit"),
    Action.ACK_ALERT: ("GET", "/api/alerts"),
    Action.RESOLVE_ALERT: ("POST", "/api/alerts/999999/resolve"),
    Action.RUN_JOB: ("POST", "/api/systems/schedules/nothing/run"),
    Action.REPLAY: ("POST", "/api/systems/jobs/999999/replay"),
    Action.RECONNECT: ("POST", "/api/systems/integrations/nothing/reconnect"),
    Action.RETRY_REPAIR: ("POST", "/api/breaks/999999/retry"),
    Action.VIEW_ACCOUNTS: ("GET", "/api/accounts"),
    Action.MANAGE_OWNERSHIP: ("DELETE", "/api/absences/999999"),
    Action.VIEW_HEALTH: ("GET", "/api/health-incidents"),
    Action.REPORT_HEALTH: ("POST", "/api/health-incidents/999999/notes"),
    Action.MANAGE_HEALTH: ("POST", "/api/health-incidents/999999/move"),
    Action.VIEW_REPORTS: ("GET", "/api/reports/scorecard"),
    Action.EXPORT: ("GET", "/api/exports/portfolio?format=csv"),
    Action.APPROVE_ACTION: ("POST", "/api/triage/999999/decision"),
    Action.RECORD_DRILL: ("POST", "/api/drills/rollback/completions"),
}


def _walk(routes: list[Any]) -> list[APIRoute]:
    found: list[APIRoute] = []
    for route in routes:
        if isinstance(route, APIRoute):
            found.append(route)
        elif hasattr(route, "original_router"):  # an included router keeps its own routes
            found += _walk(route.original_router.routes)
    return found


def api_routes(client: TestClient) -> list[APIRoute]:
    app: Any = client.app
    return [route for route in _walk(app.router.routes) if route.path.startswith("/api/")]


def declared_action(route: APIRoute) -> Action | None:
    for dependency in route.dependant.dependencies:
        action = getattr(dependency.call, "action", None)
        if action is not None:
            return Action(action)
    return None


def test_no_route_answers_without_a_session(stack: Stack) -> None:
    stack.console.cookies.clear()
    checked = 0
    for route in api_routes(stack.console):
        path = route.path.replace("{creator_id}", "1").replace("{", "").replace("}", "")
        for method in set(route.methods or ()) - {"HEAD", "OPTIONS"}:
            if (method, route.path) in PUBLIC:
                continue
            response = stack.console.request(method, path, headers=ORIGIN, json={})
            assert response.status_code == 401, (
                f"{method} {route.path} answered {response.status_code}"
            )
            checked += 1
    assert checked >= 15
    assert stack.console.get("/upstream/admin/faults").status_code == 401


def test_every_route_declares_the_action_it_needs(stack: Stack) -> None:
    # These take the machine token, not a session. The test above shows that each one
    # answers 401 without it.
    machine_routes = {
        "/api/ops/monitor",
        "/api/ops/statement",
        "/api/ops/statement-job",
        "/api/ops/drill",
    }
    session_routes = {path for _method, path in PUBLIC} | {"/api/session"}
    undeclared = [
        route.path
        for route in api_routes(stack.console)
        if route.path not in machine_routes | session_routes and declared_action(route) is None
    ]
    assert undeclared == []


def test_the_permission_matrix_is_the_table_and_the_routes_obey_it(stack: Stack) -> None:
    assert {role: {a.value for a in actions} for role, actions in MATRIX.items()} == EXPECTED
    for role in Role:
        sign_in(stack.console, role.value)
        for action, (method, path) in ROUTE_FOR.items():
            response = stack.console.request(method, path, headers=ORIGIN)
            allowed = action.value in EXPECTED[role]
            assert (response.status_code != 403) is allowed, (
                f"{role.value} {action.value}: {method} {path} answered {response.status_code}"
            )
        # Chaos is the simulator's admin surface: admin only, and only in demo mode.
        chaos = stack.console.get("/upstream/admin/faults").status_code
        assert chaos == (200 if role is Role.ADMIN else 404)


def test_outside_your_scope_a_creator_does_not_exist(stack: Stack) -> None:
    stack.settle()
    with stack.ctx.sessions() as db:
        creators = db.scalars(select(m.Creator).order_by(m.Creator.id)).all()
        managers = {c.manager_id for c in creators}
    assert len(managers) == 2  # the three test creators are split between two managers

    seen: dict[int, set[int]] = {}
    for nth in range(3):
        me = sign_in(stack.console, "account_manager", nth)
        mine = {c["id"] for c in stack.console.get("/api/creators").json()}
        seen[me["id"]] = mine
        for creator in creators:
            status = stack.console.get(f"/api/creators/{creator.id}").status_code
            assert status == (200 if creator.id in mine else 404)
        rows = stack.console.get("/api/portfolio").json()["rows"]
        assert {row["creator_id"] for row in rows} == mine
    assert sorted(len(v) for v in seen.values()) == [0, 1, 2]


def test_an_operator_sees_only_their_accounts_and_never_revenue(stack: Stack) -> None:
    stack.settle()
    me = sign_in(stack.console, "operator")
    with stack.ctx.sessions() as db:
        mine = set(
            db.scalars(
                select(m.Ownership.account_id).where(
                    (m.Ownership.primary_id == me["id"]) | (m.Ownership.backup_id == me["id"])
                )
            )
        )
    creator = stack.console.get("/api/creators").json()[0]
    detail = stack.console.get(f"/api/creators/{creator['id']}").json()
    assert detail["shows_revenue"] is False and detail["commission_bps"] is None
    assert detail["by_type"] == [] and detail["reconciliation"] == []
    assert not {"gross_revenue", "net_revenue", "new_subscribers"} & set(detail["figures"])
    assert not {"gross_revenue", "net_revenue"} & {s["metric"] for s in detail["series"]}
    assert {account["id"] for account in detail["accounts"]} <= mine
    today = stack.console.get("/api/today").json()
    assert today["by_operator"] == []
    assert {item["account_id"] for item in today["due"]} <= mine
    assert stack.console.get("/api/portfolio").status_code == 403


def test_finance_sees_revenue_for_everyone_and_nothing_about_integrations(stack: Stack) -> None:
    stack.settle()
    sign_in(stack.console, "finance")
    rows = stack.console.get("/api/portfolio").json()["rows"]
    assert len(rows) == 3 and all("net_revenue" in row["figures"] for row in rows)
    assert stack.console.get("/api/systems").status_code == 403
    assert stack.console.get("/api/today").status_code == 403


def test_a_write_from_another_origin_is_refused(stack: Stack) -> None:
    sign_in(stack.console, "admin")
    path = "/api/systems/schedules/sweep/run"
    foreign = stack.console.post(path, headers={"Origin": "https://elsewhere.example"})
    missing = stack.console.post(path)
    ours = stack.console.post(path, headers=ORIGIN)
    assert foreign.status_code == missing.status_code == 403
    assert foreign.json()["code"] == "bad_origin"
    assert ours.status_code == 200
    stack.console.cookies.clear()
    cross_site_sign_in = stack.console.post(
        "/api/session/demo", json={"person_id": 1}, headers={"Origin": "https://elsewhere.example"}
    )
    assert cross_site_sign_in.status_code == 403


def test_the_demo_routes_do_not_exist_without_demo_mode(agency: Context) -> None:
    locked = replace(agency, settings=replace(agency.settings, demo_mode=False))
    with TestClient(assemble(locked)) as client:
        assert client.get("/api/session/options").json()["demo_mode"] is False
        assert client.get("/api/session/demo").status_code == 404
        assert client.post(
            "/api/session/demo", json={"person_id": 1}, headers=ORIGIN
        ).status_code in (404, 405)
        assert "/api/session/demo" not in {route.path for route in api_routes(client)}
    with TestClient(assemble(agency)) as client:
        assert len(client.get("/api/session/demo").json()) == 11


def test_password_sign_in_sets_a_careful_cookie_and_limits_attempts(agency: Context) -> None:
    secure = replace(
        agency, settings=replace(agency.settings, public_base_url="https://callboard.example")
    )
    origin = {"Origin": "https://callboard.example"}
    with secure.sessions.begin() as db:
        db.add(
            m.Person(
                email="real.person@kestrellane.example",
                name="Real Person",
                role="finance",
                password_hash=hash_password("correct horse battery"),
                created_at=secure.clock.now(),
            )
        )
    good = {"email": "Real.Person@kestrellane.example", "password": "correct horse battery"}
    bad = {**good, "password": "wrong"}
    with TestClient(assemble(secure), base_url="https://callboard.example") as client:
        for _ in range(5):
            refused = client.post("/api/session", json=bad, headers=origin)
            assert refused.status_code == 401
        limited = client.post("/api/session", json=good, headers=origin)
        assert limited.status_code == 429 and limited.headers["Retry-After"] == "900"
        unknown = client.post(
            "/api/session", json={**bad, "email": "nobody@x.example"}, headers=origin
        )
        assert unknown.json()["message"] == refused.json()["message"]  # no hint about which part

        secure.clock.advance(timedelta(minutes=16))  # type: ignore[attr-defined]
        signed = client.post("/api/session", json=good, headers=origin)
        cookie = signed.headers["set-cookie"].lower()
        assert signed.status_code == 200 and signed.json()["role"] == "finance"
        assert "httponly" in cookie and "samesite=lax" in cookie and "secure" in cookie
        assert client.get("/api/session").json()["name"] == "Real Person"
        assert client.delete("/api/session", headers=origin).status_code == 204
        assert client.get("/api/session").status_code == 401
    with secure.sessions() as db:
        stored = db.scalars(select(m.Person).where(m.Person.name == "Real Person")).one()
        assert stored.password_hash and stored.password_hash.startswith("$argon2id$")
        assert db.scalars(select(m.SessionRow)).all() == []


def test_the_machine_route_needs_the_machine_token(stack: Stack) -> None:
    report = {"ok": True, "source": "test", "checks": [{"name": "health", "ok": True}]}
    token = stack.ctx.settings.machine_token
    assert stack.console.post("/api/ops/monitor", json=report).status_code == 401
    wrong = stack.console.post(
        "/api/ops/monitor", json=report, headers={"Authorization": "Bearer x"}
    )
    right = stack.console.post(
        "/api/ops/monitor", json=report, headers={"Authorization": f"Bearer {token}"}
    )
    assert (wrong.status_code, right.status_code) == (401, 200)
    assert stack.console.get("/status").json()["monitor_checks_7d"] == 1


def test_the_logs_hold_identifiers_and_no_personal_data(
    stack: Stack, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.INFO)
    stack.fault("youtube", "token_expiry", strength=2, minutes=5)
    stack.settle()
    stack.advance(timedelta(minutes=20))
    me = sign_in(stack.console, "admin")
    stack.console.get("/api/today")
    stack.console.post("/webhooks/links", content="{}", headers={"X-Delivery-Id": "d"})
    formatter = JsonFormatter()
    lines = "\n".join(formatter.format(record) for record in caplog.records)
    assert lines.count("\n") > 50
    # A request line says who asked, by id. A request with no session says nobody.
    asked = [line for line in lines.split("\n") if '"path":"/api/today"' in line]
    assert asked and f'"actor_id":{me["id"]},' in asked[-1] + ","
    refused = [line for line in lines.split("\n") if '"path":"/webhooks/links"' in line]
    assert refused and '"actor_id":null' in refused[-1]
    with stack.ctx.sessions() as db:
        people = db.scalars(select(m.Person)).all()
        handles = set(db.scalars(select(m.Account.handle)))
    settings = stack.ctx.settings
    forbidden = [
        *[person.email for person in people],
        *[person.name for person in people],
        *handles,
        settings.machine_token,
        settings.webhook_secret,
        settings.secret_key,
        "Bearer ",
    ]
    leaked = [needle for needle in forbidden if needle in lines]
    assert leaked == []
