"""What runs before the service takes traffic: migrate, seed, prepare, record the release.

Every step is safe to run again. Two instances starting together take turns on the migration
lock, and the second finds nothing left to do.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable

from sqlalchemy import Engine, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import OperationalError

from callboard import __version__
from callboard.context import build_context
from callboard.db import models as m
from callboard.db.migrate import upgrade
from callboard.db.seed import reseal_vendor_credentials, seed, sync_catalog
from callboard.ingest.pulls import request_history
from callboard.log import configure_logging, event
from callboard.settings import load_settings
from callboard.upstream.emitter import Emitter
from callboard.upstream.simulator import build_simulator

logger = logging.getLogger("callboard.boot")


def wait_for_database(
    engine: Engine,
    *,
    attempts: int = 24,
    pause: float = 5.0,
    sleep: Callable[[float], None] = time.sleep,
) -> int:
    """Returns the attempt that got through. During a deploy the old container still holds
    its connections, so the pooler can be full for a short while. Two minutes covers that."""
    attempt = 1
    while True:
        try:
            with engine.connect() as connection:
                connection.execute(text("SELECT 1"))
            return attempt
        except OperationalError:
            if attempt >= attempts:
                raise
        event(logger, "boot.database_not_ready", logging.WARNING, attempt=attempt)
        sleep(pause)
        attempt += 1


def boot() -> None:
    settings = load_settings()
    ctx = build_context(settings, pool_size=1, max_overflow=1)
    try:
        wait_for_database(ctx.engine)
        upgrade(ctx.engine)
        simulator = build_simulator(settings, clock=ctx.clock, engine=ctx.engine)
        Emitter(simulator).prepare()
        now = ctx.clock.now()
        with ctx.sessions.begin() as db:
            # The console and the simulator are seeded from the same roster, so they agree
            # on every reference.
            seeded = seed(db, settings, now, simulator.creators)
            # A release may bring a schedule or an alert rule that this database has not seen.
            catalog_rows_added = 0 if seeded else sync_catalog(db, now)
            resealed = reseal_vendor_credentials(db, settings)
            requested = request_history(db, now)
            db.execute(
                insert(m.Release)
                .values(version=__version__, commit=settings.commit, first_seen_at=now)
                .on_conflict_do_nothing(index_elements=[m.Release.commit])
            )
        event(
            logger,
            "boot.done",
            seeded=seeded,
            catalog_rows_added=catalog_rows_added,
            credentials_resealed=resealed,
            history_requested=requested,
        )
    finally:
        ctx.upstream.close()
        ctx.engine.dispose()


# The supervisor runs this file with -m. Nothing else in the package imports it, so it is
# loaded once. (The worker is the cautionary tale: see callboard/queue/__main__.py.)
if __name__ == "__main__":
    configure_logging()
    boot()
