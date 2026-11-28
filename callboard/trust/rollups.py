"""Roll ups. A total is computed over verified cells only and says what it leaves out.

Every query here starts from app.figure_cells, which lists the cells that should exist for
the period. A cell that was never written is counted as left out, never as zero.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from callboard.trust.figures import Basis, Figure, Tally, Unit

METRICS: dict[str, tuple[Unit, Basis]] = {
    "followers": ("count", "count"),
    "views": ("count", "count"),
    "link_clicks": ("count", "count"),
    "new_subscribers": ("count", "count"),
    "gross_revenue": ("usd_cents", "gross"),
    "net_revenue": ("usd_cents", "net"),
}

# Followers are a level, not a flow: the figure for a period is the level on its last day.
# In the day by day form every day shows its own level.
_GROUPS = """
SELECT
    c.creator_id, {day} AS day, c.kind, c.sub_key, c.status, c.reason,
    count(*) AS cells,
    COALESCE(sum(c.value), 0) AS value,
    COALESCE(sum(c.value_net), 0) AS value_net,
    COALESCE(sum(c.count), 0) AS events,
    count(c.value) AS known,
    max(c.pulled_at) AS pulled_at,
    max(c.run_id) AS run_id,
    bool_or(c.restated_at IS NOT NULL) AS restated,
    array_agg(DISTINCT c.source) FILTER (WHERE c.source IS NOT NULL) AS sources
FROM app.figure_cells(:first, :last) c
LEFT JOIN app.accounts a ON a.id = c.account_id
WHERE (:each_day OR NOT (c.kind = 'social' AND c.sub_key = 'followers' AND c.day <> :last))
  AND NOT (c.kind = 'social' AND c.sub_key = 'likes')
  AND (CAST(:creator_ids AS bigint[]) IS NULL OR c.creator_id = ANY(CAST(:creator_ids AS bigint[])))
  AND (CAST(:account_ids AS bigint[]) IS NULL OR c.account_id IS NULL
       OR c.account_id = ANY(CAST(:account_ids AS bigint[])))
  AND (CAST(:platform AS text) IS NULL OR c.account_id IS NULL OR a.platform = :platform)
GROUP BY c.creator_id, {day}, c.kind, c.sub_key, c.status, c.reason
"""


@dataclass(frozen=True)
class Rollup:
    first: date
    last: date
    by_creator: dict[int, dict[str, Figure]]
    totals: dict[str, Figure]


def _targets(kind: str, sub_key: str) -> list[tuple[str, str]]:
    """Which figures a group of cells feeds, and which of its sums each one takes."""
    if kind == "social":
        return [(sub_key, "value")]
    if kind == "clicks":
        return [("link_clicks", "value")]
    feeds = [("gross_revenue", "value"), ("net_revenue", "value_net")]
    if sub_key == "new_subscription":
        feeds.append(("new_subscribers", "events"))
    return feeds


def _add(tally: Tally, row: Any, column: str) -> None:
    tally.add(
        status=row.status,
        reason=row.reason,
        cells=row.cells,
        value=int(getattr(row, column)),
        known=row.known,
        pulled_at=row.pulled_at,
        run_id=row.run_id,
        restated=row.restated,
        sources=row.sources or (),
    )


def _params(
    first: date,
    last: date,
    creator_ids: Sequence[int] | None,
    account_ids: Sequence[int] | None,
    platform: str | None,
    each_day: bool,
) -> dict[str, Any]:
    return {
        "first": first,
        "last": last,
        "creator_ids": list(creator_ids) if creator_ids is not None else None,
        "account_ids": list(account_ids) if account_ids is not None else None,
        "platform": platform,
        "each_day": each_day,
    }


def rollup(
    db: Session,
    *,
    first: date,
    last: date,
    creator_ids: Sequence[int] | None = None,
    account_ids: Sequence[int] | None = None,
    platform: str | None = None,
) -> Rollup:
    rows = db.execute(
        text(_GROUPS.format(day="NULL::date")),
        _params(first, last, creator_ids, account_ids, platform, each_day=False),
    ).all()
    tallies: dict[int, dict[str, Tally]] = defaultdict(lambda: defaultdict(Tally))
    for row in rows:
        for metric, column in _targets(row.kind, row.sub_key):
            _add(tallies[row.creator_id][metric], row, column)
    overall: dict[str, Tally] = defaultdict(Tally)
    by_creator: dict[int, dict[str, Figure]] = {}
    for creator_id, metrics in tallies.items():
        figures: dict[str, Figure] = {}
        for metric, (unit, basis) in METRICS.items():
            tally = metrics[metric]
            overall[metric].merge(tally)
            figures[metric] = tally.figure(unit=unit, basis=basis, first=first, last=last)
        by_creator[creator_id] = figures
    totals = {
        metric: overall[metric].figure(unit=unit, basis=basis, first=first, last=last)
        for metric, (unit, basis) in METRICS.items()
    }
    return Rollup(first=first, last=last, by_creator=by_creator, totals=totals)


def daily(
    db: Session,
    *,
    creator_id: int,
    first: date,
    last: date,
    account_ids: Sequence[int] | None = None,
) -> dict[str, list[tuple[date, Figure]]]:
    """One figure per metric and day for one creator, for the trend charts."""
    rows = db.execute(
        text(_GROUPS.format(day="c.day")),
        _params(first, last, [creator_id], account_ids, None, each_day=True),
    ).all()
    tallies: dict[str, dict[date, Tally]] = defaultdict(lambda: defaultdict(Tally))
    for row in rows:
        for metric, column in _targets(row.kind, row.sub_key):
            _add(tallies[metric][row.day], row, column)
    return {
        metric: [
            (day, tallies[metric][day].figure(unit=unit, basis=basis, first=day, last=day))
            for day in sorted(tallies[metric])
        ]
        for metric, (unit, basis) in METRICS.items()
    }


def by_type(
    db: Session, *, creator_id: int, first: date, last: date
) -> dict[str, dict[str, Figure]]:
    """Gross and net per revenue type for one creator, with the event count of each type."""
    rows = db.execute(
        text(_GROUPS.format(day="NULL::date")),
        _params(first, last, [creator_id], None, None, False),
    ).all()
    tallies: dict[str, dict[str, Tally]] = defaultdict(lambda: defaultdict(Tally))
    for row in rows:
        if row.kind != "revenue":
            continue
        _add(tallies[row.sub_key]["gross"], row, "value")
        _add(tallies[row.sub_key]["net"], row, "value_net")
        _add(tallies[row.sub_key]["events"], row, "events")
    return {
        kind: {
            "gross": parts["gross"].figure(unit="usd_cents", basis="gross", first=first, last=last),
            "net": parts["net"].figure(unit="usd_cents", basis="net", first=first, last=last),
            "events": parts["events"].figure(unit="count", basis="count", first=first, last=last),
        }
        for kind, parts in tallies.items()
    }
