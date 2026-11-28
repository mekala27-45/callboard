"""The one rule, tested against random failures.

A number is either verified against its controlling source, or it says that it is not.

For any schedule of the faults the simulator can produce:

1. a cell marked verified equals the truth;
2. a total marked verified equals the sum of the truth of its cells;
3. when nothing is lost for good, every cell reaches verified once the system is quiet.

The first two are checked after every step of the scenario, not only at the end. The truth
comes from the simulator's own tables, which the console never reads.

On failure the seed and the fault schedule are printed with the assertion. Paste them into
`replay` at the bottom of this file to run that one scenario again.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from hypothesis import HealthCheck, given
from hypothesis import settings as hypothesis_settings
from hypothesis import strategies as st
from sqlalchemy import Engine, select, text

from callboard.clock import FakeClock
from callboard.db import models as m
from callboard.domain.days import day_start
from callboard.queue import jobs
from callboard.settings import Settings
from callboard.trust import breaks
from callboard.trust.rollups import rollup
from callboard.upstream.models import LostEvent, SocialDay, TruthClick, TruthRevenue
from callboard.world import WorldCreator, build_world
from tests.support import Stack, build_stack, reset_database

pytestmark = [pytest.mark.integration, pytest.mark.property]

DAY = date(2026, 11, 14)  # the live day. Yesterday is history, tomorrow is the morning after.
MIDNIGHT = datetime(2026, 11, 14, 5, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
WINDOWS = {
    "evening": (timedelta(hours=18), timedelta(hours=22)),  # sales are busiest here
    "morning": (timedelta(hours=25, minutes=30), timedelta(hours=28, minutes=30)),  # statement time
}
MENU = [
    *[
        ("subscriptions", kind)
        for kind in (
            "duplicates", "drops", "reorder", "delay", "rate_limit_storm", "token_expiry",
            "schema_change", "downtime", "late_statement", "portal_change",
        )
    ],
    *[
        ("links", kind)
        for kind in (
            "duplicates", "drops", "reorder", "delay", "rate_limit_storm", "token_expiry",
            "partial_failure", "schema_change", "downtime",
        )
    ],
    *[
        ("instagram", kind)
        for kind in (
            "duplicates", "drops", "rate_limit_storm", "token_expiry", "partial_failure",
            "schema_change", "downtime",
        )
    ],
]  # fmt: skip
POKES = {
    "subscriptions": ("pull_statement", {}),
    "links": ("pull_link_summary", {}),
    "instagram": ("pull_metrics", {"platform": "instagram"}),
}
CHECKPOINTS = [
    timedelta(hours=h, minutes=mi)
    for h, mi in (
        (2, 40), (6, 45),  # yesterday's statement loads, the morning pulls run
        (18, 0), (20, 0), (22, 0),  # the evening window
        (25, 30), (26, 40), (28, 5), (28, 30),  # statement, grace period, repair
        (29, 15), (30, 45), (36, 0),  # the morning after
    )
]  # fmt: skip
# When a person follows the runbook: reconnect what needs it, ask again for failed repairs.
PERSON = [
    timedelta(hours=22, minutes=15),
    timedelta(hours=28, minutes=45),
    timedelta(hours=32, minutes=30),
]
THE_END = timedelta(hours=36)


@dataclass(frozen=True)
class Plan:
    integration: str
    kind: str
    window: str
    offset_minutes: int
    minutes: int
    strength: int
    params: dict[str, Any] = field(default_factory=dict)

    def starts(self) -> timedelta:
        return WINDOWS[self.window][0] + timedelta(minutes=self.offset_minutes)


@st.composite
def plans(draw: st.DrawFn) -> Plan:
    integration, kind = draw(st.sampled_from(MENU))
    params: dict[str, Any] = {}
    if kind == "drops" and integration != "instagram":
        after = draw(st.sampled_from(["never", "later", "much later", "lost"]))
        if after == "later":
            params["redeliver_after_minutes"] = 3
        elif after == "much later":
            params["redeliver_after_minutes"] = 400
        elif after == "lost":
            params["lose"] = True
    elif kind == "delay":
        params["minutes"] = draw(st.sampled_from([5, 90, 420]))
    elif kind == "reorder":
        params["window_minutes"] = draw(st.integers(1, 10))
    elif kind == "partial_failure":
        params["page"] = draw(st.sampled_from([1, 2]))
    elif kind == "late_statement":
        params["hours"] = draw(st.sampled_from([1, 3]))
    return Plan(
        integration=integration,
        kind=kind,
        window=draw(st.sampled_from(sorted(WINDOWS))),
        offset_minutes=draw(st.integers(0, 179)),
        minutes=draw(st.integers(1, 10)),
        strength=draw(st.integers(1, 3)),
        params=params,
    )


def schedules() -> st.SearchStrategy[list[Plan]]:
    # At most two late statements, so the last one is in well before the final check.
    return st.lists(plans(), max_size=6).filter(
        lambda chosen: sum(1 for plan in chosen if plan.kind == "late_statement") <= 2
    )


def tiny_world() -> tuple[WorldCreator, ...]:
    """Two small creators with two Instagram accounts each. Small enough to run hundreds of
    times, busy enough that most faults land on something."""
    world = build_world(DAY)
    return tuple(replace(world[n], accounts=world[n].accounts[:2]) for n in (3, 7))


class Truth:
    """What really happened, read from the simulator's tables."""

    def __init__(self, stack: Stack) -> None:
        with stack.ctx.sessions() as db:
            self.creator_ref = dict(db.execute(select(m.Creator.id, m.Creator.ref)).all())
            self.account_ref = dict(db.execute(select(m.Account.id, m.Account.ref)).all())
        with stack.sim.sessions() as db:
            self.revenue: dict[tuple[str, date, str], tuple[int, int]] = {
                (row.creator_ref, row.day, row.type): (int(row.gross), int(row.events))
                for row in db.execute(
                    text(
                        "SELECT creator_ref, day, type, sum(gross_cents) AS gross, "
                        "count(*) AS events FROM upstream.revenue_events GROUP BY 1, 2, 3"
                    )
                )
            }
            self.clicks: dict[tuple[str, date], int] = {
                (row.link_ref, row.day): int(row.clicks)
                for row in db.execute(
                    text(
                        "SELECT link_ref, day, count(*) AS clicks "
                        "FROM upstream.link_clicks GROUP BY 1, 2"
                    )
                )
            }
            self.social = {
                (row.account_ref, row.day): {
                    "followers": row.followers, "views": row.views, "likes": row.likes
                }
                for row in db.scalars(select(SocialDay))
            }  # fmt: skip
            lost = set(db.scalars(select(LostEvent.event_id)))
            self.lost_revenue = {
                (row.creator_ref, row.day, row.type)
                for row in db.scalars(select(TruthRevenue).where(TruthRevenue.event_id.in_(lost)))
            }
            self.lost_clicks = {
                (row.link_ref, row.day)
                for row in db.scalars(select(TruthClick).where(TruthClick.event_id.in_(lost)))
            }

    def of(self, cell: m.FigureCell) -> tuple[int | None, int | None]:
        """The true value and count for a cell. None where the kind has no count."""
        if cell.kind == "revenue":
            key = (self.creator_ref[cell.creator_id], cell.day, cell.sub_key)
            return self.revenue.get(key, (0, 0))
        account = self.account_ref[cell.account_id or 0]
        if cell.kind == "clicks":
            clicks = self.clicks.get((account, cell.day), 0)
            return clicks, clicks
        return self.social[(account, cell.day)][cell.sub_key], None

    def lost(self, cell: m.FigureCell) -> bool:
        if cell.kind == "revenue":
            return (self.creator_ref[cell.creator_id], cell.day, cell.sub_key) in self.lost_revenue
        if cell.kind == "clicks":
            return (self.account_ref[cell.account_id or 0], cell.day) in self.lost_clicks
        return False


