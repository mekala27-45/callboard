"""The real processes, started the way the container starts them.

Everything else in the suite drives the worker as an object. These tests start it as a
program, because a program can break in ways an object cannot.
"""

from __future__ import annotations

import os
import subprocess
import sys

import pytest
from sqlalchemy import select

from callboard.context import Context
from callboard.db import models as m
from callboard.queue import jobs
from callboard.supervisor import commands, listening

pytestmark = pytest.mark.integration


def process_environment(ctx: Context) -> dict[str, str]:
    settings = ctx.settings
    return {
        **os.environ,
        "DATABASE_URL": settings.database_url.replace("postgresql+psycopg://", "postgresql://"),
        "SECRET_KEY": settings.secret_key,
        "WEBHOOK_SECRET": settings.webhook_secret,
        "MACHINE_TOKEN": settings.machine_token,
    }


def test_the_worker_program_finds_its_handlers_and_runs_a_job(ctx: Context) -> None:
    """Started with -m, worker.py used to be loaded twice. The handlers registered in one copy
    and the loop ran in the other, so every job on a fresh deploy failed with no handler."""
    with ctx.sessions.begin() as db:
        job_id = jobs.enqueue(db, type="evaluate_alerts", now=ctx.clock.now())
    result = subprocess.run(
        [*commands()["worker"], "--drain"],
        env=process_environment(ctx),
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )
    assert result.returncode == 0, result.stderr[-2000:]
    with ctx.sessions() as db:
        run = db.scalars(select(m.JobRun).where(m.JobRun.job_id == job_id)).one()
        assert (run.status, run.error) == ("ok", None)
        assert db.get_one(m.Job, job_id).status == "done"


def test_every_supervised_process_is_started_as_a_package_not_as_a_script() -> None:
    every = commands()
    assert every == {
        "web": [sys.executable, "-m", "callboard.web"],
        "worker": [sys.executable, "-m", "callboard.queue"],
        "emitter": [sys.executable, "-m", "callboard.upstream"],
    }


def test_the_supervisor_can_tell_a_listening_port_from_a_closed_one() -> None:
    import socket

    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        port = server.getsockname()[1]
        assert listening(port) is True
    assert listening(port) is False


def test_the_supervisor_stays_small_by_importing_nothing_heavy() -> None:
    """It only starts and watches the others. Loading the database and web libraries there
    cost 80 MB of a 512 MB instance before this was noticed."""
    probe = (
        "import sys, callboard.supervisor; "
        "heavy = [m for m in ('sqlalchemy', 'fastapi', 'pydantic', 'httpx2', 'alembic') "
        "if m in sys.modules]; print(','.join(heavy))"
    )
    result = subprocess.run(
        [sys.executable, "-c", probe], capture_output=True, text=True, timeout=60, check=True
    )
    assert result.stdout.strip() == ""
