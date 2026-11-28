from __future__ import annotations

from dataclasses import dataclass

import httpx2
from sqlalchemy import Engine
from sqlalchemy.orm import Session, sessionmaker

from callboard.clock import Clock, SystemClock
from callboard.db.session import make_engine
from callboard.settings import Settings


@dataclass(frozen=True)
class Context:
    """What every part of the console needs: configuration, time, the database and the way out.

    `upstream` is the only road to the vendors. In production it is an HTTP client pointed at
    the public address. In tests it is a client bound to the simulator in the same process.
    """

    settings: Settings
    clock: Clock
    engine: Engine
    sessions: sessionmaker[Session]
    upstream: httpx2.Client


def build_context(
    settings: Settings,
    *,
    clock: Clock | None = None,
    upstream: httpx2.Client | None = None,
    pool_size: int = 5,
    max_overflow: int = 2,
    fast_commits: bool = False,
) -> Context:
    engine = make_engine(
        settings.database_url,
        pool_size=pool_size,
        max_overflow=max_overflow,
        fast_commits=fast_commits,
    )
    return Context(
        settings=settings,
        clock=clock or SystemClock(),
        engine=engine,
        sessions=sessionmaker(engine, expire_on_commit=False),
        upstream=upstream
        or httpx2.Client(
            base_url=settings.upstream_base_url,
            timeout=httpx2.Timeout(20.0, connect=5.0),
            headers={"User-Agent": "callboard-connector"},
        ),
    )
