"""Reports and exports: the weekly scorecard, the reliability summary, the roll up as a
file with its provenance, and the state of the agency sheet."""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel
from sqlalchemy import select

from callboard.db import models as m
from callboard.db.state import get_state
from callboard.domain import health as h
from callboard.domain.days import local_day
from callboard.domain.permissions import Action
from callboard.domain.terms import Platform, Role
from callboard.ops import audit
from callboard.queue import jobs
from callboard.reports import morning
from callboard.reports.tables import Line, Report, provenance_table, rollup_table, to_csv, to_xlsx
from callboard.settings import AGENCY_TZ
from callboard.sheets import sync as sheet_sync
from callboard.sheets.sync import ROLLUP_TAB, STATE_KEY, period
from callboard.trust import rollups
from callboard.trust.figures import Figure
from callboard.web.deps import Ctx, Db, Viewer, require
from callboard.web.errors import not_found
from callboard.web.routes.board import portfolio

router = APIRouter(prefix="/api", tags=["reports"])
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
WEEK = timedelta(days=7)


class Scorecard(BaseModel):
    manager_id: int
    manager: str
    creators: int
    accounts: int
    figures: dict[str, Figure]
    active_incidents: int
    overdue_follow_ups: int


class Scorecards(BaseModel):
    first: date
    last: date
    timezone: str
    cards: list[Scorecard]


class AlertLine(BaseModel):
    rule: str
    name: str
    opened: int
    still_open: int
    median_seconds_to_acknowledge: int | None
    median_seconds_to_resolve: int | None


class RunLine(BaseModel):
    job_type: str
    runs: int
    failed: int
    deferred: int


class Reliability(BaseModel):
    since: datetime
    until: datetime
    alerts: list[AlertLine]
    runs: list[RunLine]
    dead_letters: dict[str, int]
    monitor_checks: int
    monitor_failures: int


class SheetDifference(BaseModel):
    tab: str
    cell: str
    problem: str


class SheetState(BaseModel):
    backend: str | None
    written_at: datetime | None
    first: date | None
    last: date | None
    tabs: dict[str, int]
    checked_at: datetime | None
    difference_count: int
    differences: list[SheetDifference]
    next_first: date
    next_last: date


@router.get("/reports/scorecard", response_model=Scorecards)
def scorecard(
    ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.VIEW_REPORTS))]
) -> Scorecards:
    """One card per account manager for the last seven closed days."""
    now = ctx.clock.now()
    today = local_day(now)
    first, last = period(db, now)
    creators = db.scalars(select(m.Creator).order_by(m.Creator.id)).all()
    if viewer.creator_ids is not None:
        creators = [c for c in creators if c.id in viewer.creator_ids]
    managers = {
        p.id: p for p in db.scalars(select(m.Person).where(m.Person.role == Role.ACCOUNT_MANAGER))
    }
    accounts = db.execute(select(m.Account.id, m.Account.creator_id)).all()
    incidents = db.execute(
        select(m.HealthIncident, m.Account.creator_id)
        .join(m.Account, m.Account.id == m.HealthIncident.account_id)
        .where(m.HealthIncident.state.in_(sorted(h.ACTIVE)))
    ).all()
    shows_revenue = viewer.can(Action.VIEW_REVENUE)
    cards: list[Scorecard] = []
    by_manager: dict[int, list[int]] = defaultdict(list)
    for creator in creators:
        by_manager[creator.manager_id].append(creator.id)
    for manager_id, creator_ids in sorted(by_manager.items()):
        if manager_id not in managers:
            continue
        rolled = rollups.rollup(db, first=first, last=last, creator_ids=creator_ids)
        figures = {
            key: figure
            for key, figure in rolled.totals.items()
            if shows_revenue or key not in ("gross_revenue", "net_revenue", "new_subscribers")
        }
        mine = set(creator_ids)
        active = [incident for incident, creator_id in incidents if creator_id in mine]
        cards.append(
            Scorecard(
                manager_id=manager_id,
                manager=managers[manager_id].name,
                creators=len(creator_ids),
                accounts=sum(1 for account in accounts if account.creator_id in mine),
                figures=figures,
                active_incidents=len(active),
                overdue_follow_ups=sum(
                    1 for i in active if i.follow_up_due is not None and i.follow_up_due < today
                ),
            )
        )
    return Scorecards(first=first, last=last, timezone=AGENCY_TZ, cards=cards)


