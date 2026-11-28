"""Helpers shared by the test suites."""

from __future__ import annotations

from datetime import date

import httpx2
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text

from callboard.db.models import Base
from callboard.settings import Settings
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
        import json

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
