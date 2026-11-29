"""Write the agency sheet, then read it back and compare.

The top row of every tab states the source, the period, the time zone, when it was generated
and how many of its cells are verified. The second job reads the sheet as it is and compares
it with what was written, cell by cell, so a hand edit or a half written tab is caught and
named. What was written is kept, so the comparison does not depend on the data standing still.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.db.state import get_state, history_start, set_state
from callboard.domain.days import local_day
from callboard.domain.terms import proper
from callboard.queue.worker import GiveUp, RetryLater, Run, handler
from callboard.reports.tables import Cell, Line, Report, rollup_table, status_text
from callboard.settings import AGENCY_TZ, Settings
from callboard.sheets.backend import FileBackend, SheetBackend, SheetUnavailable, Tabs, same
from callboard.trust import rollups

STATE_KEY = "sheet"
DAYS = 7  # the sheet shows the last seven closed days
ROLLUP_TAB = "Roll up"
MAX_DIFFERENCES = 25  # how many are named. The count is always the full count.

_ACCOUNTS = """
SELECT a.id, a.handle, cr.display_name AS creator, c.sub_key,
       COALESCE(sum(c.value) FILTER (WHERE c.status = 'verified'), 0) AS value,
       count(*) AS cells,
       count(*) FILTER (WHERE c.status = 'verified') AS verified
FROM app.figure_cells(:first, :last) c
JOIN app.accounts a ON a.id = c.account_id
JOIN app.creators cr ON cr.id = c.creator_id
WHERE c.kind = 'social' AND c.sub_key IN ('followers', 'views') AND a.platform = :platform
  AND NOT (c.sub_key = 'followers' AND c.day <> :last)