def _median(values: list[float]) -> int | None:
    return round(median(values)) if values else None


@router.get("/reports/reliability", response_model=Reliability)
def reliability(
    ctx: Ctx, db: Db, _viewer: Annotated[Viewer, Depends(require(Action.VIEW_SYSTEMS))]
) -> Reliability:
    """The last seven days of the system itself: what failed, and how long people took."""
    now = ctx.clock.now()
    since = now - WEEK
    rules = {rule.id: rule for rule in db.scalars(select(m.AlertRule))}
    opened = db.scalars(select(m.Alert).where(m.Alert.opened_at >= since)).all()
    by_rule: dict[int, list[m.Alert]] = defaultdict(list)
    for alert in opened:
        by_rule[alert.rule_id].append(alert)
    alert_lines = [
        AlertLine(
            rule=rules[rule_id].key,
            name=rules[rule_id].name,
            opened=len(alerts),
            still_open=sum(1 for a in alerts if a.resolved_at is None),
            median_seconds_to_acknowledge=_median(
                [
                    (a.acknowledged_at - a.opened_at).total_seconds()
                    for a in alerts
                    if a.acknowledged_at is not None
                ]
            ),
            median_seconds_to_resolve=_median(
                [
                    (a.resolved_at - a.opened_at).total_seconds()
                    for a in alerts
                    if a.resolved_at is not None
                ]
            ),
        )
        for rule_id, alerts in sorted(by_rule.items(), key=lambda item: -len(item[1]))
    ]
    runs: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "failed": 0, "deferred": 0})
    in_flight = jobs.runs_in_flight(db, now)  # stored as failed until they end, and not failed
    for run_id, job_type, status in db.execute(
        select(m.JobRun.id, m.JobRun.job_type, m.JobRun.status).where(m.JobRun.started_at >= since)
    ):
        line = runs[job_type]
        line["runs"] += 1
        if status in ("failed", "deferred") and run_id not in in_flight:
            line[status] += 1
    letters: dict[str, int] = defaultdict(int)
    for source in db.scalars(select(m.DeadLetter.source).where(m.DeadLetter.created_at >= since)):
        letters[source] += 1
    checks = db.scalars(select(m.MonitorCheck.ok).where(m.MonitorCheck.at >= since)).all()
    return Reliability(
        since=since,
        until=now,
        alerts=alert_lines,
        runs=[
            RunLine(job_type=job_type, **counts)
            for job_type, counts in sorted(runs.items())
            if counts["failed"] or counts["deferred"]
        ],
        dead_letters=dict(sorted(letters.items())),
        monitor_checks=len(checks),
        monitor_failures=sum(1 for ok in checks if not ok),
    )


@router.get("/reports/sheet", response_model=SheetState)
def sheet_state(
    ctx: Ctx, db: Db, _viewer: Annotated[Viewer, Depends(require(Action.VIEW_REPORTS))]
) -> SheetState:
    state: dict[str, Any] = get_state(db, STATE_KEY) or {}
    next_first, next_last = period(db, ctx.clock.now())
    return SheetState(
        backend=state.get("backend"),
        written_at=state.get("written_at"),
        first=state.get("first"),
        last=state.get("last"),
        # The roll up first, then the platforms by name. The stored order is not kept.
        tabs=dict(
            sorted(
                (state.get("tabs") or {}).items(), key=lambda tab: (tab[0] != ROLLUP_TAB, tab[0])
            )
        ),
        checked_at=state.get("checked_at"),
        difference_count=int(state.get("difference_count") or 0),
        differences=state.get("differences") or [],
        next_first=next_first,
        next_last=next_last,
    )


