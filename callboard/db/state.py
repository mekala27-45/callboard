"""Small facts the processes share, kept in app.system_state."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from callboard.db import models as m


class NotSeeded(RuntimeError):
    pass


def get_state(db: Session, key: str) -> dict[str, object] | None:
    row = db.get(m.SystemState, key)
    return dict(row.value) if row else None


def set_state(db: Session, key: str, value: dict[str, object], now: datetime) -> None:
    statement = insert(m.SystemState).values(key=key, value=value, updated_at=now)
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[m.SystemState.key], set_={"value": value, "updated_at": now}
        )
    )


def history_start(db: Session) -> date:
    """The first local day the system holds data for."""
    state = get_state(db, "history")
    if state is None:
        raise NotSeeded("The agency has not been seeded yet.")
    return date.fromisoformat(str(state["start"]))
