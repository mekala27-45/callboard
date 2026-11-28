"""Posting cadence: what the plan asked for, what went out, and how sure we are."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from callboard.domain.cadence import CadenceState, cadence_state
from callboard.domain.days import day_close
from callboard.domain.terms import proper

# The plan in force on a day is the latest one that started on or before it.
_ROWS = """
SELECT
    a.id AS account_id, a.ref, a.handle, a.platform, a.creator_id, c.display_name AS creator,
    p.format, p.per_day AS planned,
    COALESCE(n.published, 0) AS published,
    a.posts_complete_through, a.posts_error,
    i.state AS integration_state, i.consecutive_failures,
    o.primary_id, o.backup_id
FROM app.accounts a
JOIN app.creators c ON c.id = a.creator_id
JOIN app.ownership o ON o.account_id = a.id
JOIN app.integrations i ON i.kind = a.platform
JOIN LATERAL (
    SELECT DISTINCT ON (pp.format) pp.format, pp.per_day
    FROM app.posting_plans pp
    WHERE pp.account_id = a.id AND pp.effective_from <= :day
    ORDER BY pp.format, pp.effective_from DESC
) p ON p.per_day > 0
LEFT JOIN (
    SELECT account_id, format, count(*) AS published
    FROM app.posts WHERE day = :day GROUP BY account_id, format
) n ON n.account_id = a.id AND n.format = p.format
WHERE a.opened_on <= :day
  AND (CAST(:creator_ids AS bigint[]) IS NULL OR a.creator_id = ANY(CAST(:creator_ids AS bigint[])))
  AND (CAST(:account_ids AS bigint[]) IS NULL OR a.id = ANY(CAST(:account_ids AS bigint[])))
ORDER BY c.display_name, a.platform, a.handle, p.format
"""


@dataclass(frozen=True)
class CadenceRow:
    account_id: int
    handle: str
    platform: str
    creator_id: int
    creator: str
    format: str
    day: date
    planned: int
    published: int
    state: CadenceState
    reason: str
    data_through: datetime | None
    primary_id: int
    backup_id: int | None


def _reason(state: CadenceState, row: Any, day: date) -> str:
    if state is CadenceState.DONE:
        return f"{row.published} of {row.planned} went out."
    if state is CadenceState.DUE:
        return f"{row.planned - row.published} still to go today."
    if state is CadenceState.MISSED:
        return f"{row.published} of {row.planned} went out on {day:%-d %B}."
    if row.integration_state != "ok":
        return f"{proper(row.platform)} is not answering, so we cannot tell."
    if row.posts_complete_through is None:
        return "Posts for this account have not been pulled yet."
    return "The posting data is too old to tell."


def cadence_for_day(
    db: Session,
    day: date,
    now: datetime,
    *,
    creator_ids: Sequence[int] | None = None,
    account_ids: Sequence[int] | None = None,
) -> list[CadenceRow]:
    rows = db.execute(
        text(_ROWS),
        {
            "day": day,
            "creator_ids": list(creator_ids) if creator_ids is not None else None,
            "account_ids": list(account_ids) if account_ids is not None else None,
        },
    ).all()
    closes = day_close(day)
    result = []
    for row in rows:
        state = cadence_state(
            planned=row.planned,
            published=row.published,
            day_close=closes,
            data_through=row.posts_complete_through,
            source_failing=row.integration_state != "ok" or row.consecutive_failures > 0,
            now=now,
        )
        result.append(
            CadenceRow(
                account_id=row.account_id,
                handle=row.handle,
                platform=row.platform,
                creator_id=row.creator_id,
                creator=row.creator,
                format=row.format,
                day=day,
                planned=row.planned,
                published=row.published,
                state=state,
                reason=_reason(state, row, day),
                data_through=row.posts_complete_through,
                primary_id=row.primary_id,
                backup_id=row.backup_id,
            )
        )
    return result
