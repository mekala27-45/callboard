"""Run the legacy morning report and the new pipeline over the same days, and explain every
difference.

For each day that has a statement, the statement is fetched from the vendor the way the
pipeline fetches it and handed to the legacy script, day after day, the way one person would
have run it each morning. What the script printed is compared with the verified gross revenue
of the new pipeline for that day. Each difference is split into its causes by recomputing from
the lines of the statement, in integer cents:

    legacy defect         a sale filed under the local day of the machine, not the agency day
    legacy defect         a cent lost when floating point dollars are cut back to cents
    change of definition  the legacy total is sales, the new figure takes refunds off
    new defect            whatever is left. This has to be zero.

Usage: uv run python scripts/legacy_shadow.py --out docs/migration
The service has to be running, because the vendor is reached over HTTP.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from datetime import date
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx2
from sqlalchemy import select, text

from callboard.context import build_context
from callboard.db import models as m
from callboard.ingest.statement import ParsedStatement, parse_statement
from callboard.ingest.vendor import Vendor, VendorThrottled
from callboard.settings import AGENCY_TZ, load_settings

LEGACY = Path(__file__).resolve().parent.parent / "legacy" / "morning_report.py"
SALES = ("new_subscription", "renewal", "tip", "paid_message", "paid_post")


@dataclass
class Day:
    day: str
    rows: int
    legacy_cents: int
    new_cents: int
    difference: int
    day_boundary: int
    float_truncation: int
    refunds_not_taken_off: int
    unexplained: int
    creator_lines: int
    creator_lines_a_cent_low: int


def run_legacy(folder: Path, statement: Path, day: date, tz: str) -> tuple[int, dict[str, int]]:
    """What the script printed as the total, and what it wrote per creator, in cents."""
    subprocess.run(
        [sys.executable, str(LEGACY), str(statement), day.isoformat()],
        cwd=folder,
        env={"TZ": tz, "PATH": os.environ["PATH"]},
        capture_output=True,
        text=True,
        check=True,
    )
    total = 0
    creators: dict[str, int] = {}
    with (folder / "morning_report.csv").open() as written:
        for row in csv.DictReader(written):
            dollars, _, cents = row["total"].partition(".")
            value = int(dollars) * 100 + int(cents)
            if row["creator"] == "TOTAL":
                total = value
            else:
                creators[row["creator"]] = value
    return total, creators


def explain(
    parsed: ParsedStatement, legacy: int, per_creator: dict[str, int], new: int, tz: str
) -> Day:
    machine = ZoneInfo(tz)
    sales = [line for line in parsed.lines if line.type in SALES]
    refunds = sum(line.gross_cents for line in parsed.lines if line.type not in SALES)
    on_the_day = [
        line for line in sales if line.occurred_at.astimezone(machine).date() == parsed.day
    ]
    exact = sum(line.gross_cents for line in on_the_day)
    shifted = sum(line.gross_cents for line in sales) - exact
    exact_by_creator: dict[str, int] = {}
    for line in on_the_day:
        exact_by_creator[line.creator] = exact_by_creator.get(line.creator, 0) + line.gross_cents
    expected_new = sum(line.gross_cents for line in parsed.lines)
    return Day(
        day=parsed.day.isoformat(),
        rows=len(parsed.lines),
        legacy_cents=legacy,
        new_cents=new,
        difference=legacy - new,
        day_boundary=-shifted,
        float_truncation=legacy - exact,
        refunds_not_taken_off=-refunds,
        unexplained=expected_new - new,
        creator_lines=len(per_creator),
        creator_lines_a_cent_low=sum(
            1 for creator, value in per_creator.items() if value < exact_by_creator[creator]
        ),
    )


def fetch(vendor: Vendor, day: date) -> httpx2.Response:
    """One statement. The vendor limits how fast it is asked, and says how long to wait."""
    while True:
        try:
            answer = vendor.get(f"/subscriptions/v1/statements/{day}", {"tz": AGENCY_TZ})
        except VendorThrottled as asked:
            time.sleep(asked.wait.total_seconds() + 1)
            continue
        answer.raise_for_status()
        return answer


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--tz", default="America/Los_Angeles", help="the zone of the old laptop")
    parser.add_argument("--keep", type=Path, help="copy the SQLite file of the run to this path")
    args = parser.parse_args()
    ctx = build_context(load_settings(), pool_size=1, max_overflow=1)
    days: list[Day] = []
    try:
        with ctx.sessions() as db, tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            vendor = Vendor(ctx, "subscriptions")
            for day in db.scalars(
                select(m.Statement.day).where(m.Statement.current).order_by(m.Statement.day)
            ):
                answer = fetch(vendor, day)
                statement = folder / f"statement-{day}.csv"
                statement.write_text(answer.text)
                parsed = parse_statement(answer.text, expected_day=day, expected_tz=AGENCY_TZ)
                legacy, per_creator = run_legacy(folder, statement, day, args.tz)
                row = db.execute(
                    text(
                        "SELECT coalesce(sum(value) FILTER (WHERE status = 'verified'), 0), "
                        "count(*) FILTER (WHERE status <> 'verified') "
                        "FROM app.figure_status WHERE kind = 'revenue' AND day = :day"
                    ),
                    {"day": day},
                ).one()
                if row[1]:
                    print(f"{day}: {row[1]} cells are not verified, so the day is left out.")
                    continue
                days.append(explain(parsed, legacy, per_creator, int(row[0]), args.tz))
            if args.keep:
                shutil.copyfile(folder / "agency.db", args.keep)
    finally:
        ctx.upstream.close()
        ctx.engine.dispose()

    args.out.mkdir(parents=True, exist_ok=True)
    with (args.out / "shadow-days.csv").open("w", newline="") as out:
        writer = csv.DictWriter(out, fieldnames=list(asdict(days[0])))
        writer.writeheader()
        writer.writerows(asdict(one) for one in days)
    for one in days:
        parts = one.day_boundary + one.float_truncation + one.refunds_not_taken_off
        assert one.difference == parts + one.unexplained, one
    summary = {
        "machine_zone": args.tz,
        "first_day": days[0].day,
        "last_day": days[-1].day,
        "days": len(days),
        "days_that_differ": sum(1 for d in days if d.difference),
        "statement_rows": sum(d.rows for d in days),
        "legacy_total_cents": sum(d.legacy_cents for d in days),
        "new_total_cents": sum(d.new_cents for d in days),
        "difference_cents": sum(d.difference for d in days),
        "day_boundary": {
            "days": sum(1 for d in days if d.day_boundary),
            "cents": sum(d.day_boundary for d in days),
        },
        "float_truncation": {
            "days": sum(1 for d in days if d.float_truncation),
            "cents": sum(d.float_truncation for d in days),
            "creator_lines": sum(d.creator_lines for d in days),
            "creator_lines_a_cent_low": sum(d.creator_lines_a_cent_low for d in days),
        },
        "refunds_not_taken_off": {
            "days": sum(1 for d in days if d.refunds_not_taken_off),
            "cents": sum(d.refunds_not_taken_off for d in days),
        },
        "unexplained": {
            "days": sum(1 for d in days if d.unexplained),
            "cents": sum(d.unexplained for d in days),
        },
    }
    (args.out / "shadow-summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 1 if summary["unexplained"]["days"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
