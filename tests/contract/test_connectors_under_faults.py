"""Each connector against the simulator under each fault.

The simulator tests show that a switch does what it says. These show what the console does
about it: wait, refresh, resume, set aside, stay unverified, repair. Never show a wrong number.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from sqlalchemy import func, select, text

from callboard.clock import FakeClock
from callboard.db import models as m
from callboard.db.state import set_state
from callboard.domain.days import day_start, local_day
from callboard.queue import jobs
from callboard.upstream.emitter import Emitter
from callboard.upstream.models import TruthClick, TruthPost, TruthRevenue
from callboard.upstream.statement import build_statement
from tests.support import Stack

pytestmark = [pytest.mark.integration, pytest.mark.contract]

HOUR = timedelta(hours=1)
MINUTE = timedelta(minutes=1)
PLATFORMS = ("instagram", "tiktok", "x", "snapchat", "youtube")


@pytest.fixture
def clock() -> FakeClock:
    """These tests start at local midnight, so the first day is live from its first second.

    A day that began before the system was connected is loaded by id from its statement,
    like the rest of history. The repair path under test here belongs to days that were
    live from the start.
    """
    return FakeClock(datetime(2026, 11, 14, 5, 0, tzinfo=UTC))


def without_post_pulls(stack: Stack) -> None:
    """Long timelines that are not about posts skip the ten minute post pulls."""
    for platform in PLATFORMS:
        stack.set_schedule(f"posts.{platform}", enabled=False)


def only(stack: Stack, job_type: str, integration: str, **payload: Any) -> int:
    """Drop whatever is waiting and queue exactly one job."""
    with stack.ctx.sessions.begin() as db:
        db.execute(text("DELETE FROM app.jobs"))
        job_id = jobs.enqueue(
            db, type=job_type, now=stack.clock.now(), payload=payload, integration=integration
        )
    assert job_id is not None
    return job_id


def last_run(stack: Stack) -> m.JobRun:
    with stack.ctx.sessions() as db:
        return db.scalars(select(m.JobRun).order_by(m.JobRun.id.desc()).limit(1)).one()


def integration(stack: Stack, kind: str) -> m.Integration:
    with stack.ctx.sessions() as db:
        return db.scalars(select(m.Integration).where(m.Integration.kind == kind)).one()


def to_local(
    stack: Stack, days_ahead: int, hour: int, minute: int = 0, step: timedelta = 2 * HOUR
) -> None:
    """Let time run to a local wall clock time."""
    today = local_day(stack.clock.now())
    target = day_start(today + timedelta(days=days_ahead)) + timedelta(hours=hour, minutes=minute)
    stack.advance(target - stack.clock.now(), step=step)


def next_sale(stack: Stack, after: timedelta = timedelta(seconds=5)) -> TruthRevenue:
    with stack.sim.sessions() as db:
        return db.scalars(
            select(TruthRevenue)
            .where(TruthRevenue.occurred_at > stack.clock.now() + after)
            .order_by(TruthRevenue.occurred_at)
            .limit(1)
        ).one()


def cells(stack: Stack, kind: str, day: date) -> list[m.FigureCell]:
    with stack.ctx.sessions() as db:
        return list(
            db.scalars(
                select(m.FigureCell)
                .where(m.FigureCell.kind == kind, m.FigureCell.day == day)
                .order_by(m.FigureCell.creator_id, m.FigureCell.account_id, m.FigureCell.sub_key)
            )
        )


def cell_of(stack: Stack, sale: TruthRevenue) -> m.FigureCell:
    with stack.ctx.sessions() as db:
        creator = db.scalar(select(m.Creator.id).where(m.Creator.ref == sale.creator_ref))
        return db.scalars(
            select(m.FigureCell).where(
                m.FigureCell.kind == "revenue",
                m.FigureCell.creator_id == creator,
                m.FigureCell.day == sale.day,
                m.FigureCell.sub_key == sale.type,
            )
        ).one()


def truth_for(stack: Stack, sale: TruthRevenue) -> tuple[int, int]:
    with stack.sim.sessions() as db:
        total, count = db.execute(
            select(func.sum(TruthRevenue.gross_cents), func.count()).where(
                TruthRevenue.creator_ref == sale.creator_ref,
                TruthRevenue.day == sale.day,
                TruthRevenue.type == sale.type,
            )
        ).one()
    return int(total), int(count)


def deeper_history(stack: Stack, days: int = 6) -> None:
    """Enough posts for one account to need a second page."""
    stack.sim.history_days = days
    Emitter(stack.sim).prepare()
    now = stack.clock.now()
    start = (local_day(now) - timedelta(days=days)).isoformat()
    with stack.ctx.sessions.begin() as db:
        set_state(db, "history", {"anchor": local_day(now).isoformat(), "start": start}, now)


def test_a_pull_waits_as_long_as_the_vendor_asks(stack: Stack) -> None:
    job_id = only(stack, "pull_posts", "tiktok", platform="tiktok")
    with stack.ctx.sessions.begin() as db:
        other = jobs.enqueue(
            db, type="pull_metrics", now=stack.clock.now(), payload={"platform": "tiktok"},
            integration="tiktok",
        )  # fmt: skip
    stack.fault("tiktok", "rate_limit_storm", strength=2, minutes=2)
    asked = stack.clock.now()
    stack.worker.drain()
    with stack.ctx.sessions() as db:
        waiting, held = db.get(m.Job, job_id), db.get(m.Job, other)
    assert waiting is not None and held is not None
    assert (waiting.status, waiting.attempts) == ("queued", 0)
    assert waiting.run_after == held.run_after == asked + timedelta(seconds=40)
    assert last_run(stack).status == "deferred"
    assert integration(stack, "tiktok").state == "ok"  # being told to wait is not a failure

    stack.clock.advance(2 * MINUTE)
    stack.worker.drain()
    with stack.ctx.sessions() as db:
        assert (db.scalar(select(func.count()).select_from(m.Post)) or 0) > 0
        assert {j.status for j in db.scalars(select(m.Job))} == {"done"}


def test_an_expired_token_is_refreshed_once_and_the_pull_goes_on(stack: Stack) -> None:
    only(stack, "pull_posts", "youtube", platform="youtube")
    stack.worker.drain()
    first_token = integration(stack, "youtube").token_cipher
    stack.fault("youtube", "token_expiry", strength=1, minutes=1)
    stack.clock.advance(10 * MINUTE)
    only(stack, "pull_posts", "youtube", platform="youtube")
    stack.worker.drain()
    after = integration(stack, "youtube")
    assert last_run(stack).status == "ok"
    assert after.state == "ok" and after.consecutive_failures == 0
    assert after.token_cipher != first_token


def test_refused_credentials_move_the_integration_to_needs_reconnect(stack: Stack) -> None:
    stack.fault("youtube", "token_expiry", strength=2, minutes=5)
    job_id = only(stack, "pull_posts", "youtube", platform="youtube")
    stack.worker.drain()
    refused = integration(stack, "youtube")
    with stack.ctx.sessions() as db:
        job = db.get(m.Job, job_id)
    assert refused.state == "needs_reconnect" and refused.token_cipher is None
    assert last_run(stack).status == "failed"
    assert last_run(stack).error == "GiveUp: YouTube refused the stored credentials."
    assert job is not None and job.status == "done"  # not retried five times

    # While it needs a person, the next pull does not even knock.
    only(stack, "pull_posts", "youtube", platform="youtube")
    stack.worker.drain()
    assert integration(stack, "youtube").consecutive_failures == refused.consecutive_failures
    assert last_run(stack).error == "GiveUp: YouTube needs to be reconnected."

    # The fault clearing is not enough. Someone has to reconnect.
    stack.clock.advance(6 * MINUTE)
    only(stack, "pull_posts", "youtube", platform="youtube")
    stack.worker.drain()
    assert integration(stack, "youtube").state == "needs_reconnect"
    stack.reconnect_all()
    only(stack, "pull_posts", "youtube", platform="youtube")
    stack.worker.drain()
    assert integration(stack, "youtube").state == "ok" and last_run(stack).status == "ok"


def test_a_failed_page_resumes_from_the_cursor_with_no_duplicate(stack: Stack) -> None:
    deeper_history(stack)
    account = next(
        a for a in stack.sim.creators[0].accounts if a.platform == "snapchat" and a.primary
    )
    with stack.sim.sessions() as db:
        truth = db.scalar(
            select(func.count())
            .select_from(TruthPost)
            .where(
                TruthPost.account_ref == account.ref, TruthPost.published_at <= stack.clock.now()
            )
        )
    truth = truth or 0
    assert truth > 50

    def held() -> int:
        with stack.ctx.sessions() as db:
            return (
                db.scalar(
                    select(func.count())
                    .select_from(m.Post)
                    .join(m.Account, m.Account.id == m.Post.account_id)
                    .where(m.Account.ref == account.ref)
                )
                or 0
            )

    stack.fault("snapchat", "partial_failure", minutes=2, params={"page": 2})
    job_id = only(stack, "pull_posts", "snapchat", platform="snapchat")
    stack.worker.drain()
    with stack.ctx.sessions() as db:
        job = db.get(m.Job, job_id)
    assert held() == 50 and last_run(stack).status == "failed"
    assert job is not None and job.status == "queued"  # it will try again by itself
    assert integration(stack, "snapchat").state == "degraded"

    stack.clock.advance(3 * MINUTE)
    stack.worker.drain()
    assert held() == truth  # every post once: the unique key would refuse a second copy
    assert last_run(stack).status == "ok" and last_run(stack).rows_written >= truth - 50
    assert integration(stack, "snapchat").state == "ok"


def test_overlapping_pages_do_not_create_duplicate_posts(stack: Stack) -> None:
    deeper_history(stack)
    stack.fault("snapchat", "duplicates", minutes=2)
    only(stack, "pull_posts", "snapchat", platform="snapchat")
    stack.worker.drain()
    with stack.sim.sessions() as truth, stack.ctx.sessions() as db:
        expected = truth.scalar(
            select(func.count())
            .select_from(TruthPost)
            .where(TruthPost.id.like("po%"), TruthPost.published_at <= stack.clock.now())
            .where(
                TruthPost.account_ref.in_(
                    [a.ref for a in stack.sim.account_by_ref.values() if a.platform == "snapchat"]
                )
            )
        )
        assert db.scalar(select(func.count()).select_from(m.Post)) == expected
    assert (
        last_run(stack).rows_read > last_run(stack).rows_written
    )  # the repeats were read, not kept


def test_a_schema_change_quarantines_the_batch_and_writes_nothing(stack: Stack) -> None:
    today = local_day(stack.clock.now())
    span = {
        "first": (today - timedelta(days=3)).isoformat(),
        "last": (today - timedelta(days=1)).isoformat(),
    }
    stack.fault("instagram", "schema_change", minutes=2)
    for _ in range(2):  # the second pull must not bury the first report under a copy
        job_id = only(stack, "pull_metrics", "instagram", platform="instagram", **span)
        stack.worker.drain()
    with stack.ctx.sessions() as db:
        letters = db.scalars(select(m.DeadLetter)).all()
        job = db.get(m.Job, job_id)
        assert db.scalar(select(func.count()).select_from(m.SocialSnapshot)) == 0
    assert [(d.kind, d.source, d.reference) for d in letters] == [
        ("schema", "instagram", "metrics")
    ]
    assert "follower_count" in str(letters[0].payload) and letters[0].resolved_at is None
    assert job is not None and job.status == "done" and "shape" in (last_run(stack).error or "")
    assert integration(stack, "instagram").state == "degraded"

    stack.clock.advance(3 * MINUTE)
    only(stack, "pull_metrics", "instagram", platform="instagram", **span)
    stack.worker.drain()
    with stack.ctx.sessions() as db:
        assert (db.scalar(select(func.count()).select_from(m.SocialSnapshot)) or 0) > 0
        assert db.scalars(select(m.DeadLetter)).one().resolved_at is not None
    assert integration(stack, "instagram").state == "ok"


def test_rows_the_platform_left_out_stay_unverified_until_the_next_pull(stack: Stack) -> None:
    today = local_day(stack.clock.now())
    yesterday = today - timedelta(days=1)
    span = {"first": (today - timedelta(days=3)).isoformat(), "last": yesterday.isoformat()}
    stack.fault("x", "drops", minutes=2)
    only(stack, "pull_metrics", "x", platform="x", **span)
    stack.worker.drain()
    social = cells(stack, "social", yesterday)
    assert social and {(c.status, c.value, c.reason) for c in social} == {
        ("unverified", None, "No snapshot for this day yet.")
    }
    stack.clock.advance(3 * MINUTE)
    only(stack, "pull_metrics", "x", platform="x", **span)
    stack.worker.drain()
    assert {c.status for c in cells(stack, "social", yesterday)} == {"verified"}


def test_downtime_leaves_figures_unverified_never_wrong(stack: Stack) -> None:
    stack.settle()
    without_post_pulls(stack)
    day = local_day(stack.clock.now())
    to_local(stack, 1, 1, 58)  # two minutes before the statement for `day` comes out
    stack.fault("subscriptions", "downtime", minutes=10)
    stack.advance(9 * MINUTE, step=3 * MINUTE)  # the scheduled statement pull runs and fails
    during = cells(stack, "revenue", day)
    assert during and {c.status for c in during} == {"unverified"}
    assert all("is not in yet" in c.reason for c in during)
    assert integration(stack, "subscriptions").state == "degraded"

    stack.advance(HOUR, step=10 * MINUTE)
    after = cells(stack, "revenue", day)
    assert {c.status for c in after} == {"verified"}
    assert integration(stack, "subscriptions").state == "ok"
    with stack.sim.sessions() as truth:
        total = truth.scalar(
            select(func.sum(TruthRevenue.gross_cents)).where(TruthRevenue.day == day)
        )
    assert sum(c.value or 0 for c in after) == total


def test_duplicate_webhooks_change_nothing(stack: Stack) -> None:
    stack.settle()
    without_post_pulls(stack)
    sale = next_sale(stack)
    stack.advance(sale.occurred_at - MINUTE - stack.clock.now(), step=30 * MINUTE)
    stack.fault("subscriptions", "duplicates", minutes=5)
    stack.advance(10 * MINUTE, step=MINUTE)
    with stack.ctx.sessions() as db:
        kept = db.scalar(
            select(func.count())
            .select_from(m.RevenueEvent)
            .where(m.RevenueEvent.event_id == sale.event_id)
        )
        seen = db.execute(
            text(
                "SELECT count(*), COALESCE(sum(duplicates), 0) FROM app.inbox "
                "WHERE payload::text LIKE :needle"
            ),
            {"needle": f"%{sale.event_id}%"},
        ).one()
    assert kept == 1
    assert seen[0] + seen[1] >= 2  # it arrived more than once, as new deliveries or repeats


def test_a_dropped_event_is_found_by_the_statement_asked_for_again_and_marked_restated(
    stack: Stack,
) -> None:
    stack.settle()
    without_post_pulls(stack)
    sale = next_sale(stack)
    stack.advance(sale.occurred_at - MINUTE - stack.clock.now(), step=30 * MINUTE)
    stack.fault("subscriptions", "drops", minutes=2)
    stack.advance(5 * MINUTE, step=MINUTE)
    with stack.ctx.sessions() as db:
        assert (
            db.scalar(select(m.RevenueEvent.id).where(m.RevenueEvent.event_id == sale.event_id))
            is None
        )

    to_local(stack, 1, 3, 0)  # the statement is in, the grace period is not over
    settling = cell_of(stack, sale)
    assert settling.status == "unverified" and "still settling" in settling.reason

    to_local(stack, 0, 4, 20, step=5 * MINUTE)  # past 4 AM: mismatch, break, repair, recheck
    repaired = cell_of(stack, sale)
    with stack.ctx.sessions() as db:
        found = db.scalars(select(m.ReconciliationBreak)).all()
    assert [(b.state, b.missing_ids, b.repair_attempts) for b in found] == [
        ("closed", [sale.event_id], 1)
    ]
    assert repaired.status == "verified" and repaired.restated_at is not None
    assert (repaired.value, repaired.count) == truth_for(stack, sale)


def test_an_event_the_vendor_lost_for_good_keeps_its_day_in_mismatch(stack: Stack) -> None:
    stack.settle()
    without_post_pulls(stack)
    sale = next_sale(stack)
    stack.advance(sale.occurred_at - MINUTE - stack.clock.now(), step=30 * MINUTE)
    stack.fault("subscriptions", "drops", minutes=2, params={"lose": True})
    stack.advance(5 * MINUTE, step=MINUTE)
    to_local(stack, 1, 6, 0)
    stuck = cell_of(stack, sale)
    with stack.ctx.sessions() as db:
        found = db.scalars(select(m.ReconciliationBreak)).one()
    assert stuck.status == "mismatch" and "1 missing" in stuck.reason
    assert (found.state, found.missing_ids) == ("failed", [sale.event_id])
    # What we show is flagged, and it is not the statement's number dressed up as ours.
    total, count = truth_for(stack, sale)
    assert (stuck.value, stuck.count) == (total - sale.gross_cents, count - 1)
    assert (stuck.control_value, stuck.control_count) == (total, count)
    # And a person is told: the break that could not be repaired has its alert.
    with stack.ctx.sessions() as db:
        alert = db.scalars(
            select(m.Alert)
            .join(m.AlertRule, m.AlertRule.id == m.Alert.rule_id)
            .where(m.AlertRule.key == "break_open", m.Alert.state != "resolved")
        ).one()
    assert alert.subject == f"break:{found.id}" and alert.detail["state"] == "failed"


def test_a_delivery_held_past_midnight_is_counted_in_the_day_it_happened(stack: Stack) -> None:
    stack.settle()
    without_post_pulls(stack)
    to_local(stack, 0, 21, 0, step=2 * HOUR)
    sale = next_sale(stack)
    assert sale.day == local_day(stack.clock.now())
    stack.advance(sale.occurred_at - MINUTE - stack.clock.now(), step=30 * MINUTE)
    stack.fault("subscriptions", "delay", minutes=2, params={"minutes": 240})
    to_local(stack, 1, 0, 30, step=30 * MINUTE)
    with stack.ctx.sessions() as db:
        assert (
            db.scalar(select(m.RevenueEvent.id).where(m.RevenueEvent.event_id == sale.event_id))
            is None
        )
    to_local(stack, 0, 4, 20, step=20 * MINUTE)
    with stack.ctx.sessions() as db:
        event = db.scalars(
            select(m.RevenueEvent).where(m.RevenueEvent.event_id == sale.event_id)
        ).one()
        breaks = db.scalar(select(func.count()).select_from(m.ReconciliationBreak))
    arrived = cell_of(stack, sale)
    assert event.day == sale.day and local_day(event.received_at) == sale.day + timedelta(days=1)
    assert arrived.status == "verified" and (arrived.value, arrived.count) == truth_for(stack, sale)
    assert breaks == 0 and arrived.restated_at is None  # it made it inside the grace period


def test_a_late_statement_keeps_the_day_unverified_and_says_it_is_late(stack: Stack) -> None:
    stack.settle()
    without_post_pulls(stack)
    day = local_day(stack.clock.now())
    to_local(stack, 0, 12, 0)  # yesterday's statement is out, so the next one is for `day`
    stack.fault("subscriptions", "late_statement", minutes=1, params={"hours": 4})
    to_local(stack, 1, 4, 30)
    waiting = cells(stack, "revenue", day)
    assert {c.status for c in waiting} == {"unverified"}
    assert all("is late. It was due by 4 AM." in c.reason for c in waiting)
    to_local(stack, 0, 6, 45, step=15 * MINUTE)
    assert {c.status for c in cells(stack, "revenue", day)} == {"verified"}


def test_dropped_clicks_are_replayed_once_the_link_service_count_disagrees(stack: Stack) -> None:
    stack.settle()
    without_post_pulls(stack)
    day = local_day(stack.clock.now())
    with stack.sim.sessions() as db:
        click = db.scalars(
            select(TruthClick)
            .where(TruthClick.occurred_at > stack.clock.now() + MINUTE)
            .order_by(TruthClick.occurred_at)
            .limit(1)
        ).one()
        expected = db.scalar(
            select(func.count())
            .select_from(TruthClick)
            .where(TruthClick.link_ref == click.link_ref, TruthClick.day == day)
        )
    stack.advance(click.occurred_at - MINUTE - stack.clock.now(), step=30 * MINUTE)
    stack.fault("links", "drops", minutes=2)
    to_local(stack, 1, 4, 20)

    with stack.ctx.sessions() as db:
        account = db.scalar(select(m.Account.id).where(m.Account.ref == click.link_ref))
        cell = db.scalars(
            select(m.FigureCell).where(
                m.FigureCell.kind == "clicks",
                m.FigureCell.account_id == account,
                m.FigureCell.day == day,
            )
        ).one()
        found = db.scalars(
            select(m.ReconciliationBreak).where(m.ReconciliationBreak.kind == "clicks")
        ).all()
    assert (cell.status, cell.value) == ("verified", expected)
    assert found and {b.state for b in found} == {"closed"}
    assert found[0].amount_diffs[0]["theirs"] > found[0].amount_diffs[0]["ours"]


def test_a_snapshot_goes_stale_when_the_daily_pull_stops(stack: Stack) -> None:
    stack.settle()
    without_post_pulls(stack)
    day = local_day(stack.clock.now())
    to_local(
        stack, 1, 7, 0
    )  # the morning pull has brought in `day`, pulled six hours after it closed
    fresh = cells(stack, "social", day)
    assert fresh and {c.status for c in fresh} == {"verified"}
    assert "may still adjust" in fresh[0].reason
    for platform in PLATFORMS:
        stack.set_schedule(f"metrics.{platform}", enabled=False)

    to_local(stack, 1, 10, 0, step=3 * HOUR)  # 27 hours later and nothing has refreshed it
    stale = cells(stack, "social", day)
    final = cells(stack, "social", day - timedelta(days=2))
    assert {c.status for c in stale} == {"stale"} and "Last pulled" in stale[0].reason
    assert {c.status for c in final} == {"verified"}  # a day past its settling time stays final
    assert stale[0].value == fresh[0].value  # the number is still shown, with its warning

    for platform in PLATFORMS:
        stack.set_schedule(f"metrics.{platform}", enabled=True)
    to_local(stack, 1, 7, 0)
    assert {c.status for c in cells(stack, "social", day)} == {"verified"}


def test_the_statement_job_refuses_a_file_that_is_cut_off(
    stack: Stack, monkeypatch: pytest.MonkeyPatch
) -> None:
    def cut_off(*args: Any, **kwargs: Any) -> str:
        whole = build_statement(*args, **kwargs).split("\n")
        return "\n".join(whole[: len(whole) // 2])

    monkeypatch.setattr("callboard.upstream.app.build_statement", cut_off)
    today = local_day(stack.clock.now())
    only(stack, "pull_statement", "subscriptions")
    stack.worker.drain()
    with stack.ctx.sessions() as db:
        assert db.scalar(select(func.count()).select_from(m.Statement)) == 0
    assert last_run(stack).status == "failed" and "StatementCorrupt" in (
        last_run(stack).error or ""
    )
    assert cells(stack, "revenue", today - timedelta(days=1)) == []
