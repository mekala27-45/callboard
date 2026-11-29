"""Move the history of the legacy morning report from its SQLite file into Postgres.

The rows are moved as they were: the same events, the same kinds, and the day the old script
filed each one under. Dollars kept as floating point become integer cents. The move counts as
done only when the row count and a checksum over every row are the same on both sides, and
when turning the cents back into dollars gives the number the SQLite file holds.

Usage: uv run python scripts/legacy_backfill.py path/to/agency.db
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import sys
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from callboard.context import build_context
from callboard.db import models as m
from callboard.settings import load_settings


class BackfillMismatch(Exception):
    """The two sides do not hold the same rows. Nothing is kept."""


@dataclass(frozen=True)
class LegacyRow:
    rowid: int
    event_id: str
    creator: str
    kind: str
    gross_cents: int
    fee_cents: int
    net_cents: int
    day: str
    loaded: str

    def line(self) -> str:
        return (
            f"{self.rowid}|{self.event_id}|{self.creator}|{self.kind}|{self.gross_cents}|"
            f"{self.fee_cents}|{self.net_cents}|{self.day}"
        )


def cents(dollars: float) -> int:
    """The old script stored cents divided by one hundred. Rounding gives the cents back."""
    value = round(dollars * 100)
    if value / 100.0 != dollars:
        raise BackfillMismatch("A stored amount does not turn back into whole cents.")
    return value


def read_legacy(path: Path) -> list[LegacyRow]:
    source = sqlite3.connect(path)
    try:
        rows = source.execute(
            "select rowid, event_id, creator, kind, gross, fee, net, day, loaded "
            "from sales order by rowid"
        ).fetchall()
    finally:
        source.close()
    return [
        LegacyRow(row[0], row[1], row[2], row[3], cents(row[4]), cents(row[5]), cents(row[6]),
                  row[7], row[8])
        for row in rows
    ]  # fmt: skip


def checksum(lines: list[str]) -> str:
    return hashlib.sha256("\n".join(lines).encode()).hexdigest()


def backfill(path: Path, db: Session) -> dict[str, object]:
    """Copy every row and compare both sides. Raises, with nothing kept, when they differ."""
    rows = read_legacy(path)
    for start in range(0, len(rows), 1000):
        db.execute(
            insert(m.LegacySale)
            .values(
                [
                    {
                        "legacy_rowid": row.rowid,
                        "event_id": row.event_id,
                        "creator_ref": row.creator,
                        "kind": row.kind,
                        "gross_cents": row.gross_cents,
                        "fee_cents": row.fee_cents,
                        "net_cents": row.net_cents,
                        "legacy_day": date.fromisoformat(row.day),
                        "loaded_at": row.loaded,
                    }
                    for row in rows[start : start + 1000]
                ]
            )
            .on_conflict_do_nothing(index_elements=[m.LegacySale.legacy_rowid])
        )
    stored = [
        LegacyRow(
            s.legacy_rowid, s.event_id, s.creator_ref, s.kind, s.gross_cents, s.fee_cents,
            s.net_cents, s.legacy_day.isoformat(), s.loaded_at,
        ).line()
        for s in db.scalars(select(m.LegacySale).order_by(m.LegacySale.legacy_rowid))
    ]  # fmt: skip
    source = [row.line() for row in rows]
    if len(stored) != len(source) or checksum(stored) != checksum(source):
        raise BackfillMismatch(
            f"The SQLite file holds {len(source)} rows and Postgres holds {len(stored)}, "
            "or their checksums differ."
        )
    twice = db.scalar(
        select(func.count()).select_from(
            select(m.LegacySale.event_id)
            .group_by(m.LegacySale.event_id)
            .having(func.count() > 1)
            .subquery()
        )
    )
    return {
        "rows": len(source),
        "checksum": checksum(source),
        "gross_cents": sum(row.gross_cents for row in rows),
        "first_day": min(row.day for row in rows) if rows else None,
        "last_day": max(row.day for row in rows) if rows else None,
        "events_stored_more_than_once": int(twice or 0),
    }


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    ctx = build_context(load_settings(), pool_size=1, max_overflow=1)
    try:
        with ctx.sessions.begin() as db:
            result = backfill(Path(sys.argv[1]), db)
    finally:
        ctx.upstream.close()
        ctx.engine.dispose()
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
