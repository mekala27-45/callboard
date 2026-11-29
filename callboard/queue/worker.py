"""Runs jobs. One job at a time per worker, every run recorded, nothing lost when a worker dies."""

from __future__ import annotations

import argparse
import logging
import random
import signal
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from callboard.context import Context, build_context
from callboard.db import models as m
from callboard.domain.terms import JobStatus, RunStatus
from callboard.log import configure_logging, correlation_id, event
from callboard.queue import jobs
from callboard.queue.jobs import Claimed
from callboard.settings import load_settings

logger = logging.getLogger("callboard.queue")

LEASE = timedelta(minutes=2)
IDLE_SECONDS = 1.0
SCHEDULER_SECONDS = 5.0
WORKER_THREADS = 3


# What a run row says from the moment the work starts until it ends. If the process dies in
# between, this is what stays, and it is then true.
UNFINISHED = "The run did not finish."


class RetryLater(Exception):
    """Not a failure. The vendor asked us to wait. The job goes back and keeps its attempts."""

    def __init__(self, delay: timedelta, reason: str) -> None:
        super().__init__(reason)
        self.delay = delay
        self.reason = reason


class GiveUp(Exception):
    """A failure that another attempt will not fix. The run is recorded as failed and the job
    ends, so the same error is not retried five times."""


def readable(error: str | None) -> str | None:
    """A stored error as a page shows it. A job that gave up left a sentence of ours, and
    the name of its kind in front of it tells a reader nothing. Any other error keeps its
    name, because the kind of an unexpected error is the first thing to know about it."""
    prefix = f"{GiveUp.__name__}: "
    return error[len(prefix) :] if error and error.startswith(prefix) else error


@dataclass
class Run:
    """What a handler gets: the context, a session, the job and a place to count its work."""

    ctx: Context
    db: Session
    job: Claimed
    worker: str
    rows_read: int = 0
    rows_written: int = 0
    run_id: int | None = None
    lease: timedelta = LEASE
    renewed_at: datetime | None = None

    def now(self) -> datetime:
        return self.ctx.clock.now()

    def heartbeat(self) -> None:
        """Call between pages of long work. Renews the lease once a third of it has gone by,
        and raises when another worker has taken the job over."""
        now = self.now()
        if self.renewed_at is None:
            self.renewed_at = now
        if now - self.renewed_at < self.lease / 3:
            return
        with self.ctx.sessions.begin() as side:
            held = jobs.renew(side, self.job.id, worker=self.worker, now=now, lease=self.lease)
        if not held:
            raise GiveUp("The lease was lost to another worker.")
        self.renewed_at = now


Handler = Callable[[Run], None]
HANDLERS: dict[str, Handler] = {}


def handler(job_type: str) -> Callable[[Handler], Handler]:
    def register(function: Handler) -> Handler:
        HANDLERS[job_type] = function
        return function

    return register


