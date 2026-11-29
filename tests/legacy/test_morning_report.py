"""What the legacy morning report really does on a fixed input, right and wrong.

These tests were written before anything was changed. They do not say what the script should
do. They pin what it does, so the migration can say exactly what it leaves behind. The first
group is behavior the new report keeps or changes on purpose. The second group is defects:
each test reproduces one and names the business number it moves.

The script files a sale under the local day of the machine it runs on. The laptop in this
story is set to Pacific time, so the tests run it that way unless they say otherwise.
"""

from __future__ import annotations

import os
import sqlite3
import subprocess
import sys
from datetime import date
from pathlib import Path

import pytest

from callboard.ingest.payloads import UnknownShape
from callboard.ingest.statement import StatementCorrupt, parse_statement

LEGACY = Path(__file__).resolve().parents[2] / "legacy"
FIXTURES = Path(__file__).resolve().parent / "fixtures"
WHOLE = "statement-2026-11-27.csv"
BAD_ROW = "statement-with-a-bad-row.csv"
CUT_OFF = "statement-cut-off.csv"
DAY = "2026-11-27"


def run(folder: Path, statement: str, *, tz: str = "America/Los_Angeles") -> tuple[str, str]:
    """Run the script the way its README says, in a folder of its own."""
    done = subprocess.run(
        [sys.executable, str(LEGACY / "morning_report.py"), str(FIXTURES / statement), DAY],
        cwd=folder,
        env={"TZ": tz, "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stderr == ""
    return done.stdout, (folder / "morning_report.csv").read_text()


# What it does.


def test_it_prints_the_sales_of_the_day_per_creator_and_writes_the_same_table(
    tmp_path: Path,
) -> None:
    printed, written = run(tmp_path, WHOLE)
    assert printed.splitlines() == [
        "loaded 8 rows from statement-2026-11-27.csv",
        "Morning report for 2026-11-27",
        "cr_001        2  $27.99",
        "cr_002        2  $34.98",
        "cr_003        1  $5.00",
        "TOTAL            $67.97",
    ]
    assert written.splitlines() == [
        "creator,sales,total,net",
        "cr_001,2,27.99,22.39",
        "cr_002,2,34.98,27.99",
        "cr_003,1,5.00,4.00",
        "TOTAL,,67.97,54.38",
    ]


def test_its_total_is_sales_and_refunds_are_not_taken_off(tmp_path: Path) -> None:
    # A definition, not a defect. The file holds a refund of 12.99 and a chargeback of 7.99.
    # Both are loaded and neither moves a total. The new report takes them off gross revenue.
    run(tmp_path, WHOLE)
    kept = sqlite3.connect(tmp_path / "agency.db")
    kinds = dict(kept.execute("select kind, count(*) from sales group by kind").fetchall())
    kept.close()
    assert kinds["refund"] == 1 and kinds["chargeback"] == 1 and sum(kinds.values()) == 8


def test_it_keeps_every_row_in_a_sqlite_file_with_dollars_as_floating_point(
    tmp_path: Path,
) -> None:
    run(tmp_path, WHOLE)
    kept = sqlite3.connect(tmp_path / "agency.db")
    (kind,) = kept.execute("select typeof(gross) from sales limit 1").fetchone()
    rows = kept.execute("select event_id, gross, day from sales order by event_id").fetchall()
    kept.close()
    assert kind == "real"
    assert rows[0] == ("ev_9001", 19.99, "2026-11-26") and len(rows) == 8


# Defects. Each one moves a number that somebody reads.


def test_defect_a_sale_just_after_midnight_in_new_york_is_filed_under_the_day_before(
    tmp_path: Path,
) -> None:
    # The statement is cut by the New York day. The script files a sale under the local day
    # of the machine. A sale at ten past midnight in New York is still the evening before in
    # Los Angeles, so it lands on a day whose report was printed yesterday. Nobody sees it.
    # Effect here: 19.99 of 87.97 in sales is missing from the report of the day.
    pacific, _ = run(tmp_path, WHOLE)
    eastern_folder = tmp_path / "eastern"
    eastern_folder.mkdir()
    eastern, _ = run(eastern_folder, WHOLE, tz="America/New_York")
    assert "cr_001        2  $27.99" in pacific and "TOTAL            $67.97" in pacific
    assert "cr_001        3  $47.98" in eastern and "TOTAL            $87.97" in eastern


def test_defect_a_cent_is_lost_when_dollars_are_cut_back_to_cents(tmp_path: Path) -> None:
    # 10.00 and 24.99 are 34.99. The script adds them as floating point dollars, multiplies
    # by one hundred and cuts off what is left, and prints 34.98. Effect: a creator total
    # that is one cent low, on any day where the sum happens to fall just under.
    printed, _ = run(tmp_path, WHOLE)
    assert "cr_002        2  $34.98" in printed
    assert 1000 + 2499 == 3499


def test_defect_the_total_is_not_the_sum_of_the_lines_above_it(tmp_path: Path) -> None:
    # On a machine in New York time the three lines add up to 87.96 and the total says 87.97.
    # The total is right and a line is wrong, and nothing on the page says which.
    printed, _ = run(tmp_path, WHOLE, tz="America/New_York")
    lines = [line for line in printed.splitlines() if line.startswith("cr_")]
    cents = [round(float(line.rsplit("$", 1)[1]) * 100) for line in lines]
    assert cents == [4798, 3498, 500] and sum(cents) == 8796
    assert "TOTAL            $87.97" in printed


def test_defect_a_second_run_counts_the_day_twice(tmp_path: Path) -> None:
    # Nothing stops a second run on the same file, and nothing notices one. Effect: the
    # sales of the day double, from 67.97 to 135.95, and stay doubled in the SQLite file.
    run(tmp_path, WHOLE)
    printed, _ = run(tmp_path, WHOLE)
    assert "loaded 8 rows" in printed
    assert "cr_001        4  $55.98" in printed and "TOTAL            $135.95" in printed


def test_defect_a_row_it_cannot_read_is_dropped_without_a_word(tmp_path: Path) -> None:
    # The file holds a tip of 12.50 written in dollars where cents belong. The script skips
    # the row, still says it loaded 8, and prints the same report as for the clean file.
    # Effect: the sale is missing and the count of loaded rows hides it.
    printed, written = run(tmp_path, BAD_ROW)
    clean_folder = tmp_path / "clean"
    clean_folder.mkdir()
    clean, clean_written = run(clean_folder, WHOLE)
    assert printed.replace(BAD_ROW, WHOLE) == clean and written == clean_written
    assert len((FIXTURES / BAD_ROW).read_text().splitlines()) == 12  # nine rows and three more


def test_defect_a_file_that_was_cut_off_is_loaded_as_if_it_were_whole(tmp_path: Path) -> None:
    # The download stopped after five rows and has no trailer line. The script does not look
    # for one. Effect: 62.98 where the whole file gives 67.97, with nothing to tell them apart.
    printed, _ = run(tmp_path, CUT_OFF)
    assert "loaded 5 rows" in printed and "TOTAL            $62.98" in printed


def test_defect_the_source_holds_the_path_of_one_machine_and_a_place_for_a_token() -> None:
    source = (LEGACY / "morning_report.py").read_text()
    assert 'STATEMENTS = "C:/Users/ops/Downloads/statements"' in source
    assert 'PORTAL_TOKEN = "PASTE-TOKEN-HERE"' in source
    # And the page beside it starts the debug server, which hands a shell to whoever finds it.
    assert "debug=True" in (LEGACY / "app.py").read_text()


# The same two files in the new pipeline: it refuses them and says why.


@pytest.mark.parametrize(
    ("statement", "refusal", "says"),
    [
        (BAD_ROW, UnknownShape, "statement"),
        (CUT_OFF, StatementCorrupt, "no trailer line"),
    ],
)
def test_the_new_pipeline_refuses_what_the_script_swallowed(
    statement: str, refusal: type[Exception], says: str
) -> None:
    body = (FIXTURES / statement).read_text()
    with pytest.raises(refusal) as refused:
        parse_statement(body, expected_day=date(2026, 11, 27), expected_tz="America/New_York")
    assert says in str(refused.value) or says == "statement"


def test_the_new_pipeline_reads_the_whole_file_in_integer_cents() -> None:
    body = (FIXTURES / WHOLE).read_text()
    parsed = parse_statement(body, expected_day=date(2026, 11, 27), expected_tz="America/New_York")
    assert len(parsed.lines) == 8
    assert sum(line.gross_cents for line in parsed.lines) == 6699  # refunds taken off
    sales = [line.gross_cents for line in parsed.lines if line.gross_cents > 0]
    assert sum(sales) == 8797  # what the script would call the total, to the cent
