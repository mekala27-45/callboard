"""Dead letters: things set aside whole because part of them could not be trusted."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.log import correlation_id


def set_aside(
    db: Session,
    *,
    kind: str,
    source: str,
    reference: str,
    payload: Any,
    reason: str,
    now: datetime,
) -> m.DeadLetter:
    """One open dead letter per source and reference. The same broken page pulled again
    every ten minutes should not bury the first report under copies of itself."""
    existing = db.scalars(
        select(m.DeadLetter).where(
            m.DeadLetter.source == source,
            m.DeadLetter.reference == reference,
            m.DeadLetter.resolved_at.is_(None),
        )
    ).first()
    if existing is not None:
        return existing
    letter = m.DeadLetter(
        kind=kind,
        source=source,
        reference=reference,
        payload=payload if isinstance(payload, dict) else {"body": payload},
        reason=reason[:500],
        created_at=now,
        correlation_id=correlation_id.get(),
    )
    db.add(letter)
    db.flush()
    return letter


def resolve_pull_letters(db: Session, source: str, reference: str, now: datetime) -> None:
    """A later pull of the same thing went through, so the page that was set aside is moot."""
    db.execute(
        text(
            """
            UPDATE app.dead_letters SET resolved_at = :now
            WHERE source = :source AND reference = :reference AND resolved_at IS NULL
            """
        ),
        {"source": source, "reference": reference, "now": now},
    )
