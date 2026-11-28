"""Roll ups. A total is computed over verified cells only and says what it leaves out.

Every query here starts from app.figure_cells, which lists the cells that should exist for
the period. A cell that was never written is counted as left out, never as zero.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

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
_GROUPS = """
SELECT
    c.creator_id, c.kind, c.sub_key, c.status, c.reason,
    count(*) AS cells,
    COALESCE(sum(c.value), 0) AS value,
    COALESCE(sum(c.value_net), 0) AS value_net,
    COALESCE(sum(c.count), 0) AS events,
    count(c.value) AS known,
    max(c.pulled_at) AS pulled_at,
    max(c.run_id) AS run_id,
    bool_or(c.restated_at IS NOT NULL) AS restated,
    min(c.source) AS source
FROM app.figure_cells(:first, :last) c
LEFT JOIN app.accounts a ON a.id = c.account_id
WHERE NOT (c.kind = 'social' AND c.sub_key = 'followers' AND c.day <> :last)
  AND NOT (c.kind = 'social' AND c.sub_key = 'likes')
  AND (CAST(:creator_ids AS bigint[]) IS NULL OR c.creator_id = ANY(CAST(:creator_ids AS bigint[])))
  AND (CAST(:platform AS text) IS NULL OR c.account_id IS NULL OR a.platform = :platform)
GROUP BY c.creator_id, c.kind, c.sub_key, c.status, c.reason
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


def rollup(
    db: Session,
    *,
    first: date,
    last: date,
    creator_ids: Sequence[int] | None = None,
    platform: str | None = None,
) -> Rollup:
    rows = db.execute(
        text(_GROUPS),
        {
            "first": first,
            "last": last,
            "creator_ids": list(creator_ids) if creator_ids is not None else None,
            "platform": platform,
        },
    ).all()
    tallies: dict[int, dict[str, Tally]] = defaultdict(lambda: defaultdict(Tally))
    for row in rows:
        for metric, column in _targets(row.kind, row.sub_key):
            tallies[row.creator_id][metric].add(
                status=row.status,
                reason=row.reason,
                cells=row.cells,
                value=int(getattr(row, column)),
                known=row.known,
                pulled_at=row.pulled_at,
                run_id=row.run_id,
                restated=row.restated,
                source=row.source,
            )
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
