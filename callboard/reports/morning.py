"""The morning report after the cutover.

The legacy script printed the sales of yesterday and wrote morning_report.csv, and things
downstream read that file. The new pipeline owns the numbers now. For two weeks this job
keeps writing the file in the old shape, so nothing downstream breaks: the same columns and
the same meaning of total, which is sales with refunds not taken off.

What changed is under the shape. The day is the agency day, the money is integer cents, and
the file is written only for a day whose revenue is verified against the statement.
"""

from __future__ import annotations

import os
from datetime import date, timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.orm import Session

from callboard.db.state import set_state
from callboard.domain.days import local_day
from callboard.queue.worker import RetryLater, Run, handler
from callboard.settings import Settings

STATE_KEY = "morning_report"
# The cutover was on 28 November 2026. The old shape is written for two weeks from then.
OLD_SHAPE_UNTIL = date(2026, 12, 12)
SALES = ("new_subscription", "renewal", "tip", "paid_message", "paid_post")
HEADER = "creator,sales,total,net"

Row = tuple[str, int, int, int]  # creator, sales, gross cents, net cents


def dollars(cents: int) -> str:
    return f"{cents // 100}.{cents % 100:02d}"


def render(rows: list[Row]) -> str:
    """The file in the shape the legacy script wrote, from integer cents."""
    lines = [HEADER]
    lines += [
        f"{creator},{count},{dollars(gross)},{dollars(net)}" for creator, count, gross, net in rows
    ]
    total = sum(row[2] for row in rows)
    net = sum(row[3] for row in rows)
    lines.append(f"TOTAL,,{dollars(total)},{dollars(net)}")
    return "\n".join(lines) + "\n"


def verified(db: Session, day: date) -> bool:
    """True when the statement of the day is in and every revenue cell of the day agrees."""
    row = db.execute(
        text(
            """
            SELECT EXISTS (SELECT 1 FROM app.statements WHERE day = :day AND current),
                   (SELECT count(*) FROM app.figure_status
                    WHERE kind = 'revenue' AND day = :day AND status <> 'verified')
            """
        ),
        {"day": day},
    ).one()
    return bool(row[0]) and row[1] == 0


def sales_of(db: Session, day: date) -> list[Row]:
    rows = db.execute(
        text(
            """
            SELECT c.ref, count(*), sum(e.gross_cents), sum(e.net_cents)
            FROM app.revenue_events e JOIN app.creators c ON c.id = e.creator_id
            WHERE e.day = :day AND e.type = ANY(:sales)
            GROUP BY c.ref ORDER BY c.ref
            """
        ),
        {"day": day, "sales": list(SALES)},
    )
    return [(row[0], int(row[1]), int(row[2]), int(row[3])) for row in rows]


def report_path(settings: Settings) -> Path:
    return Path(settings.morning_report_file)


@handler("write_morning_report")
def write_morning_report(run: Run) -> None:
    now = run.now()
    today = local_day(now)
    if today > OLD_SHAPE_UNTIL:
        return  # the two weeks are over. docs/migration.md says what replaced the file.
    day = today - timedelta(days=1)
    if not verified(run.db, day):
        # Never a file with numbers nobody checked. The job comes back until the day is whole.
        raise RetryLater(
            timedelta(minutes=15),
            f"The revenue of {day} is not verified yet, so the morning report is not written.",
        )
    rows = sales_of(run.db, day)
    path = report_path(run.ctx.settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    partial = path.with_suffix(".part")
    partial.write_text(render(rows), encoding="utf-8")
    os.replace(partial, path)  # the reader sees the old file or the new one, never half of one
    set_state(
        run.db,
        STATE_KEY,
        {
            "day": day.isoformat(),
            "written_at": now.isoformat(),
            "creators": len(rows),
            "total_cents": sum(row[2] for row in rows),
            "old_shape_until": OLD_SHAPE_UNTIL.isoformat(),
        },
        now,
    )
    run.rows_written += len(rows)
    run.db.commit()
