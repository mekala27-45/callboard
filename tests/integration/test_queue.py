from __future__ import annotations

import random
import threading
import time
from datetime import timedelta

import pytest
from sqlalchemy import func, select

from callboard.clock import FakeClock
from callboard.context import Context
from callboard.db import models as m
from callboard.queue import jobs, scheduler
from callboard.queue.worker import HANDLERS, GiveUp, RetryLater, Run, Worker

pytestmark = pytest.mark.integration


def add(ctx: Context, **more: object) -> int | None:
    with ctx.sessions.begin() as db:
        return jobs.enqueue(db, type="test_job", now=ctx.clock.now(), **more)  # type: ignore[arg-type]


def job(ctx: Context, job_id: int | None) -> m.Job:
    with ctx.sessions() as db:
        found = db.get(m.Job, job_id)
        assert found is not None
        return found


def runs(ctx: Context) -> list[m.JobRun]:
    with ctx.sessions() as db:
        return list(db.scalars(select(m.JobRun).order_by(m.JobRun.id)))


def test_two_workers_and_one_job_give_one_run(
    ctx: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    ran: list[int] = []

    def slow(run: Run) -> None:
        ran.append(run.job.id)
        time.sleep(0.2)  # hold the job long enough for the other worker to look

    monkeypatch.setitem(HANDLERS, "test_job", slow)
    add(ctx)
    start = threading.Barrier(2)

    def work(name: str) -> None:
        start.wait()
        Worker(ctx, name=name).run_one()

    threads = [threading.Thread(target=work, args=(f"w{n}",)) for n in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert len(ran) == 1
    assert [r.status for r in runs(ctx)] == ["ok"]


def test_a_lease_that_expires_is_taken_over(
    ctx: Context, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    done: list[str] = []
    monkeypatch.setitem(HANDLERS, "test_job", lambda run: done.append(run.worker))
    job_id = add(ctx)
    with ctx.sessions.begin() as db:
        stuck = jobs.claim(db, now=clock.now(), worker="gone", lease=timedelta(minutes=2))
    assert stuck is not None and not Worker(ctx, name="other").run_one()  # still leased

    clock.advance(timedelta(minutes=2, seconds=1))
    assert Worker(ctx, name="other").run_one()
    assert done == ["other"]
    assert (job(ctx, job_id).status, job(ctx, job_id).attempts) == ("done", 2)
    with ctx.sessions.begin() as db:  # the worker that went away can no longer renew
        assert not jobs.renew(
            db, stuck.id, worker="gone", now=clock.now(), lease=timedelta(minutes=2)
        )


def test_a_failing_job_backs_off_then_dies_and_a_person_can_replay_it(
    ctx: Context, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(_run: Run) -> None:
        raise RuntimeError("the vendor is on fire")

    monkeypatch.setitem(HANDLERS, "test_job", broken)
    job_id = add(ctx, max_attempts=3)
    worker = Worker(ctx, rng=random.Random(1))
    waits = []
    for _ in range(3):
        before = clock.now()
        assert worker.drain() == 1
        waits.append(job(ctx, job_id).run_after - before)
        clock.advance(timedelta(minutes=11))
    assert timedelta(seconds=15) <= waits[0] < waits[1]
    final = job(ctx, job_id)
    assert (final.status, final.attempts) == ("dead", 3)
    assert "the vendor is on fire" in (final.last_error or "")
    assert [r.status for r in runs(ctx)] == ["failed"] * 3
    assert worker.drain() == 0  # a dead job stays where a person can see it

    monkeypatch.setitem(HANDLERS, "test_job", lambda _run: None)
    with ctx.sessions.begin() as db:
        assert jobs.replay(db, final.id, now=clock.now())
    assert worker.drain() == 1 and job(ctx, job_id).status == "done"


def test_being_asked_to_wait_does_not_use_up_an_attempt(
    ctx: Context, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[int] = []

    def polite(_run: Run) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RetryLater(timedelta(seconds=40), "the vendor asked us to wait")

    monkeypatch.setitem(HANDLERS, "test_job", polite)
    job_id = add(ctx)
    worker = Worker(ctx)
    asked = clock.now()
    worker.drain()
    waiting = job(ctx, job_id)
    assert (waiting.status, waiting.attempts) == ("queued", 0)
    assert waiting.run_after == asked + timedelta(seconds=40)
    clock.advance(timedelta(seconds=39))
    assert worker.drain() == 0
    clock.advance(timedelta(seconds=1))
    assert worker.drain() == 1
    assert (job(ctx, job_id).status, job(ctx, job_id).attempts) == ("done", 1)
    assert [r.status for r in runs(ctx)] == ["deferred", "ok"]


def test_giving_up_and_a_missing_handler_end_the_job_without_retries(
    ctx: Context, monkeypatch: pytest.MonkeyPatch
) -> None:
    def hopeless(_run: Run) -> None:
        raise GiveUp("instagram needs to be reconnected")

    monkeypatch.setitem(HANDLERS, "test_job", hopeless)
    first = add(ctx)
    with ctx.sessions.begin() as db:
        second = jobs.enqueue(db, type="nobody_handles_this", now=ctx.clock.now())
    assert Worker(ctx).drain() == 2
    assert job(ctx, first).status == "done" and "reconnected" in (job(ctx, first).last_error or "")
    assert job(ctx, second).status == "done"
    assert [r.status for r in runs(ctx)] == ["failed", "failed"]
    # The first word of a stored error is the name of its kind, also for a job that gave up.
    assert sorted(r.error or "" for r in runs(ctx)) == [
        "GiveUp: No handler is registered for nobody_handles_this.",
        "GiveUp: instagram needs to be reconnected",
    ]


def test_one_waiting_job_per_key_and_a_request_during_a_run_queues_one_more(
    ctx: Context, clock: FakeClock
) -> None:
    assert add(ctx, dedupe_key="reconcile:day") is not None
    assert add(ctx, dedupe_key="reconcile:day") is None
    with ctx.sessions.begin() as db:
        running = jobs.claim(db, now=clock.now(), worker="w", lease=timedelta(minutes=2))
    assert running is not None
    # A request that arrives while the job runs must not be lost: it may have read old data.
    assert add(ctx, dedupe_key="reconcile:day") is not None
    assert add(ctx, dedupe_key="reconcile:day") is None
    # The running job fails and wants to go back. A newer one is already waiting, so it steps aside.
    with ctx.sessions.begin() as db:
        jobs.fail(db, running, error="boom", now=clock.now(), jitter=0.0)
    with ctx.sessions() as db:
        waiting = db.scalar(select(func.count()).select_from(m.Job).where(m.Job.status == "queued"))
    assert waiting == 1 and "Superseded" in (job(ctx, running.id).last_error or "")


def test_the_run_log_records_what_the_job_did(
    ctx: Context, clock: FakeClock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def counting(run: Run) -> None:
        run.rows_read, run.rows_written = 12, 9
        clock.advance(timedelta(seconds=3))

    monkeypatch.setitem(HANDLERS, "test_job", counting)
    job_id = add(ctx, integration="instagram")
    Worker(ctx).drain()
    (record,) = runs(ctx)
    assert (record.rows_read, record.rows_written, record.status) == (12, 9, "ok")
    assert record.ended_at - record.started_at == timedelta(seconds=3)
    assert record.integration == "instagram"
    assert record.correlation_id == job(ctx, job_id).correlation_id


def test_a_missed_schedule_runs_once_not_once_per_missed_tick(
    agency: Context, clock: FakeClock
) -> None:
    assert scheduler.tick(agency) == 0  # nothing is due at the moment of seeding
    clock.advance(timedelta(hours=3))  # three hours with no scheduler, about 180 missed minutes
    due = scheduler.tick(agency)
    with agency.sessions() as db:
        queued = db.execute(select(m.Job.type, func.count()).group_by(m.Job.type)).all()
        schedules = db.scalars(select(m.Schedule)).all()
    assert due == sum(count for _type, count in queued) == 11
    assert dict(queued) == {
        "pull_posts": 5,
        "pull_statement": 1,
        "pull_link_summary": 1,
        "sweep_figures": 1,
        "evaluate_alerts": 1,
        "sync_sheet": 1,
        "check_sheet": 1,
    }
    assert all(s.next_run_at > clock.now() for s in schedules)
    assert scheduler.tick(agency) == 0

    clock.advance(timedelta(minutes=1))
    scheduler.tick(agency)  # the earlier alerts job is still waiting, so no second one piles up
    with agency.sessions() as db:
        alerts = db.scalar(
            select(func.count()).select_from(m.Job).where(m.Job.type == "evaluate_alerts")
        )
        tick = db.get(m.SystemState, "scheduler_tick")
    assert alerts == 1
    assert tick is not None and tick.value["at"] == clock.now().isoformat()
