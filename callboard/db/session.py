from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, create_engine, event


def make_engine(url: str, *, pool_size: int = 5, fast_commits: bool = False) -> Engine:
    """One engine per process.

    Session settings are sent after connect, not as startup options, because the hosted
    connection pooler reads the options string for its own routing. Server side prepared
    statements stay off for the same reason: they do not survive a pooled connection.
    """
    engine = create_engine(
        url,
        pool_size=pool_size,
        max_overflow=2,
        pool_pre_ping=True,
        pool_recycle=300,
        connect_args={"prepare_threshold": None, "application_name": "callboard"},
    )

    @event.listens_for(engine, "connect")
    def _session_settings(dbapi_connection: Any, _record: Any) -> None:
        with dbapi_connection.cursor() as cursor:
            cursor.execute("SET TIME ZONE 'UTC'")
            cursor.execute("SET statement_timeout = '60s'")
            # The planner overestimates the grid functions and then spends half a second
            # compiling a query that runs in ten milliseconds. Short queries only, so no JIT.
            cursor.execute("SET jit = off")
            if fast_commits:
                # Tests only. A crash may lose the last commits, which a test run can afford.
                cursor.execute("SET synchronous_commit = off")
        dbapi_connection.commit()

    return engine


def affected(result: Any) -> int:
    """How many rows a statement changed. Never negative, whatever the driver reports."""
    return max(int(getattr(result, "rowcount", 0) or 0), 0)
