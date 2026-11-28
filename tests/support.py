"""Helpers shared by the test suites."""

from __future__ import annotations

import contextlib
import json
import random
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any

import httpx2
from fastapi.testclient import TestClient
from sqlalchemy import Engine, select, text
from sqlalchemy.orm import sessionmaker

from callboard.asgi import assemble
from callboard.clock import FakeClock
from callboard.context import Context
from callboard.db import models as m
from callboard.db.models import Base
from callboard.db.seed import seed
from callboard.ingest.pulls import request_history
from callboard.ingest.vendor import NeedsReconnect, Vendor, VendorThrottled, VendorUnavailable
from callboard.queue import scheduler
from callboard.queue.worker import Worker
from callboard.settings import Settings
from callboard.upstream.app import create_upstream_app
from callboard.upstream.emitter import Emitter, sign
from callboard.upstream.simulator import Simulator
from callboard.world import WorldCreator, build_world, client_secret_for


def small_world(anchor: date) -> tuple[WorldCreator, ...]:
    """Three creators: one on all five platforms, one on four, and one sandbox."""
    world = build_world(anchor)
    return (world[0], world[12], world[20])


def reset_database(engine: Engine) -> None:
    """Empty every table of both schemas. Faster than rebuilding the schema for each test."""
    tables = [f"{table.schema}.{table.name}" for table in Base.metadata.sorted_tables]
    with engine.begin() as connection:
        upstream = connection.execute(
            text("SELECT tablename FROM pg_tables WHERE schemaname = 'upstream'")
        ).scalars()
        tables.extend(f"upstream.{name}" for name in upstream)
        connection.execute(text(f"TRUNCATE TABLE {', '.join(tables)} RESTART IDENTITY CASCADE"))


