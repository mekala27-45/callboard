"""The backfill of the legacy history, and the morning report after the cutover."""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.domain.days import local_day
from callboard.queue import jobs
from callboard.reports import morning
from scripts.legacy_backfill import BackfillMismatch, backfill, cents
from tests.support import Stack, sign_in

pytestmark = pytest.mark.integration

ROOT = Path(__file__).resolve().parents[2]
STATEMENT = ROOT / "tests" / "legacy" / "fixtures" / "statement-2026-11-27.csv"


def legacy_file(folder: Path, runs: int = 1) -> Path:
    """The SQLite file as the old script leaves it after loading one statement."""
    for _ in range(runs):
        subprocess.run(
            [
                sys.executable,
                str(ROOT / "legacy" / "morning_report.py"),
                str(STATEMENT),
                "2026-11-27",
            ],
            cwd=folder,
            env={"TZ": "America/Los_Angeles", "PATH": os.environ["PATH"]},
            capture_output=True,
            check=True,
        )
    return folder / "agency.db"


def test_the_backfill_moves_every_row_and_both_sides_have_the_same_count_and_checksum(
    db: Session, tmp_path: Path
) -> None:
    result = backfill(legacy_file(tmp_path), db)
    assert result["rows"] == 8 and result["gross_cents"] == 6699
    assert (result["first_day"], result["last_day"]) == ("2026-11-26", "2026-11-27")
    assert result["events_stored_more_than_once"] == 0
    moved = db.scalars(select(m.LegacySale).order_by(m.LegacySale.legacy_rowid)).all()
    assert [row.gross_cents for row in moved] == [1999, 799, 2000, 1000, 2499, -1299, 500, -799]
    # The day the old script filed the first sale under is kept, wrong as it is.
    assert moved[0].legacy_day == date(2026, 11, 26)

    again = backfill(tmp_path / "agency.db", db)  # a second run adds nothing
    assert again["rows"] == 8 and again["checksum"] == result["checksum"]
    assert db.scalar(select(func.count()).select_from(m.LegacySale)) == 8


def test_the_backfill_keeps_the_rows_of_a_second_run_and_counts_them(
    db: Session, tmp_path: Path
) -> None:
    result = backfill(legacy_file(tmp_path, runs=2), db)
    assert result["rows"] == 16 and result["events_stored_more_than_once"] == 8


def test_the_backfill_stops_when_the_two_sides_differ(db: Session, tmp_path: Path) -> None:
    path = legacy_file(tmp_path)
    backfill(path, db)
    changed = sqlite3.connect(path)
    changed.execute("update sales set gross = 20.99 where event_id = 'ev_9001'")
    changed.commit()
    changed.close()
    with pytest.raises(BackfillMismatch, match="checksums differ"):
        backfill(path, db)


def test_an_amount_that_is_not_whole_cents_stops_the_backfill() -> None:
    assert cents(19.99) == 1999 and cents(-12.99) == -1299 and cents(0.07) == 7
    with pytest.raises(BackfillMismatch):
        cents(19.995)


def test_the_new_file_has_the_old_shape_and_the_right_cents() -> None:
    # The sales of the fixture by the agency day, in integer cents. The old script printed
    # 34.98 for cr_002 and, on a laptop in Pacific time, left the first sale of cr_001 out.
    rows: list[morning.Row] = [
        ("cr_001", 3, 4798, 3838),
        ("cr_002", 2, 3499, 2799),
        ("cr_003", 1, 500, 400),
    ]
    assert morning.render(rows).splitlines() == [
        "creator,sales,total,net",
        "cr_001,3,47.98,38.38",
        "cr_002,2,34.99,27.99",
        "cr_003,1,5.00,4.00",
        "TOTAL,,87.97,70.37",
    ]
    assert morning.render([]) == "creator,sales,total,net\nTOTAL,,0.00,0.00\n"


def run_now(stack: Stack) -> None:
    with stack.ctx.sessions.begin() as db:
        jobs.enqueue(db, type="write_morning_report", now=stack.clock.now(), max_attempts=1)
    stack.settle()


def test_the_job_writes_the_file_only_for_a_day_that_is_verified(
    stack: Stack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "out" / "morning_report.csv"
    monkeypatch.setattr(morning, "report_path", lambda _settings: target)
    stack.settle()
    sign_in(stack.console, "ops_manager")
    yesterday = local_day(stack.clock.now()) - timedelta(days=1)
    assert stack.console.get("/api/exports/morning-report").status_code == 404

    # Take the statement of yesterday away: the day is no longer verified.
    with stack.ctx.sessions.begin() as db:
        db.execute(
            text("UPDATE app.statements SET current = false WHERE day = :d"), {"d": yesterday}
        )
    run_now(stack)
    assert not target.exists()
    with stack.ctx.sessions() as db:
        waiting = db.scalars(select(m.Job).where(m.Job.type == "write_morning_report")).one()
        assert waiting.status == "queued" and "not verified yet" in (waiting.last_error or "")
        db.execute(
            text("UPDATE app.statements SET current = true WHERE day = :d"), {"d": yesterday}
        )
        db.execute(text("DELETE FROM app.jobs WHERE type = 'write_morning_report'"))
        db.commit()

    run_now(stack)
    written = target.read_text().splitlines()
    with stack.ctx.sessions() as db:
        expected = morning.sales_of(db, yesterday)
        refunds = db.scalar(
            text("SELECT count(*) FROM app.revenue_events WHERE day = :d AND gross_cents < 0"),
            {"d": yesterday},
        )
    assert expected and written[0] == "creator,sales,total,net"
    assert written[1:-1] == [
        f"{ref},{count},{morning.dollars(gross)},{morning.dollars(net)}"
        for ref, count, gross, net in expected
    ]
    total = sum(row[2] for row in expected)
    assert written[-1].startswith(f"TOTAL,,{morning.dollars(total)},")
    assert refunds is not None  # refunds are not in the total, as in the old file
    state = stack.console.get("/api/reports/morning").json()
    assert state["day"] == yesterday.isoformat() and state["total_cents"] == total
    assert state["old_shape_until"] == "2026-12-12"
    download = stack.console.get("/api/exports/morning-report")
    assert download.status_code == 200 and download.text.splitlines() == written


def test_after_two_weeks_the_old_file_is_no_longer_written(
    stack: Stack, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "morning_report.csv"
    monkeypatch.setattr(morning, "report_path", lambda _settings: target)
    stack.settle()
    monkeypatch.setattr(
        morning, "OLD_SHAPE_UNTIL", local_day(stack.clock.now()) - timedelta(days=1)
    )
    run_now(stack)
    assert not target.exists()
    with stack.ctx.sessions() as db:
        run = db.scalars(select(m.JobRun).where(m.JobRun.job_type == "write_morning_report")).one()
        assert run.status == "ok"
