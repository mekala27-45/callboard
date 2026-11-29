"""What the browser job hands in: a statement it downloaded from the portal, and its report.

Both routes carry the machine token. The file is checked here a second time, whatever the job
says it checked: a statement whose trailer does not match its lines is refused, and nothing
of it is kept.
"""

from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select

from callboard.db import models as m
from callboard.db.state import set_state
from callboard.ingest.payloads import UnknownShape
from callboard.ingest.statement import StatementCorrupt, parse_statement
from callboard.ops import audit
from callboard.queue import jobs
from callboard.settings import AGENCY_TZ
from callboard.web.deps import Ctx, Db, machine
from callboard.web.errors import invalid
from callboard.web.routes.systems import Done

router = APIRouter(prefix="/api", tags=["statement job"], dependencies=[Depends(machine)])
STATE_KEY = "statement_job"


class Upload(BaseModel):
    day: date
    body: str = Field(max_length=5_000_000)


class Report(BaseModel):
    ok: bool
    # Where the job was when it ended: sign in, find the statement, download, check, upload.
    step: str = Field(max_length=60)
    detail: str = Field(default="", max_length=400)
    day: date | None = None
    rows: int | None = None


@router.post("/ops/statement", response_model=Done)
def upload_statement(upload: Upload, ctx: Ctx, db: Db) -> Done:
    try:
        parsed = parse_statement(upload.body, expected_day=upload.day, expected_tz=AGENCY_TZ)
    except StatementCorrupt as corrupt:
        raise invalid({"body": str(corrupt)}) from None
    except UnknownShape as unknown:
        raise invalid({"body": unknown.problem}) from None
    held = db.scalar(
        select(m.Statement.checksum).where(m.Statement.day == upload.day, m.Statement.current)
    )
    if held == parsed.checksum:
        return Done(ok=True, message="The pipeline already holds this statement.")
    now = ctx.clock.now()
    jobs.enqueue(
        db,
        type="store_uploaded_statement",
        now=now,
        payload={"day": upload.day.isoformat(), "body": upload.body},
        dedupe_key=f"statement_upload:{upload.day}",
        integration="subscriptions",
    )
    audit.record(
        db,
        now=now,
        actor_id=None,
        actor_kind="machine",
        action="statement.upload",
        entity="statement",
        entity_id=upload.day.isoformat(),
        after={"rows": len(parsed.lines), "checksum": parsed.checksum},
    )
    db.commit()
    return Done(
        ok=True, message=f"The statement of {upload.day} is queued, {len(parsed.lines)} rows."
    )


@router.post("/ops/statement-job", response_model=Done)
def report_statement_job(report: Report, ctx: Ctx, db: Db) -> Done:
    now = ctx.clock.now()
    set_state(
        db,
        STATE_KEY,
        {
            "at": now.isoformat(),
            "ok": report.ok,
            "step": report.step,
            "detail": report.detail,
            "day": report.day.isoformat() if report.day else None,
            "rows": report.rows,
        },
        now,
    )
    db.commit()
    return Done(ok=True, message="Recorded.")
