from __future__ import annotations

from typing import Any

from sqlalchemy import Engine, create_engine, event


def make_engine(
    url: str, *, pool_size: int = 5, max_overflow: int = 2, fast_commits: bool = False
) -> Engine:
    """One engine per process.

    Session settings are sent after connect, not as startup options, because the hosted
    connection pooler reads the options string for its own routing. Server side prepared
    statements stay off for the same reason: they do not survive a pooled connection.

    The hosted pooler allows fifteen sessions, and two containers run side by side for a
    moment during a deploy. So one container keeps six connections open when it is quiet
    (web 2, worker 3, emitter 1) and borrows a few more only while it is busy. Borrowed
    connections are closed as soon as they are handed back.
    """
    engine = create_engine(
        url,
        pool_size=pool_size,
        max_overflow=max_overflow,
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
            # A ninety day roll up sorts about fifty thousand cells. The default of a few
            # megabytes sends that sort to disk.
            cursor.execute("SET work_mem = '16MB'")
            if fast_commits:
                # Tests only. A crash may lose the last commits, which a test run can afford.
                cursor.execute("SET synchronous_commit = off")
        dbapi_connection.commit()

    return engine


def affected(result: Any) -> int:
    """How many rows a statement changed. Never negative, whatever the driver reports."""
    return max(int(getattr(result, "rowcount", 0) or 0), 0)
