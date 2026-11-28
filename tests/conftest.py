from __future__ import annotations

import os
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime

import httpx2
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session

from callboard import tasks  # noqa: F401  registers the job handlers
from callboard.asgi import assemble
from callboard.clock import FakeClock
from callboard.context import Context, build_context
from callboard.db.migrate import upgrade
from callboard.db.seed import seed
from callboard.db.session import make_engine
from callboard.domain.days import local_day
from callboard.settings import Settings, normalize_database_url
from callboard.upstream.app import create_upstream_app
from callboard.upstream.emitter import Emitter
from callboard.upstream.simulator import Simulator, init_schema
from tests.support import ConsoleStub, Stack, build_stack, reset_database, small_world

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
        internal_base_url="http://testserver",
        demo_mode=True,
        environment="ci",
        commit="test",
    )


@pytest.fixture(scope="session")
def migrated(settings: Settings) -> Iterator[Engine]:
    """A real Postgres, emptied and migrated once for the whole run."""
    engine = make_engine(settings.database_url, pool_size=6, fast_commits=True)
    with engine.begin() as connection:
        connection.execute(text("DROP SCHEMA IF EXISTS app CASCADE"))
        connection.execute(text("DROP SCHEMA IF EXISTS upstream CASCADE"))
    upgrade(engine)
    init_schema(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock(START)


@pytest.fixture
def clean(migrated: Engine) -> Engine:
    """Both schemas, emptied. Every test that touches the database starts here."""
    reset_database(migrated)
    return migrated


@pytest.fixture
def ctx(settings: Settings, clock: FakeClock, clean: Engine) -> Iterator[Context]:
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


@pytest.fixture
def console_stub() -> ConsoleStub:
    return ConsoleStub()


@pytest.fixture
def sim(
    settings: Settings, clock: FakeClock, clean: Engine, console_stub: ConsoleStub
) -> Iterator[Simulator]:
    """The simulator alone, with three creators, three days of history and a stand in console."""
    console = httpx2.Client(
        transport=httpx2.MockTransport(console_stub.handler), base_url="http://console"
    )
    simulator = Simulator(
        settings=settings,
        clock=clock,
        engine=clean,
        console=console,
        creators=small_world(local_day(clock.now())),
        history_days=3,
    )
    Emitter(simulator).prepare()
    yield simulator
    console.close()


@pytest.fixture
def vendor(sim: Simulator) -> Iterator[TestClient]:
    with TestClient(create_upstream_app(sim, lambda _request: "test")) as test_client:
        yield test_client


HISTORY_DAYS = 3


@pytest.fixture
def stack(settings: Settings, clock: FakeClock, clean: Engine) -> Iterator[Stack]:
    """Three creators, three days of history, the first backfill requested but not yet run."""
    world = small_world(local_day(clock.now()))
    with build_stack(settings, clean, clock, world, HISTORY_DAYS) as linked:
        yield linked