def assert_verified_means_true(stack: Stack, where: str) -> None:
    truth = Truth(stack)
    with stack.ctx.sessions() as db:
        verified = db.scalars(select(m.FigureCell).where(m.FigureCell.status == "verified")).all()
        totals = rollup(db, first=DAY - timedelta(days=1), last=DAY)
    for cell in verified:
        value, count = truth.of(cell)
        assert cell.value == value, (
            f"{where}: a verified {cell.kind} cell holds {cell.value}, truth is {value}"
        )
        if count is not None:
            assert cell.count == count, (
                f"{where}: verified {cell.kind} count {cell.count} != {count}"
            )

    # A total marked verified equals the sum of the truth of its cells.
    days = (DAY - timedelta(days=1), DAY)
    for creator_id, figures in totals.by_creator.items():
        ref = truth.creator_ref[creator_id]
        accounts = [
            a for a in truth.account_ref.values() if stack.sim.creator_of_account[a].ref == ref
        ]
        gross = sum(v for (c, d, _t), (v, _n) in truth.revenue.items() if c == ref and d in days)
        new_subs = sum(
            n for (c, d, t), (_v, n) in truth.revenue.items()
            if c == ref and d in days and t == "new_subscription"
        )  # fmt: skip
        expected = {
            "gross_revenue": gross,
            "new_subscribers": new_subs,
            "link_clicks": sum(truth.clicks.get((a, d), 0) for a in accounts for d in days),
            "views": sum(truth.social[(a, d)]["views"] for a in accounts for d in days),
            "followers": sum(truth.social[(a, DAY)]["followers"] for a in accounts),
        }
        for metric, true_total in expected.items():
            figure = figures[metric]
            if figure.status == "verified":
                assert figure.excluded == 0
                assert figure.value == true_total, (
                    f"{where}: verified total {metric} for {ref} is {figure.value}, "
                    f"truth is {true_total}"
                )


