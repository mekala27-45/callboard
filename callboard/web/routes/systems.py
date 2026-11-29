"""The Systems page, alerts and their runbooks, and the actions a person can take."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Response
from pydantic import AfterValidator, BaseModel, Field
from sqlalchemy import func, select, text

from callboard import __version__
from callboard.db import models as m
from callboard.domain.permissions import Action
from callboard.domain.terms import proper
from callboard.ingest.vendor import NeedsReconnect, Vendor, VendorThrottled, VendorUnavailable
from callboard.ops import audit
from callboard.queue import jobs
from callboard.queue.scheduler import enqueue_schedule
from callboard.queue.worker import readable
from callboard.trust import breaks
from callboard.web.deps import Ctx, Db, Viewer, machine, require
from callboard.web.errors import conflict, not_found

router = APIRouter(prefix="/api", tags=["systems"])
public = APIRouter(tags=["health"])
RUNBOOKS = Path(__file__).resolve().parents[3] / "docs" / "runbooks"
WEEK = timedelta(days=7)


class IntegrationOut(BaseModel):
    kind: str
    state: str
    next_action: str
    connected_at: datetime
    last_success_at: datetime | None
    last_attempt_at: datetime | None
    last_error: str | None
    consecutive_failures: int
    throttled_until: datetime | None
    token_expires_at: datetime | None
    credential_expires_at: datetime | None
    owner: str
    backup: str


class ScheduleOut(BaseModel):
    name: str
    job_type: str
    integration: str | None
    cron: str
    timezone: str
    enabled: bool
    next_run_at: datetime
    last_enqueued_at: datetime | None
    last_run_at: datetime | None
    last_run_status: str | None
    window_minutes: int
    owner: str
    backup: str
    runbook: str


class QueueOut(BaseModel):
    queued: int
    running: int
    dead: int
    oldest_due_seconds: int | None


class DeadLetterOut(BaseModel):
    id: int
    kind: str
    source: str
    reference: str
    reason: str
    created_at: datetime
    replayed_at: datetime | None


class RunOut(BaseModel):
    id: int
    job_id: int | None
    job_type: str
    integration: str | None
    attempt: int
    started_at: datetime
    ended_at: datetime
    rows_read: int
    rows_written: int
    status: str
    # Stored with the name of its kind in front. A page shows the sentence, see `readable`.
    error: Annotated[str | None, AfterValidator(readable)]
    correlation_id: str


class RegistryRow(BaseModel):
    key: str
    name: str
    description: str
    severity: str
    owner: str
    backup: str
    runbook: str


class Uptime(BaseModel):
    checks: int
    passed: int
    percent: float | None
    last_check_at: datetime | None
    last_ok: bool | None


class InboxStats(BaseModel):
    received: int
    duplicates: int
    refused: int


class Systems(BaseModel):
    as_of: datetime
    version: str
    commit: str
    integrations: list[IntegrationOut]
    schedules: list[ScheduleOut]
    queue: QueueOut
    dead_letters: list[DeadLetterOut]
    dead_jobs: list[RunOut]
    runs: list[RunOut]
    registry: list[RegistryRow]
    uptime: Uptime
    inbox_24h: dict[str, InboxStats]


class AlertOut(BaseModel):
    id: int
    rule: str
    title: str
    severity: str
    state: str
    subject: str
    detail: dict[str, Any]
    opened_at: datetime
    acknowledged_at: datetime | None
    acknowledged_by: str | None
    resolved_at: datetime | None
    resolved_by: str | None
    owner: str
    backup: str
    runbook: str
    seconds_to_acknowledge: int | None
    seconds_to_resolve: int | None


class Runbook(BaseModel):
    key: str
    title: str
    markdown: str


class AuditOut(BaseModel):
    id: int
    at: datetime
    actor: str
    action: str
    entity: str
    entity_id: str
    before: dict[str, Any] | None
    after: dict[str, Any] | None


class Done(BaseModel):
    ok: bool
    message: str


class MonitorReport(BaseModel):
    ok: bool
    source: str = Field(max_length=60)
    commit: str | None = Field(default=None, max_length=64)
    checks: list[dict[str, Any]] = Field(max_length=30)


class Ready(BaseModel):
    ready: bool
    database: bool
    scheduler_seconds: int | None
    queue_lag_seconds: int | None


class PublicStatus(BaseModel):
    version: str
    commit: str
    uptime_7d_percent: float | None
    monitor_checks_7d: int
    open_alerts: int


def _names(db: Db) -> dict[int, str]:
    return dict(db.execute(select(m.Person.id, m.Person.name)).all())


def _next_action(row: m.Integration, now: datetime) -> str:
    if row.state == "needs_reconnect":
        return "Reconnect it. Pulls have stopped until someone does."
    if row.state == "paused":
        return "Paused by a person. Resume it when ready."
    if row.throttled_until and row.throttled_until > now:
        return "Nothing. The vendor asked us to wait and we are waiting."
    if row.state == "degraded":
        return "Watch it. The last attempt failed and it will try again by itself."
    if row.last_success_at is None:
        return "Nothing. The first pull has not finished yet."
    return "Nothing to do."


def _uptime(db: Db, now: datetime) -> Uptime:
    total, passed, last_at = db.execute(
        select(
            func.count(),
            func.count().filter(m.MonitorCheck.ok),
            func.max(m.MonitorCheck.at),
        ).where(m.MonitorCheck.at > now - WEEK)
    ).one()
    last = db.scalars(select(m.MonitorCheck).order_by(m.MonitorCheck.at.desc()).limit(1)).first()
    return Uptime(
        checks=total,
        passed=passed,
        percent=round(100 * passed / total, 2) if total else None,
        last_check_at=last_at,
        last_ok=last.ok if last else None,
    )


def _run(row: m.JobRun, in_flight: set[int]) -> RunOut:
    """A run that is still going on says so. Its row is opened as failed, see the worker."""
    out = RunOut.model_validate(row, from_attributes=True)
    if row.id in in_flight:
        return out.model_copy(update={"status": "running", "error": None})
    return out


@router.get("/systems", response_model=Systems)
def systems(
    ctx: Ctx, db: Db, _viewer: Annotated[Viewer, Depends(require(Action.VIEW_SYSTEMS))]
) -> Systems:
    now = ctx.clock.now()
    names = _names(db)
    last_runs = {
        row.schedule: row
        for row in db.execute(
            text(
                """
                SELECT DISTINCT ON (j.payload ->> 'schedule')
                    j.payload ->> 'schedule' AS schedule, r.ended_at, r.status
                FROM app.job_runs r JOIN app.jobs j ON j.id = r.job_id
                WHERE j.payload ? 'schedule'
                ORDER BY j.payload ->> 'schedule', r.id DESC
                """
            )
        )
    }
    queue = db.execute(
        text(
            """
            SELECT count(*) FILTER (WHERE status = 'queued') AS queued,
                   count(*) FILTER (WHERE status = 'running') AS running,
                   count(*) FILTER (WHERE status = 'dead') AS dead,
                   min(run_after) FILTER (WHERE status = 'queued' AND run_after <= :now) AS oldest
            FROM app.jobs
            """
        ),
        {"now": now},
    ).one()
    inbox = db.execute(
        text(
            """
            SELECT source,
                   count(*) FILTER (WHERE signature_ok) AS received,
                   COALESCE(sum(duplicates), 0) AS duplicates,
                   count(*) FILTER (WHERE NOT signature_ok) AS refused
            FROM app.inbox WHERE received_at > :since GROUP BY source
            """
        ),
        {"since": now - timedelta(hours=24)},
    ).all()
    in_flight = jobs.runs_in_flight(db, now)
    dead_jobs = db.execute(
        text(
            """
            SELECT DISTINCT ON (j.id) r.* FROM app.jobs j JOIN app.job_runs r ON r.job_id = j.id
            WHERE j.status = 'dead' ORDER BY j.id, r.id DESC
            """
        )
    ).all()
    return Systems(
        as_of=now,
        version=__version__,
        commit=ctx.settings.commit,
        integrations=[
            IntegrationOut(
                kind=row.kind,
                state=row.state,
                next_action=_next_action(row, now),
                connected_at=row.connected_at,
                last_success_at=row.last_success_at,
                last_attempt_at=row.last_attempt_at,
                last_error=row.last_error,
                consecutive_failures=row.consecutive_failures,
                throttled_until=row.throttled_until,
                token_expires_at=row.token_expires_at,
                credential_expires_at=row.credential_expires_at,
                owner=names[row.owner_id],
                backup=names[row.backup_owner_id],
            )
            for row in db.scalars(select(m.Integration).order_by(m.Integration.id))
        ],
        schedules=[
            ScheduleOut(
                name=row.name,
                job_type=row.job_type,
                integration=row.integration,
                cron=row.cron,
                timezone=row.timezone,
                enabled=row.enabled,
                next_run_at=row.next_run_at,
                last_enqueued_at=row.last_enqueued_at,
                last_run_at=last_runs[row.name].ended_at if row.name in last_runs else None,
                last_run_status=last_runs[row.name].status if row.name in last_runs else None,
                window_minutes=row.window_minutes,
                owner=names[row.owner_id],
                backup=names[row.backup_owner_id],
                runbook=row.runbook,
            )
            for row in db.scalars(select(m.Schedule).order_by(m.Schedule.name))
        ],
        queue=QueueOut(
            queued=queue.queued,
            running=queue.running,
            dead=queue.dead,
            oldest_due_seconds=int((now - queue.oldest).total_seconds()) if queue.oldest else None,
        ),
        dead_letters=[
            DeadLetterOut.model_validate(row, from_attributes=True)
            for row in db.scalars(
                select(m.DeadLetter)
                .where(m.DeadLetter.resolved_at.is_(None))
                .order_by(m.DeadLetter.created_at.desc())
                .limit(50)
            )
        ],
        dead_jobs=[RunOut.model_validate(row, from_attributes=True) for row in dead_jobs],
        runs=[
            _run(row, in_flight)
            for row in db.scalars(select(m.JobRun).order_by(m.JobRun.id.desc()).limit(40))
        ],
        registry=[
            RegistryRow(
                key=rule.key,
                name=rule.name,
                description=rule.description,
                severity=rule.severity,
                owner=names[rule.owner_id],
                backup=names[rule.backup_owner_id],
                runbook=rule.runbook,
            )
            for rule in db.scalars(select(m.AlertRule).order_by(m.AlertRule.id))
        ],
        uptime=_uptime(db, now),
        inbox_24h={
            row.source: InboxStats(
                received=row.received, duplicates=row.duplicates, refused=row.refused
            )
            for row in inbox
        },
    )


@router.get("/systems/runs", response_model=list[RunOut])
def runs(
    ctx: Ctx,
    db: Db,
    _viewer: Annotated[Viewer, Depends(require(Action.VIEW_SYSTEMS))],
    job_type: str | None = None,
    status: str | None = None,
    limit: Annotated[int, Field(ge=1, le=200)] = 100,
) -> list[RunOut]:
    query = select(m.JobRun).order_by(m.JobRun.id.desc()).limit(limit)
    if job_type:
        query = query.where(m.JobRun.job_type == job_type)
    if status:
        # A run in flight is stored as failed until it ends, so it is read with the failed
        # ones and then shown under its own word.
        query = query.where(m.JobRun.status == ("failed" if status == "running" else status))
    in_flight = jobs.runs_in_flight(db, ctx.clock.now())
    found = [_run(row, in_flight) for row in db.scalars(query)]
    return [run for run in found if not status or run.status == status]


@router.get("/systems/audit", response_model=list[AuditOut])
def audit_log(
    db: Db, _viewer: Annotated[Viewer, Depends(require(Action.VIEW_AUDIT))]
) -> list[AuditOut]:
    names = _names(db)
    rows = db.scalars(select(m.AuditEntry).order_by(m.AuditEntry.id.desc()).limit(100))
    return [
        AuditOut(
            id=row.id,
            at=row.at,
            actor=names.get(row.actor_id or 0, row.actor_kind),
            action=row.action,
            entity=row.entity,
            entity_id=row.entity_id,
            before=row.before,
            after=row.after,
        )
        for row in rows
    ]


@router.post("/systems/integrations/{kind}/reconnect", response_model=Done)
def reconnect(
    kind: str, ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.RECONNECT))]
) -> Done:
    row = db.scalars(select(m.Integration).where(m.Integration.kind == kind)).first()
    if row is None:
        raise not_found()
    before = row.state
    try:
        Vendor(ctx, kind).reconnect()
    except NeedsReconnect:
        message = "The vendor still refuses our credentials. Check them on the vendor side."
        return Done(ok=False, message=message)
    except (VendorUnavailable, VendorThrottled):
        return Done(ok=False, message="The vendor could not be reached. Try again in a minute.")
    now = ctx.clock.now()
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="integration.reconnect",
        entity="integration",
        entity_id=kind,
        before={"state": before},
        after={"state": "ok"},
    )
    for schedule in db.scalars(select(m.Schedule).where(m.Schedule.integration == kind)):
        enqueue_schedule(db, schedule, now)  # catch up now, without waiting for the next slot
    db.commit()
    return Done(ok=True, message=f"{proper(kind)} is connected. Its pulls are queued.")


@router.post("/systems/schedules/{name}/run", response_model=Done)
def run_now(
    name: str, ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.RUN_JOB))]
) -> Done:
    schedule = db.scalars(select(m.Schedule).where(m.Schedule.name == name)).first()
    if schedule is None:
        raise not_found()
    now = ctx.clock.now()
    job_id = enqueue_schedule(db, schedule, now)
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="schedule.run_now",
        entity="schedule",
        entity_id=name,
        after={"job_id": job_id},
    )
    db.commit()
    if job_id is None:
        return Done(ok=True, message="A run of this schedule is already waiting.")
    return Done(ok=True, message=f"Queued as job {job_id}.")


@router.post("/systems/dead-letters/{letter_id}/replay", response_model=Done)
def replay_letter(
    letter_id: int, ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.REPLAY))]
) -> Done:
    letter = db.get(m.DeadLetter, letter_id)
    if letter is None or letter.resolved_at is not None:
        raise not_found()
    now = ctx.clock.now()
    match = re.fullmatch(r"inbox:(\d+)", letter.reference)
    if match:
        # Run the stored delivery through processing again. If it fails again, a new dead
        # letter says why.
        inbox_id = int(match.group(1))
        db.execute(
            text("UPDATE app.inbox SET processed_at = NULL, error = NULL WHERE id = :id"),
            {"id": inbox_id},
        )
        jobs.enqueue(
            db,
            type="process_delivery",
            now=now,
            dedupe_key=f"delivery:{inbox_id}",
            payload={"inbox_id": inbox_id, "source": letter.source},
        )
        message = "The delivery is queued for processing again."
    else:
        message = "Marked as handled. The next pull fetches this data again."
    letter.replayed_at = now
    letter.replayed_by = viewer.id
    letter.resolved_at = now
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="dead_letter.replay",
        entity="dead_letter",
        entity_id=letter_id,
        after={"reference": letter.reference},
    )
    db.commit()
    return Done(ok=True, message=message)


@router.post("/systems/dead-letters/{letter_id}/handled", response_model=Done)
def mark_letter_handled(
    letter_id: int, ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.REPLAY))]
) -> Done:
    """Close a letter whose data came in another way. A delivery in a shape we cannot read
    will fail a replay every time. Its events arrive later, when the reconciliation asks the
    vendor to send them again, and then a person closes the letter here."""
    letter = db.get(m.DeadLetter, letter_id)
    if letter is None or letter.resolved_at is not None:
        raise not_found()
    now = ctx.clock.now()
    letter.resolved_at = now
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="dead_letter.handled",
        entity="dead_letter",
        entity_id=letter_id,
        after={"reference": letter.reference},
    )
    db.commit()
    return Done(ok=True, message="Marked as handled. It no longer counts toward the alert.")


@router.post("/systems/jobs/{job_id}/replay", response_model=Done)
def replay_job(
    job_id: int, ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.REPLAY))]
) -> Done:
    now = ctx.clock.now()
    if not jobs.replay(db, job_id, now=now):
        raise conflict("Only a dead job can be replayed.")
    audit.record(
        db, now=now, actor_id=viewer.id, action="job.replay", entity="job", entity_id=job_id
    )
    db.commit()
    return Done(ok=True, message="The job is queued again with its attempts reset.")


@router.post("/breaks/{break_id}/retry", response_model=Done)
def retry_break(
    break_id: int,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.RETRY_REPAIR))],
) -> Done:
    now = ctx.clock.now()
    if not breaks.reopen_failed(db, now, break_id):
        raise conflict("Only a break whose repair failed can be retried.")
    audit.record(
        db, now=now, actor_id=viewer.id, action="break.retry", entity="break", entity_id=break_id
    )
    db.commit()
    return Done(ok=True, message="A new repair is queued.")


def _alert(alert: m.Alert, rule: m.AlertRule, names: dict[int, str]) -> AlertOut:
    def seconds(later: datetime | None) -> int | None:
        return int((later - alert.opened_at).total_seconds()) if later else None

    resolved_by = None
    if alert.resolved_at:
        resolved_by = names[alert.resolved_by] if alert.resolved_by else "cleared by itself"
    return AlertOut(
        id=alert.id,
        rule=rule.key,
        title=alert.title,
        severity=rule.severity,
        state=alert.state,
        subject=alert.subject,
        detail=alert.detail,
        opened_at=alert.opened_at,
        acknowledged_at=alert.acknowledged_at,
        acknowledged_by=names[alert.acknowledged_by] if alert.acknowledged_by else None,
        resolved_at=alert.resolved_at,
        resolved_by=resolved_by,
        owner=names[rule.owner_id],
        backup=names[rule.backup_owner_id],
        runbook=rule.runbook,
        seconds_to_acknowledge=seconds(alert.acknowledged_at),
        seconds_to_resolve=seconds(alert.resolved_at),
    )


@router.get("/alerts", response_model=list[AlertOut])
def alerts(
    db: Db,
    _viewer: Annotated[Viewer, Depends(require(Action.ACK_ALERT))],
    state: str = "live",
) -> list[AlertOut]:
    query = (
        select(m.Alert, m.AlertRule)
        .join(m.AlertRule, m.AlertRule.id == m.Alert.rule_id)
        .order_by(m.Alert.opened_at.desc(), m.Alert.id.desc())
        .limit(200)
    )
    if state == "live":
        query = query.where(m.Alert.state != "resolved")
    names = _names(db)
    return [_alert(alert, rule, names) for alert, rule in db.execute(query)]


def _change_alert(db: Db, alert_id: int) -> tuple[m.Alert, m.AlertRule]:
    row = db.execute(
        select(m.Alert, m.AlertRule)
        .join(m.AlertRule, m.AlertRule.id == m.Alert.rule_id)
        .where(m.Alert.id == alert_id)
        .with_for_update(of=m.Alert)
    ).first()
    if row is None:
        raise not_found()
    return row[0], row[1]


@router.post("/alerts/{alert_id}/acknowledge", response_model=AlertOut)
def acknowledge(
    alert_id: int, ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.ACK_ALERT))]
) -> AlertOut:
    alert, rule = _change_alert(db, alert_id)
    if alert.state != "open":
        raise conflict("Only an open alert can be acknowledged.")
    now = ctx.clock.now()
    alert.state, alert.acknowledged_at, alert.acknowledged_by = "acknowledged", now, viewer.id
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="alert.acknowledge",
        entity="alert",
        entity_id=alert_id,
        before={"state": "open"},
        after={"state": "acknowledged"},
    )
    db.commit()
    return _alert(alert, rule, _names(db))


@router.post("/alerts/{alert_id}/resolve", response_model=AlertOut)
def resolve(
    alert_id: int,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.RESOLVE_ALERT))],
) -> AlertOut:
    alert, rule = _change_alert(db, alert_id)
    if alert.state == "resolved":
        raise conflict("This alert is already resolved.")
    now = ctx.clock.now()
    before = alert.state
    alert.state, alert.resolved_at, alert.resolved_by = "resolved", now, viewer.id
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="alert.resolve",
        entity="alert",
        entity_id=alert_id,
        before={"state": before},
        after={"state": "resolved"},
    )
    db.commit()
    return _alert(alert, rule, _names(db))


@router.get("/runbooks/{key}", response_model=Runbook)
def runbook(key: str, _viewer: Annotated[Viewer, Depends(require(Action.ACK_ALERT))]) -> Runbook:
    if not re.fullmatch(r"[a-z][a-z-]{1,40}", key):
        raise not_found()
    path = RUNBOOKS / f"{key}.md"
    if not path.is_file():
        raise not_found("There is no runbook with that name.")
    markdown = path.read_text(encoding="utf-8")
    title = markdown.splitlines()[0].lstrip("# ").strip() if markdown else key
    return Runbook(key=key, title=title, markdown=markdown)


@router.post("/ops/monitor", response_model=Done, dependencies=[Depends(machine)])
def monitor_report(body: MonitorReport, ctx: Ctx, db: Db) -> Done:
    """The outside monitor posts every result here, so uptime on the Systems page is real."""
    db.add(
        m.MonitorCheck(
            at=ctx.clock.now(),
            ok=body.ok,
            source=body.source,
            commit=body.commit,
            checks=body.checks,
        )
    )
    db.commit()
    return Done(ok=True, message="Recorded.")


@public.get("/readyz", response_model=Ready)
def readyz(ctx: Ctx, db: Db, response: Response) -> Ready:
    """Ready means the database answers, the scheduler ticked lately and the queue is moving."""
    now = ctx.clock.now()
    tick = db.get(m.SystemState, "scheduler_tick")
    since_tick = None
    if tick is not None:
        since_tick = int((now - datetime.fromisoformat(tick.value["at"])).total_seconds())
    oldest = db.scalar(
        select(func.min(m.Job.run_after)).where(m.Job.status == "queued", m.Job.run_after <= now)
    )
    lag = int((now - oldest).total_seconds()) if oldest else 0
    ready = since_tick is not None and since_tick < 120 and lag < 900
    if not ready:
        response.status_code = 503
    return Ready(ready=ready, database=True, scheduler_seconds=since_tick, queue_lag_seconds=lag)


@public.get("/status", response_model=PublicStatus)
def status(ctx: Ctx, db: Db) -> PublicStatus:
    """A public summary. No names, no figures."""
    uptime = _uptime(db, ctx.clock.now())
    open_alerts = db.scalar(
        select(func.count()).select_from(m.Alert).where(m.Alert.state != "resolved")
    )
    return PublicStatus(
        version=__version__,
        commit=ctx.settings.commit,
        uptime_7d_percent=uptime.percent,
        monitor_checks_7d=uptime.checks,
        open_alerts=open_alerts or 0,
    )
