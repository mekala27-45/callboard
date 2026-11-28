from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from callboard.asgi import assemble
from callboard.clock import FakeClock
from callboard.context import Context, build_context
from callboard.db.migrate import upgrade
from callboard.db.seed import seed
from callboard.db.session import make_engine
from callboard.domain.days import local_day
from callboard.settings import Settings, normalize_database_url
from tests.support import reset_database, small_world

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


@pytest.fixture(scope="session")
def migrated(settings: Settings) -> Iterator[Engine]:
    """A real Postgres, emptied and migrated once for the whole run."""
    engine = make_engine(settings.database_url, pool_size=2, fast_commits=True)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS app CASCADE"))
        connection.execute(text("DROP SCHEMA IF EXISTS upstream CASCADE"))
    upgrade(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(START)


@pytest.fixture
def ctx(settings: Settings, clock: FakeClock, migrated: Engine) -> Iterator[Context]:
    reset_database(migrated)
    context = build_context(settings, clock=clock, fast_commits=True)
    yield context
    context.upstream.close()
    context.engine.dispose()


@pytest.fixture
def db(ctx: Context) -> Iterator[Session]:
    with ctx.sessions() as session:
        yield session


@pytest.fixture
def agency(ctx: Context) -> Context:
    """The context with a three creator agency written to the database."""
    now = ctx.clock.now()
    with ctx.sessions.begin() as session:
        seed(session, ctx.settings, now, small_world(local_day(now)))
    return ctx


@pytest.fixture
def client(ctx: Context) -> Iterator[TestClient]:
    with TestClient(assemble(ctx)) as test_client:
        yield test_client