def assert_everything_verified(stack: Stack) -> None:
    truth = Truth(stack)
    with stack.ctx.sessions() as db:
        grid = db.execute(
            text(
                "SELECT kind, creator_id, account_id, day, sub_key, status, reason "
                "FROM app.figure_cells(:first, :last)"
            ),
            {"first": DAY - timedelta(days=1), "last": DAY},
        ).all()
    assert len(grid) == 2 * (2 * 7 + 4 + 4 * 3)
    for row in grid:
        cell = m.FigureCell(
            kind=row.kind, creator_id=row.creator_id, account_id=row.account_id, day=row.day,
            sub_key=row.sub_key,
        )  # fmt: skip
        if truth.lost(cell):
            # The vendor cannot resend it, so the cell must keep saying it does not add up.
            assert row.status != "verified", f"a cell with a lost event claims verified: {row}"
        else:
            assert row.status == "verified", f"still not verified once quiet: {tuple(row)}"


def run(app_settings: Settings, engine: Engine, chosen: list[Plan], seed: int) -> None:
    reset_database(engine)
    clock = FakeClock(MIDNIGHT)
    with build_stack(app_settings, engine, clock, tiny_world(), 1, jitter_seed=seed) as stack:
        with stack.ctx.sessions.begin() as db:
            db.execute(
                text(
                    "UPDATE app.schedules SET enabled = false WHERE name LIKE 'posts.%' "
                    "OR (name LIKE 'metrics.%' AND name <> 'metrics.instagram')"
                )
            )
        stack.settle()

        steps: dict[timedelta, list[tuple[str, Any]]] = {}
        for offset in CHECKPOINTS:
            steps.setdefault(offset, [])
        for plan in chosen:
            steps.setdefault(plan.starts(), []).append(("fault", plan))
            steps.setdefault(plan.starts() + MINUTE, []).append(("poke", plan.integration))
            steps.setdefault(plan.starts() + timedelta(minutes=plan.minutes + 1), [])
        for offset in PERSON:
            steps.setdefault(offset, []).append(("person", None))

        for offset in sorted(steps):
            now = day_start(DAY) + offset
            clock.set(now)
            for action, detail in steps[offset]:
                if action == "fault":
                    stack.fault(
                        detail.integration, detail.kind, strength=detail.strength,
                        minutes=detail.minutes, params=detail.params,
                    )  # fmt: skip
                elif action == "poke":
                    job_type, payload = POKES[detail]
                    with stack.ctx.sessions.begin() as db:
                        jobs.enqueue(
                            db, type=job_type, now=now, payload=payload, integration=detail
                        )
                else:
                    stack.reconnect_all()
                    with stack.ctx.sessions.begin() as db:
                        breaks.reopen_failed(db, now)
            stack.settle()
            assert_verified_means_true(stack, f"at {offset}")
        assert offset == THE_END
        assert_everything_verified(stack)


EXAMPLES = int(os.environ.get("INVARIANT_EXAMPLES", "25"))


@hypothesis_settings(
    max_examples=EXAMPLES,
    deadline=None,
    print_blob=True,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.function_scoped_fixture],
)
@given(chosen=schedules(), seed=st.integers(0, 2**31 - 1))
def test_a_verified_number_is_true_under_any_schedule_of_faults(
    settings: Settings, migrated: Engine, chosen: list[Plan], seed: int
) -> None:
    try:
        run(settings, migrated, chosen, seed)
    except AssertionError as failure:
        raise AssertionError(f"{failure}\nseed={seed}\nfaults={chosen!r}") from failure


def test_the_quiet_case_has_nothing_to_hide(settings: Settings, migrated: Engine) -> None:
    """No faults at all. Everything is verified, and nothing was repaired or restated."""
    run(settings, migrated, [], seed=1)
    with migrated.connect() as connection:
        repaired = connection.execute(
            text("SELECT count(*) FROM app.reconciliation_breaks")
        ).scalar()
        restated = connection.execute(
            text("SELECT count(*) FROM app.figure_status WHERE restated_at IS NOT NULL")
        ).scalar()
    assert (repaired, restated) == (0, 0)


def replay(app_settings: Settings, engine: Engine) -> None:
    """Paste a printed seed and fault list here to run one failing scenario again."""
    run(app_settings, engine, [], seed=0)
