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
from callboard.settings import SettingsError, load_settings
from callboard.upstream.emitter import Emitter
from callboard.upstream.simulator import build_simulator

logger = logging.getLogger("callboard.boot")


class DatabaseUnreachable(RuntimeError):
    """The database never answered. The message is ours, never the driver's."""


# What the driver says, and what the log says instead. A driver message quotes the host and
# the user of the address it was given, and a broken address puts other things in their
# place. So the text of the driver stays out of the log and only its meaning goes in.
REASONS: tuple[tuple[str, str], ...] = (
    ("failed to resolve host", "The host name in DATABASE_URL does not resolve."),
    ("could not translate host name", "The host name in DATABASE_URL does not resolve."),
    ("name or service not known", "The host name in DATABASE_URL does not resolve."),
    ("password authentication failed", "The database refused the user or the password."),
    ("tenant or user not found", "The database refused the user or the password."),
    ("no pg_hba.conf entry", "The database refused the user or the password."),
    ("max clients", "The database or its pooler has no free connection."),
    ("too many connections", "The database or its pooler has no free connection."),
    ("remaining connection slots", "The database or its pooler has no free connection."),
    ("connection refused", "Nothing listens at the host and port in DATABASE_URL."),
    ("timeout", "The database did not answer in time."),
    ("timed out", "The database did not answer in time."),
    ("ssl", "The secure connection to the database could not be set up."),
    ("does not exist", "The database or the user named in DATABASE_URL does not exist."),
)


def reason_for(error: BaseException) -> str:
    said = str(error).lower()
    for needle, reason in REASONS:
        if needle in said:
            return reason
    return "The connection to the database failed."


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
        except OperationalError as refused:
            if attempt >= attempts:
                # From None: the chained traceback would print the driver text after all.
                raise DatabaseUnreachable(reason_for(refused)) from None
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
    try:
        boot()
    except (SettingsError, DatabaseUnreachable) as refused:
        # One line that says what to fix, and no traceback. Nothing in it comes from the
        # address or from the driver.
        event(logger, "boot.refused", logging.ERROR, reason=str(refused))
        raise SystemExit(2) from None