@router.get("/exports/sheet", response_class=FileResponse)
def sheet_file(
    ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.EXPORT))]
) -> FileResponse:
    """The agency sheet as the file backend last wrote it."""
    path = sheet_sync.sheet_path(ctx.settings)
    if not path.is_file():
        raise not_found("The sheet has not been written yet. Run the sheet sync first.")
    audit.record(
        db,
        now=ctx.clock.now(),
        actor_id=viewer.id,
        action="export.sheet",
        entity="export",
        entity_id="agency-sheet",
    )
    db.commit()
    return FileResponse(path, media_type=XLSX, filename="callboard-agency-sheet.xlsx")


class MorningReport(BaseModel):
    day: str | None
    written_at: datetime | None
    creators: int
    total_cents: int
    old_shape_until: date


@router.get("/reports/morning", response_model=MorningReport)
def morning_report(
    db: Db, _viewer: Annotated[Viewer, Depends(require(Action.VIEW_REPORTS))]
) -> MorningReport:
    state = get_state(db, morning.STATE_KEY) or {}
    return MorningReport(
        day=str(state["day"]) if state.get("day") else None,
        written_at=datetime.fromisoformat(str(state["written_at"]))
        if state.get("written_at")
        else None,
        creators=int(str(state.get("creators") or 0)),
        total_cents=int(str(state.get("total_cents") or 0)),
        old_shape_until=morning.OLD_SHAPE_UNTIL,
    )


@router.get("/exports/morning-report", response_class=FileResponse)
def morning_report_file(
    ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.EXPORT))]
) -> FileResponse:
    """The file the legacy script used to write, as the new job last wrote it."""
    path = morning.report_path(ctx.settings)
    if not path.is_file():
        raise not_found("The morning report has not been written yet.")
    audit.record(
        db,
        now=ctx.clock.now(),
        actor_id=viewer.id,
        action="export.morning_report",
        entity="export",
        entity_id="morning-report",
    )
    db.commit()
    return FileResponse(path, media_type="text/csv", filename="morning_report.csv")


@router.get("/exports/portfolio")
def export_portfolio(
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.EXPORT))],
    format: Literal["csv", "xlsx"] = "xlsx",
    sheet: Literal["rollup", "provenance"] = "rollup",
    first: date | None = None,
    last: date | None = None,
    manager_id: int | None = None,
    platform: Platform | None = None,
) -> Response:
    """The roll up the portfolio page shows, as a file that carries its own provenance.

    XLSX holds both sheets. CSV holds one sheet per download, so the provenance of a CSV is
    a second file, asked for with sheet=provenance.
    """
    now = ctx.clock.now()
    page = portfolio(ctx, db, viewer, first, last, manager_id, platform)
    filters: dict[str, str] = {}
    if manager_id is not None:
        manager = db.get(m.Person, manager_id)
        filters["account manager"] = manager.name if manager else str(manager_id)
    if platform is not None:
        filters["platform"] = platform.value
    report = Report(
        first=page.first,
        last=page.last,
        timezone=page.timezone,
        lines=[Line(row.display_name, row.niche, row.manager, row.figures) for row in page.rows],
        totals=page.totals,
        generated_at=now,
        generated_by=viewer.name,
        filters=filters,
    )
    stem = f"callboard-rollup-{page.first.isoformat()}-to-{page.last.isoformat()}"
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="export.portfolio",
        entity="export",
        entity_id=stem,
        after={"format": format, "sheet": sheet, **filters},
    )
    db.commit()
    if format == "xlsx":
        body = to_xlsx({"Roll up": rollup_table(report), "Provenance": provenance_table(report)})
        name = f"{stem}.xlsx"
        return Response(body, media_type=XLSX, headers=_download(name))
    table = rollup_table(report) if sheet == "rollup" else provenance_table(report)
    name = f"{stem}{'' if sheet == 'rollup' else '-provenance'}.csv"
    return Response(to_csv(table), media_type="text/csv; charset=utf-8", headers=_download(name))


def _download(name: str) -> dict[str, str]:
    return {"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"}
