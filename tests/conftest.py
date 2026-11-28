from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient

from callboard.asgi import assemble
from callboard.clock import FakeClock
from callboard.context import Context, build_context
from callboard.settings import Settings, normalize_database_url

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL", "postgresql://callboard:callboard@127.0.0.1:5432/callboard_test"
)
# A Saturday morning in New York, well away from a clock change.
START = datetime(2026, 11, 14, 15, 0, tzinfo=UTC)


@pytest.fixture(scope="session")
def settings() -> Settings:
    return Settings(
        database_url=normalize_database_url(TEST_DATABASE_URL),
        secret_key=secrets.token_urlsafe(32),
        webhook_secret=secrets.token_urlsafe(32),
        machine_token=secrets.token_urlsafe(32),
        public_base_url="http://testserver",
        demo_mode=True,
        environment="ci",
        commit="test",
    )


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(START)


@pytest.fixture
def ctx(settings: Settings, clock: FakeClock) -> Iterator[Context]:
    context = build_context(settings, clock=clock, fast_commits=True)
    yield context
    context.engine.dispose()


@pytest.fixture
def client(ctx: Context) -> Iterator[TestClient]:
    with TestClient(assemble(ctx)) as test_client:
        yield test_client
