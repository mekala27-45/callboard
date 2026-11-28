"""Who is out on a day, and which accounts that leaves with nobody to post for them."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.domain.coverage import Cover, cover


def out_on(db: Session, day: date) -> frozenset[int]:
    """The people who are out on that day."""
    rows = db.scalars(
        select(m.Absence.person_id).where(m.Absence.first_day <= day, m.Absence.last_day >= day)
    )
    return frozenset(rows)


@dataclass(frozen=True)
class Owned:
    account_id: int
    primary_id: int
    backup_id: int | None


def owned_accounts(db: Session, account_ids: Sequence[int] | None = None) -> list[Owned]:
    query = select(m.Ownership.account_id, m.Ownership.primary_id, m.Ownership.backup_id)
    if account_ids is not None:
        query = query.where(m.Ownership.account_id.in_(account_ids))
    return [Owned(row.account_id, row.primary_id, row.backup_id) for row in db.execute(query)]


def cover_of(owned: Owned, out: frozenset[int]) -> Cover:
    return cover(
        primary_id=owned.primary_id,
        primary_out=owned.primary_id in out,
        backup_id=owned.backup_id,
        backup_out=owned.backup_id in out if owned.backup_id is not None else False,
    )


def days_between(first: date, last: date) -> Iterable[date]:
    day = first
    while day <= last:
        yield day
        day += timedelta(days=1)


def uncovered_during(
    db: Session, first: date, last: date, accounts: Sequence[Owned] | None = None
) -> set[int]:
    """Accounts with no cover on at least one day of the span."""
    accounts = owned_accounts(db) if accounts is None else accounts
    absences = db.execute(
        select(m.Absence.person_id, m.Absence.first_day, m.Absence.last_day).where(
            m.Absence.first_day <= last, m.Absence.last_day >= first
        )
    ).all()
    found: set[int] = set()
    for day in days_between(first, last):
        out = frozenset(a.person_id for a in absences if a.first_day <= day <= a.last_day)
        if not out:
            continue
        found |= {owned.account_id for owned in accounts if not cover_of(owned, out).covered}
    return found
