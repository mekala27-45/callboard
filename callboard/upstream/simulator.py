from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

import httpx2
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

from callboard.clock import Clock, SystemClock
from callboard.db.session import make_engine
from callboard.domain.days import local_day
from callboard.settings import Settings
from callboard.upstream.models import SCHEMA, SimBase, SimState
from callboard.world import HISTORY_DAYS, WorldAccount, WorldCreator, build_world, history_start

DEFAULT_SEED = 2026


class Simulator:
    """Everything the simulated vendors share: time, storage, the roster and the way to the
    console's webhook intake."""

    def __init__(
        self,
        settings: Settings,
        clock: Clock,
        engine: Engine,
        console: httpx2.Client,
        creators: Sequence[WorldCreator],
        seed: int = DEFAULT_SEED,
        history_days: int = HISTORY_DAYS,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self.engine = engine
        self.sessions: sessionmaker[Session] = sessionmaker(engine, expire_on_commit=False)
        self.console = console
        self.creators = tuple(creators)
        self.seed = seed
        self.history_days = history_days
        self.creator_by_ref = {creator.ref: creator for creator in self.creators}
        self.account_by_ref: dict[str, WorldAccount] = {}
        self.creator_of_account: dict[str, WorldCreator] = {}
        for creator in self.creators:
            for account in creator.accounts:
                self.account_by_ref[account.ref] = account
                self.creator_of_account[account.ref] = creator


def init_schema(engine: Engine) -> None:
    """The simulator creates its own tables. They are not part of the console's migrations."""
    with engine.begin() as connection:
        connection.execute(text(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}"))
        SimBase.metadata.create_all(connection)


def read_state(db: Session, key: str) -> dict[str, object] | None:
    row = db.get(SimState, key)
    return dict(row.value) if row else None


def write_state(db: Session, key: str, value: dict[str, object]) -> None:
    row = db.get(SimState, key)
    if row is None:
        db.add(SimState(key=key, value=value))
    else:
        row.value = value


def stored_anchor(engine: Engine) -> date | None:
    """The local day the simulator first started, if it ever did."""
    with engine.connect() as connection:
        exists = connection.execute(
            text("SELECT to_regclass(:name)"), {"name": f"{SCHEMA}.sim_state"}
        )
        if exists.scalar() is None:
            return None
        value = connection.execute(
            text(f"SELECT value ->> 'anchor' FROM {SCHEMA}.sim_state WHERE key = 'world'")
        ).scalar()
    return date.fromisoformat(value) if value else None


def go_live(db: Session, sim: Simulator, now: datetime) -> date:
    """Record the first start. Events before this moment are history and are never pushed."""
    world = read_state(db, "world")
    if world is None:
        anchor = local_day(now)
        write_state(
            db,
            "world",
            {
                "anchor": anchor.isoformat(),
                "history_start": history_start(anchor, sim.history_days).isoformat(),
                "go_live": now.isoformat(),
                "seed": sim.seed,
            },
        )
        for source in ("subscriptions", "links"):
            write_state(db, f"emitted_through:{source}", {"at": now.isoformat()})
        db.flush()
        return anchor
    return date.fromisoformat(str(world["anchor"]))


def build_simulator(
    settings: Settings,
    *,
    clock: Clock | None = None,
    engine: Engine | None = None,
    console: httpx2.Client | None = None,
    creators: Sequence[WorldCreator] | None = None,
    anchor: date | None = None,
    history_days: int = HISTORY_DAYS,
) -> Simulator:
    clock = clock or SystemClock()
    engine = engine or make_engine(settings.database_url, pool_size=1, max_overflow=1)
    if creators is None:
        creators = build_world(anchor or stored_anchor(engine) or local_day(clock.now()))
    target = settings.webhook_target or settings.internal_base_url
    return Simulator(
        settings=settings,
        clock=clock,
        engine=engine,
        console=console
        or httpx2.Client(
            base_url=target,
            timeout=httpx2.Timeout(10.0, connect=5.0),
            headers={"User-Agent": "upstream-simulator"},
        ),
        creators=creators,
        history_days=history_days,
    )