class Worker:
    def __init__(
        self,
        ctx: Context,
        *,
        name: str = "worker-1",
        lease: timedelta = LEASE,
        rng: random.Random | None = None,
    ) -> None:
        self.ctx = ctx
        self.name = name
        self.lease = lease
        self.rng = rng or random.Random()

    def run_one(self) -> bool:
        with self.ctx.sessions.begin() as db:
            job = jobs.claim(db, now=self.ctx.clock.now(), worker=self.name, lease=self.lease)
        if job is None:
            return False
        self._execute(job)
        return True

    def drain(self, limit: int = 100_000) -> int:
        """Run until nothing is due. Tests and the property harness use this."""
        done = 0
        while done < limit and self.run_one():
            done += 1
        return done

    def _execute(self, job: Claimed) -> None:
        token = correlation_id.set(job.correlation_id)
        started = self.ctx.clock.now()
        status: RunStatus = RunStatus.OK
        error: str | None = None
        retry_at: datetime | None = None
        final = False
        with self.ctx.sessions() as db:
            run = Run(ctx=self.ctx, db=db, job=job, worker=self.name, lease=self.lease)
            run.run_id = self._open_run(job, started)
            try:
                function = HANDLERS.get(job.type)
                if function is None:
                    raise GiveUp(f"No handler is registered for {job.type}.")
                function(run)
                db.commit()
            except RetryLater as wait:
                db.rollback()
                status, error = RunStatus.DEFERRED, wait.reason
                retry_at = self.ctx.clock.now() + wait.delay
            except Exception as exc:
                db.rollback()
                final = isinstance(exc, GiveUp)
                # The first word of a stored error is always the name of its kind. The
                # evidence the model is given reads the kind from there, and so does a
                # person who searches the run log. What people see on a page is another
                # matter: `readable` below takes the name off a sentence of ours.
                status, error = RunStatus.FAILED, f"{type(exc).__name__}: {exc}"[:500]
        ended = self.ctx.clock.now()
        with self.ctx.sessions.begin() as db:
            outcome = JobStatus.DONE
            if status is RunStatus.OK:
                jobs.complete(db, job, now=ended)
            elif status is RunStatus.DEFERRED and retry_at is not None:
                jobs.defer(db, job, until=retry_at, reason=error or "")
                outcome = JobStatus.QUEUED
            elif final:
                jobs.complete(db, job, now=ended, note=error)
            else:
                outcome = jobs.fail(db, job, error=error or "", now=ended, jitter=self.rng.random())
            record = db.get(m.JobRun, run.run_id)
            if record is not None:
                record.ended_at = ended
                record.rows_read = run.rows_read
                record.rows_written = run.rows_written
                record.status = status
                record.error = error
        event(
            logger,
            "job.run",
            logging.INFO if status is not RunStatus.FAILED else logging.WARNING,
            job_id=job.id,
            job_type=job.type,
            attempt=job.attempts,
            status=status.value,
            outcome=outcome.value,
            rows_read=run.rows_read,
            rows_written=run.rows_written,
            duration_ms=round((ended - started).total_seconds() * 1000),
        )
        correlation_id.reset(token)

    def _open_run(self, job: Claimed, started: datetime) -> int:
        """The run row exists before the work starts, so rows the work writes can point at it."""
        with self.ctx.sessions.begin() as db:
            record = m.JobRun(
                job_id=job.id,
                job_type=job.type,
                integration=job.integration,
                attempt=job.attempts,
                started_at=started,
                ended_at=started,
                status=RunStatus.FAILED,
                error=UNFINISHED,
                correlation_id=job.correlation_id,
            )
            db.add(record)
            db.flush()
            return record.id


def main(argv: list[str] | None = None) -> int:
    """The worker process: a few job threads and one scheduler thread.

    With --drain it runs what is queued and due, then exits. That is for a one off catch up
    and for checks that need the real process without a long running one.
    """
    from callboard import tasks  # noqa: F401  registers every handler
    from callboard.queue.scheduler import tick

    parser = argparse.ArgumentParser(prog="python -m callboard.queue")
    parser.add_argument("--drain", action="store_true", help="run what is due, then exit")
    options = parser.parse_args(argv)

    configure_logging()
    ctx = build_context(load_settings(), pool_size=WORKER_THREADS, max_overflow=2)
    if options.drain:
        ran = Worker(ctx, name="drain").drain()
        event(logger, "worker.drained", jobs=ran)
        ctx.upstream.close()
        ctx.engine.dispose()
        return 0

    stop = threading.Event()
    for name in (signal.SIGTERM, signal.SIGINT):
        signal.signal(name, lambda *_: stop.set())

    def work(number: int) -> None:
        worker = Worker(ctx, name=f"worker-{number}")
        while not stop.is_set():
            try:
                busy = worker.run_one()
            except Exception as exc:
                event(logger, "worker.loop_failed", logging.ERROR, error=type(exc).__name__)
                busy = False
            if not busy:
                stop.wait(IDLE_SECONDS)

    def schedule() -> None:
        while not stop.is_set():
            try:
                tick(ctx)
            except Exception as exc:
                event(logger, "scheduler.tick_failed", logging.ERROR, error=type(exc).__name__)
            stop.wait(SCHEDULER_SECONDS)

    threads = [threading.Thread(target=work, args=(n,), daemon=True) for n in range(WORKER_THREADS)]
    threads.append(threading.Thread(target=schedule, daemon=True))
    for thread in threads:
        thread.start()
    event(logger, "worker.started", threads=len(threads))
    stop.wait()
    for thread in threads:
        thread.join(timeout=10)
    event(logger, "worker.stopped")
    return 0