GROUP BY a.id, a.handle, cr.display_name, c.sub_key
ORDER BY cr.display_name, a.handle, a.id
"""


def sheet_path(settings: Settings) -> Path:
    """Where the file backend keeps the sheet."""
    return Path(settings.sheet_file)


def backend_for(run: Run) -> SheetBackend:
    return FileBackend(sheet_path(run.ctx.settings))


def period(db: Session, now: datetime) -> tuple[date, date]:
    last = local_day(now) - timedelta(days=1)
    return max(last - timedelta(days=DAYS - 1), history_start(db)), last


def _top_row(source: str, first: date, last: date, now: datetime, verified: int, cells: int) -> str:
    return (
        f"Source: {source}. Period: {first.isoformat()} to {last.isoformat()}. "
        f"Time zone: {AGENCY_TZ}. Generated: {now:%Y-%m-%d %H:%M} UTC. "
        f"Cells: {verified:,} verified, {cells - verified:,} not verified."
    )


def _platform_tab(
    db: Session, platform: str, first: date, last: date, now: datetime
) -> list[list[Cell]]:
    found = db.execute(text(_ACCOUNTS), {"first": first, "last": last, "platform": platform}).all()
    by_account: dict[int, dict[str, Any]] = {}
    for row in found:
        entry = by_account.setdefault(row.id, {"handle": row.handle, "creator": row.creator})
        entry[row.sub_key] = row
    rows: list[list[Cell]] = []
    verified = cells = 0
    for entry in by_account.values():
        line: list[Cell] = [entry["handle"], entry["creator"]]
        for metric in ("followers", "views"):
            cell = entry.get(metric)
            if cell is None:
                line += [None, "unverified: nothing is expected for this period"]
                continue
            verified += cell.verified
            cells += cell.cells
            left_out = cell.cells - cell.verified
            line.append(int(cell.value) if cell.verified else None)
            line.append(
                "verified"
                if left_out == 0
                else f"unverified: leaves out {left_out:,} of {cell.cells:,} cells"
            )
        rows.append(line)
    header: list[Cell] = [
        "Account", "Creator", "Followers", "Followers status", "Views", "Views status",
    ]  # fmt: skip
    top = _top_row(f"{proper(platform)}, the platform itself", first, last, now, verified, cells)
    return [[top], header, *rows]


def build_tabs(db: Session, now: datetime) -> tuple[Tabs, date, date]:
    """Everything the sheet holds: one tab per platform and the roll up."""
    first, last = period(db, now)
    tabs: Tabs = {}
    creators = db.scalars(
        select(m.Creator).order_by(m.Creator.is_sandbox, m.Creator.display_name)
    ).all()
    managers = {p.id: p.name for p in db.scalars(select(m.Person))}
    rolled = rollups.rollup(db, first=first, last=last, creator_ids=[c.id for c in creators])
    report = Report(
        first=first,
        last=last,
        timezone=AGENCY_TZ,
        lines=[
            Line(c.display_name, c.niche, managers[c.manager_id], rolled.by_creator[c.id])
            for c in creators
            if c.id in rolled.by_creator
        ],
        totals=rolled.totals,
        generated_at=now,
        generated_by="the sheet sync",
    )
    table = rollup_table(report)
    cells = sum(figure.cells for figure in rolled.totals.values())
    verified = cells - sum(figure.excluded for figure in rolled.totals.values())
    worst = [status_text(figure) for figure in rolled.totals.values() if figure.excluded]
    source = "the platforms, the subscription statement and the link service"
    top = _top_row(source, first, last, now, verified, cells)
    if worst:
        top += f" Totals that leave cells out: {len(worst)}."
    tabs[ROLLUP_TAB] = [[top], list(table.header), *table.rows]
    for platform in sorted(set(db.scalars(select(m.Account.platform)))):
        tabs[proper(platform)] = _platform_tab(db, platform, first, last, now)
    return tabs, first, last


def _stored(tabs: Tabs) -> dict[str, list[list[str | int | None]]]:
    """Tabs in a form that fits JSON. A decimal is kept as its text."""
    return {
        name: [
            [cell if isinstance(cell, str | int) or cell is None else str(cell) for cell in row]
            for row in rows
        ]
        for name, rows in tabs.items()
    }


def _cell_name(row: int, column: int) -> str:
    letters = ""
    column += 1
    while column:
        column, rest = divmod(column - 1, 26)
        letters = chr(65 + rest) + letters
    return f"{letters}{row + 1}"


def differences(written: dict[str, list[list[Any]]], found: Tabs) -> list[dict[str, str]]:
    """Every place where the sheet no longer holds what was written."""
    out: list[dict[str, str]] = []
    for name, rows in written.items():
        there = found.get(name)
        if there is None:
            out.append({"tab": name, "cell": "", "problem": "The tab is missing."})
            continue
        if len(there) < len(rows):
            out.append(
                {
                    "tab": name,
                    "cell": "",
                    "problem": f"The tab has {len(there)} rows. {len(rows)} were written.",
                }
            )
        for r, row in enumerate(rows):
            if r >= len(there):
                break
            for c, cell in enumerate(row):
                seen = there[r][c] if c < len(there[r]) else None
                if not same(cell, seen):
                    out.append(
                        {
                            "tab": name,
                            "cell": _cell_name(r, c),
                            "problem": f"Written: {cell if cell is not None else 'empty'}. "
                            f"Found: {seen if seen is not None else 'empty'}.",
                        }
                    )
    for name in found:
        if name not in written:
            out.append({"tab": name, "cell": "", "problem": "A tab that the sync did not write."})
    return out


def one_at_a_time(db: Session) -> None:
    """The sync and the read back share one sheet and one row of state. Whichever starts
    second waits here until the first has finished. Without it a read back could compare a
    sheet that is half written, or put back a state that the sync has just replaced."""
    db.execute(text("SELECT pg_advisory_xact_lock(hashtext('callboard:sheet'))"))


@handler("sync_sheet")
def sync_sheet(run: Run) -> None:
    one_at_a_time(run.db)
    now = run.now()
    tabs, first, last = build_tabs(run.db, now)
    backend = backend_for(run)
    try:
        backend.write(tabs)
    except SheetUnavailable as unavailable:
        raise RetryLater(timedelta(minutes=5), str(unavailable)) from unavailable
    earlier = get_state(run.db, STATE_KEY) or {}
    set_state(
        run.db,
        STATE_KEY,
        {
            **earlier,
            "backend": backend.name,
            "written_at": now.isoformat(),
            "first": first.isoformat(),
            "last": last.isoformat(),
            "tabs": {name: len(rows) for name, rows in tabs.items()},
            "written": _stored(tabs),
            # A fresh write is what the sheet holds, until the next read back says otherwise.
            "checked_at": None,
            "differences": [],
            "difference_count": 0,
        },
        now,
    )
    run.rows_written = sum(len(rows) for rows in tabs.values())


@handler("check_sheet")
def check_sheet(run: Run) -> None:
    one_at_a_time(run.db)
    now = run.now()
    # A person can press Write and then Read back within a second, and a worker may take
    # the read back first. What they asked for is a read back of the sheet as the write
    # leaves it, so this waits for a write that is queued or running.
    writing = run.db.scalar(
        select(func.min(m.Job.run_after)).where(
            m.Job.type == "sync_sheet", m.Job.status.in_(("queued", "running"))
        )
    )
    if writing is not None:
        wait = max(timedelta(seconds=10), writing - now + timedelta(seconds=5))
        raise RetryLater(wait, "The sheet is being written. The read back runs after it.")
    state = get_state(run.db, STATE_KEY) or {}
    written = state.get("written")
    if not isinstance(written, dict) or not written:
        raise GiveUp("The sheet has not been written yet. The sync runs first.")
    try:
        found = backend_for(run).read()
    except SheetUnavailable as unavailable:
        raise RetryLater(timedelta(minutes=5), str(unavailable)) from unavailable
    differ = differences(written, found)
    set_state(
        run.db,
        STATE_KEY,
        {
            **state,
            "checked_at": now.isoformat(),
            "differences": differ[:MAX_DIFFERENCES],
            "difference_count": len(differ),
        },
        now,
    )
    run.rows_read = sum(len(rows) for rows in found.values())
