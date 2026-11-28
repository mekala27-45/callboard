"""Helpers shared by the test suites."""

from __future__ import annotations

from datetime import date

from sqlalchemy import Engine, text

from callboard.db.models import Base
from callboard.world import WorldCreator, build_world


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
