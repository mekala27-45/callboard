"""The audit log: who, what, before, after, when. Append only, enforced by the database."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.log import correlation_id


def record(
    db: Session,
    *,
    now: datetime,
    actor_id: int | None,
    action: str,
    entity: str,
    entity_id: str | int,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    actor_kind: str | None = None,
) -> None:
    db.add(
        m.AuditEntry(
            at=now,
            actor_id=actor_id,
            actor_kind=actor_kind or ("person" if actor_id is not None else "system"),
            action=action,
            entity=entity,
            entity_id=str(entity_id),
            before=before,
            after=after,
            correlation_id=correlation_id.get(),
        )
    )