class ConsoleStub:
    """Stands in for the console's webhook intake and remembers what it was sent."""

    def __init__(self) -> None:
        self.requests: list[httpx2.Request] = []
        self.status = 200

    def handler(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        return httpx2.Response(self.status)

    def event_ids(self) -> list[str]:
        return [
            event["id"]
            for request in self.requests
            for event in json.loads(request.content)["events"]
        ]


def bearer(vendor: TestClient, settings: Settings, integration: str) -> dict[str, str]:
    """Ask the simulated vendor for a token the way the console would."""
    response = vendor.post(
        "/oauth/token",
        json={
            "grant_type": "client_credentials",
            "client_id": integration,
            "client_secret": client_secret_for(settings.machine_token, integration),
        },
    )
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@dataclass
class Stack:
    """The console and the simulator in one process, joined by HTTP clients and one fake clock."""

    ctx: Context
    sim: Simulator
    console: TestClient
    vendor: TestClient
    clock: FakeClock
    emitter: Emitter
    worker: Worker

    def settle(self) -> None:
        """Run every moving part until nothing more is due at the current time."""
        for _ in range(60):
            emitted = self.emitter.tick()
            scheduled = scheduler.tick(self.ctx)
            ran = self.worker.drain()
            if not (emitted["queued"] or emitted["sent"] or scheduled or ran):
                return
        raise AssertionError("The system did not settle.")

    def advance(self, delta: timedelta, step: timedelta = timedelta(minutes=10)) -> None:
        """Let time pass in steps, with everything that falls due running at each step."""
        remaining = delta
        while remaining > timedelta(0):
            move = min(step, remaining)
            self.clock.advance(move)
            remaining -= move
            self.settle()

    def fault(self, integration: str, kind: str, **more: Any) -> dict[str, Any]:
        response = self.vendor.post(
            "/admin/faults", json={"integration": integration, "kind": kind, "strength": 3, **more}
        )
        assert response.status_code == 201, response.text
        body: dict[str, Any] = response.json()
        return body

    def reconnect_all(self) -> None:
        """What a person does from the runbook: reconnect whatever says it needs it."""
        with self.ctx.sessions() as db:
            kinds = list(
                db.scalars(
                    select(m.Integration.kind).where(m.Integration.state == "needs_reconnect")
                )
            )
        for kind in kinds:
            # If the vendor still refuses, the next call tries again once the fault has cleared.
            with contextlib.suppress(NeedsReconnect, VendorUnavailable, VendorThrottled):
                Vendor(self.ctx, kind).reconnect()

    def set_schedule(self, name: str, *, enabled: bool) -> None:
        with self.ctx.sessions.begin() as db:
            db.execute(
                text("UPDATE app.schedules SET enabled = :enabled WHERE name = :name"),
                {"enabled": enabled, "name": name},
            )


def deliver(
    stack: Stack,
    source: str,
    events: list[dict[str, Any]],
    delivery_id: str,
    *,
    secret: str | None = None,
    signed_at: datetime | None = None,
    kind: str = "live",
) -> Any:
    """Post one webhook to the console the way the vendor would, signed and stamped."""
    at = signed_at or stack.clock.now()
    body = json.dumps(
        {
            "delivery_id": delivery_id,
            "kind": kind,
            "sent_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "events": events,
        }
    )
    timestamp = str(int(at.timestamp()))
    signature = sign(secret or stack.ctx.settings.webhook_secret, timestamp, body)
    return stack.console.post(
        f"/webhooks/{source}",
        content=body,
        headers={
            "Content-Type": "application/json",
            "X-Delivery-Id": delivery_id,
            "X-Timestamp": timestamp,
            "X-Signature": f"sha256={signature}",
        },
    )


def sale(
    number: int,
    at: datetime,
    *,
    cents: int = 1000,
    kind: str = "tip",
    creator: str = "cr_001",
) -> dict[str, Any]:
    return {
        "id": f"ev_test_{number:03d}",
        "type": kind,
        "creator": creator,
        "gross_cents": cents,
        "currency": "USD",
        "fan": f"fan_{number:03d}",
        "occurred_at": at.strftime("%Y-%m-%dT%H:%M:%SZ"),
    }


def figures(stack: Stack, kind: str = "revenue") -> list[tuple[Any, ...]]:
    """Every cell of one kind that holds something, in a stable order."""
    with stack.ctx.sessions() as db:
        rows = db.execute(
            text(
                """
                SELECT creator_id, COALESCE(account_id, 0), day, sub_key, status, value, count
                FROM app.figure_status
                WHERE kind = :kind AND (count > 0 OR status <> 'unverified')
                ORDER BY 1, 2, 3, 4
                """
            ),
            {"kind": kind},
        ).all()
    return [tuple(row) for row in rows]


@contextlib.contextmanager
def build_stack(
    settings: Settings,
    engine: Engine,
    clock: FakeClock,
    world: Sequence[WorldCreator],
    history_days: int,
    jitter_seed: int = 7,
) -> Iterator[Stack]:
    """Console and simulator wired to each other in one process.

    The connectors reach the simulator through an in process client, and the simulator
    reaches the webhook intake the same way. The agency is seeded and the first backfill is
    requested but not yet run.
    """
    with contextlib.ExitStack() as cleanup:
        placeholder = cleanup.enter_context(httpx2.Client(base_url="http://console"))
        simulator = Simulator(
            settings=settings,
            clock=clock,
            engine=engine,
            console=placeholder,
            creators=world,
            history_days=history_days,
        )
        vendor = cleanup.enter_context(
            TestClient(create_upstream_app(simulator, lambda _request: "test"))
        )
        context = Context(
            settings=settings,
            clock=clock,
            engine=engine,
            sessions=sessionmaker(engine, expire_on_commit=False),
            upstream=vendor,
        )
        console = cleanup.enter_context(TestClient(assemble(context, simulator)))
        simulator.console = console
        emitter = Emitter(simulator)
        emitter.prepare()
        with context.sessions.begin() as session:
            seed(session, settings, clock.now(), world, history_days=history_days)
            request_history(session, clock.now())
        yield Stack(
            ctx=context,
            sim=simulator,
            console=console,
            vendor=vendor,
            clock=clock,
            emitter=emitter,
            worker=Worker(context, rng=random.Random(jitter_seed)),
        )


ORIGIN = {"Origin": "http://testserver"}


def sign_in(client: TestClient, role: str, nth: int = 0) -> dict[str, Any]:
    """Sign in as the nth seeded demo person with a role, the way the demo page does."""
    client.cookies.clear()
    people = [p for p in client.get("/api/session/demo").json() if p["role"] == role]
    response = client.post(
        "/api/session/demo", json={"person_id": people[nth]["id"]}, headers=ORIGIN
    )
    assert response.status_code == 200, response.text
    me: dict[str, Any] = response.json()
    return me
