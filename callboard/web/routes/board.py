"""The pages people open every morning: Today, Portfolio, Creator, and search."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date, datetime, timedelta
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy import func, select, text

from callboard import __version__
from callboard.db import models as m
from callboard.db.state import history_start
from callboard.domain.cadence import CadenceState
from callboard.domain.days import local_day
from callboard.domain.permissions import Action, Scope
from callboard.domain.terms import Platform, Role
from callboard.settings import AGENCY_TZ
from callboard.trust import rollups
from callboard.trust.cadence import CadenceRow, cadence_for_day
from callboard.trust.figures import Figure
from callboard.web.deps import Ctx, Db, Viewer, require
from callboard.web.errors import bad_request, not_found
from callboard.web.routes.incidents import IncidentBrief, active_in_scope
from callboard.world import AGENCY_NAME, DEMO_NOTICE

router = APIRouter(prefix="/api", tags=["board"])
REVENUE_METRICS = ("gross_revenue", "net_revenue", "new_subscribers")
MAX_PERIOD = timedelta(days=92)


class PersonBrief(BaseModel):
    id: int
    name: str
    role: str


class Meta(BaseModel):
    agency: str
    notice: str
    timezone: str
    today: date
    history_start: date
    platforms: list[str]
    managers: list[PersonBrief]
    version: str
    commit: str


class CadenceItem(BaseModel):
    account_id: int
    handle: str
    platform: str
    creator_id: int
    creator: str
    format: str
    day: date
    planned: int
    published: int
    state: CadenceState
    reason: str
    owner: str
    backup: str | None
    data_through: datetime | None


class OperatorLoad(BaseModel):
    person_id: int
    name: str
    accounts: int
    due: int
    done: int
    missed: int
    cannot_confirm: int


class CoverageGap(BaseModel):
    account_id: int
    handle: str
    platform: str
    creator: str
    owner: str


class AlertBrief(BaseModel):
    id: int
    title: str
    severity: str
    state: str
    opened_at: datetime
    owner: str
    runbook: str


class Today(BaseModel):
    day: date
    yesterday: date
    as_of: datetime
    timezone: str
    counts: dict[str, int]
    due: list[CadenceItem]
    missed: list[CadenceItem]
    cannot_confirm: list[CadenceItem]
    by_operator: list[OperatorLoad]
    gaps: list[CoverageGap]
    alerts: list[AlertBrief]
    # Active account incidents inside the viewer's scope. Empty for a role that sees none.
    incidents: list[IncidentBrief]


class PortfolioRow(BaseModel):
    creator_id: int
    ref: str
    display_name: str
    niche: str
    manager: str
    is_sandbox: bool
    figures: dict[str, Figure]


class MissingAccount(BaseModel):
    account_id: int
    handle: str
    platform: str
    creator: str
    status: str
    reason: str


class CoverageLine(BaseModel):
    day: date
    reported: int
    total: int
    missing: list[MissingAccount]


class Portfolio(BaseModel):
    first: date
    last: date
    timezone: str
    rows: list[PortfolioRow]
    totals: dict[str, Figure]
    coverage: CoverageLine


class DayPoint(BaseModel):
    day: date
    figure: Figure


class Series(BaseModel):
    metric: str
    points: list[DayPoint]


class TypeRow(BaseModel):
    type: str
    gross: Figure
    net: Figure
    events: Figure


class BreakOut(BaseModel):
    id: int
    kind: str
    day: date
    cell: str
    state: str
    missing_ids: list[str]
    extra_ids: list[str]
    amount_diffs: list[dict[str, Any]]
    opened_at: datetime
    closed_at: datetime | None
    repair_attempts: int


class ReconDay(BaseModel):
    day: date
    status: str
    reason: str
    events: int
    event_gross: int
    statement_events: int | None
    statement_gross: int | None
    statement_received_at: datetime | None
    restated_at: datetime | None
    breaks: list[BreakOut]


class AccountOut(BaseModel):
    id: int
    ref: str
    handle: str
    platform: str
    is_primary: bool
    owner: str
    backup: str | None
    access_state: str
    health_state: str
    data_through: datetime | None
    planned_7d: int
    published_7d: int
    unconfirmed_7d: int


class CreatorBrief(BaseModel):
    id: int
    ref: str
    display_name: str
    niche: str
    manager: str
    is_sandbox: bool


class CreatorDetail(BaseModel):
    creator: CreatorBrief
    timezone: str
    start_date: date
    commission_bps: int | None
    first: date
    last: date
    shows_revenue: bool
    figures: dict[str, Figure]
    series: list[Series]
    by_type: list[TypeRow]
    reconciliation: list[ReconDay]
    accounts: list[AccountOut]


class SearchHit(BaseModel):
    kind: str
    id: int
    label: str
    detail: str
    creator_id: int | None


def _people(db: Db) -> dict[int, m.Person]:
    return {person.id: person for person in db.scalars(select(m.Person))}


def _period(db: Db, ctx: Ctx, first: date | None, last: date | None) -> tuple[date, date]:
    """Closed days only. The default is the last seven of them."""
    yesterday = local_day(ctx.clock.now()) - timedelta(days=1)
    last = min(last or yesterday, yesterday)
    first = max(first or last - timedelta(days=6), history_start(db))
    if first > last:
        raise bad_request("The period starts after it ends.", {"first": "Pick an earlier day."})
    if last - first > MAX_PERIOD:
        raise bad_request("A period can cover up to 92 days.")
    return first, last


def _item(row: CadenceRow, people: dict[int, m.Person]) -> CadenceItem:
    return CadenceItem(
        account_id=row.account_id,
        handle=row.handle,
        platform=row.platform,
        creator_id=row.creator_id,
        creator=row.creator,
        format=row.format,
        day=row.day,
        planned=row.planned,
        published=row.published,
        state=row.state,
        reason=row.reason,
        owner=people[row.primary_id].name,
        backup=people[row.backup_id].name if row.backup_id else None,
        data_through=row.data_through,
    )


def _without_revenue(figures: dict[str, Figure]) -> dict[str, Figure]:
    return {name: figure for name, figure in figures.items() if name not in REVENUE_METRICS}


@router.get("/meta", response_model=Meta)
def meta(
    ctx: Ctx, db: Db, _viewer: Annotated[Viewer, Depends(require(Action.VIEW_CREATOR))]
) -> Meta:
    managers = db.scalars(
        select(m.Person).where(m.Person.role == Role.ACCOUNT_MANAGER).order_by(m.Person.name)
    )
    return Meta(
        agency=AGENCY_NAME,
        notice=DEMO_NOTICE,
        timezone=AGENCY_TZ,
        today=local_day(ctx.clock.now()),
        history_start=history_start(db),
        platforms=[platform.value for platform in Platform],
        managers=[PersonBrief(id=p.id, name=p.name, role=p.role) for p in managers],
        version=__version__,
        commit=ctx.settings.commit,
    )


@router.get("/today", response_model=Today)
def today(
    ctx: Ctx, db: Db, viewer: Annotated[Viewer, Depends(require(Action.VIEW_TODAY))]
) -> Today:
    now = ctx.clock.now()
    day = local_day(now)
    yesterday = day - timedelta(days=1)
    scope = {"creator_ids": viewer.creator_filter(), "account_ids": viewer.account_filter()}
    people = _people(db)
    rows = cadence_for_day(db, day, now, **scope)
    earlier = cadence_for_day(db, yesterday, now, **scope) if yesterday >= history_start(db) else []
    counts = Counter(row.state.value for row in rows)
    counts["missed"] = sum(1 for row in earlier if row.state is CadenceState.MISSED)

    loads: dict[int, Counter[str]] = defaultdict(Counter)
    accounts: dict[int, set[int]] = defaultdict(set)
    for row in rows:
        loads[row.primary_id][row.state.value] += 1
        accounts[row.primary_id].add(row.account_id)
    for row in earlier:
        if row.state is CadenceState.MISSED:
            loads[row.primary_id]["missed"] += 1
    by_operator = [
        OperatorLoad(
            person_id=person_id,
            name=people[person_id].name,
            accounts=len(accounts[person_id]),
            due=load["due"],
            done=load["done"],
            missed=load["missed"],
            cannot_confirm=load["cannot_confirm"],
        )
        for person_id, load in sorted(loads.items(), key=lambda item: people[item[0]].name)
    ]
    seen: set[int] = set()
    gaps = []
    for row in rows:
        if row.backup_id is None and row.account_id not in seen:
            seen.add(row.account_id)
            gaps.append(
                CoverageGap(
                    account_id=row.account_id,
                    handle=row.handle,
                    platform=row.platform,
                    creator=row.creator,
                    owner=people[row.primary_id].name,
                )
            )
    alerts: list[AlertBrief] = []
    if viewer.can(Action.ACK_ALERT):
        live = db.execute(
            select(m.Alert, m.AlertRule)
            .join(m.AlertRule, m.AlertRule.id == m.Alert.rule_id)
            .where(m.Alert.state != "resolved")
            .order_by(m.Alert.opened_at.desc())
        ).all()
        alerts = [
            AlertBrief(
                id=alert.id,
                title=alert.title,
                severity=rule.severity,
                state=alert.state,
                opened_at=alert.opened_at,
                owner=people[rule.owner_id].name,
                runbook=rule.runbook,
            )
            for alert, rule in live
        ]
    return Today(
        day=day,
        yesterday=yesterday,
        as_of=now,
        timezone=AGENCY_TZ,
        counts={state.value: counts.get(state.value, 0) for state in CadenceState},
        due=[_item(r, people) for r in rows if r.state is CadenceState.DUE],
        missed=[_item(r, people) for r in earlier if r.state is CadenceState.MISSED],
        cannot_confirm=[
            _item(r, people) for r in [*rows, *earlier] if r.state is CadenceState.CANNOT_CONFIRM
        ],
        by_operator=by_operator if viewer.scope is not Scope.ASSIGNED else [],
        gaps=gaps,
        alerts=alerts,
        incidents=active_in_scope(db, viewer, day) if viewer.can(Action.VIEW_HEALTH) else [],
    )


@router.get("/portfolio", response_model=Portfolio)
def portfolio(
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.VIEW_PORTFOLIO))],
    first: date | None = None,
    last: date | None = None,
    manager_id: int | None = None,
    platform: Platform | None = None,
) -> Portfolio:
    first, last = _period(db, ctx, first, last)
    query = select(m.Creator).order_by(m.Creator.is_sandbox, m.Creator.display_name)
    if viewer.creator_ids is not None:
        query = query.where(m.Creator.id.in_(viewer.creator_ids))
    if manager_id is not None:
        query = query.where(m.Creator.manager_id == manager_id)
    creators = db.scalars(query).all()
    ids = [creator.id for creator in creators]
    rolled = rollups.rollup(
        db, first=first, last=last, creator_ids=ids, platform=platform.value if platform else None
    )
    people = _people(db)
    shows_revenue = viewer.can(Action.VIEW_REVENUE)

    def shown(figures: dict[str, Figure]) -> dict[str, Figure]:
        return figures if shows_revenue else _without_revenue(figures)

    missing = db.execute(
        text(
            """
            SELECT a.id, a.handle, a.platform, cr.display_name, c.status, c.reason
            FROM app.figure_cells(:last, :last) c
            JOIN app.accounts a ON a.id = c.account_id
            JOIN app.creators cr ON cr.id = c.creator_id
            WHERE c.kind = 'social' AND c.sub_key = 'followers'
              AND c.creator_id = ANY(CAST(:ids AS bigint[]))
              AND (CAST(:platform AS text) IS NULL OR a.platform = :platform)
            ORDER BY cr.display_name, a.platform, a.handle
            """
        ),
        {"last": last, "ids": ids, "platform": platform.value if platform else None},
    ).all()
    return Portfolio(
        first=first,
        last=last,
        timezone=AGENCY_TZ,
        rows=[
            PortfolioRow(
                creator_id=creator.id,
                ref=creator.ref,
                display_name=creator.display_name,
                niche=creator.niche,
                manager=people[creator.manager_id].name,
                is_sandbox=creator.is_sandbox,
                figures=shown(rolled.by_creator[creator.id]),
            )
            for creator in creators
            if creator.id in rolled.by_creator
        ],
        totals=shown(rolled.totals),
        coverage=CoverageLine(
            day=last,
            reported=sum(1 for row in missing if row.status == "verified"),
            total=len(missing),
            missing=[
                MissingAccount(
                    account_id=row.id,
                    handle=row.handle,
                    platform=row.platform,
                    creator=row.display_name,
                    status=row.status,
                    reason=row.reason,
                )
                for row in missing
                if row.status != "verified"
            ],
        ),
    )


@router.get("/creators", response_model=list[CreatorBrief])
def creators(
    db: Db, viewer: Annotated[Viewer, Depends(require(Action.VIEW_CREATOR))]
) -> list[CreatorBrief]:
    query = select(m.Creator).order_by(m.Creator.is_sandbox, m.Creator.display_name)
    if viewer.creator_ids is not None:
        query = query.where(m.Creator.id.in_(viewer.creator_ids))
    people = _people(db)
    return [_brief(creator, people) for creator in db.scalars(query)]


def _brief(creator: m.Creator, people: dict[int, m.Person]) -> CreatorBrief:
    return CreatorBrief(
        id=creator.id,
        ref=creator.ref,
        display_name=creator.display_name,
        niche=creator.niche,
        manager=people[creator.manager_id].name,
        is_sandbox=creator.is_sandbox,
    )


@router.get("/creators/{creator_id}", response_model=CreatorDetail)
def creator_detail(
    creator_id: int,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.VIEW_CREATOR))],
    first: date | None = None,
    last: date | None = None,
) -> CreatorDetail:
    viewer.must_see_creator(creator_id)
    creator = db.get(m.Creator, creator_id)
    if creator is None:
        raise not_found()
    first, last = _period(db, ctx, first, last)
    first = max(first, creator.start_date)
    now = ctx.clock.now()
    people = _people(db)
    shows_revenue = viewer.can(Action.VIEW_REVENUE)
    account_scope = viewer.account_filter()

    rolled = rollups.rollup(
        db, first=first, last=last, creator_ids=[creator_id], account_ids=account_scope
    )
    figures = rolled.by_creator.get(creator_id, {})
    trends = rollups.daily(
        db, creator_id=creator_id, first=first, last=last, account_ids=account_scope
    )
    series = [
        Series(metric=metric, points=[DayPoint(day=day, figure=figure) for day, figure in points])
        for metric, points in trends.items()
        if shows_revenue or metric not in REVENUE_METRICS
    ]
    types: list[TypeRow] = []
    reconciliation: list[ReconDay] = []
    if shows_revenue:
        split = rollups.by_type(db, creator_id=creator_id, first=first, last=last)
        types = [
            TypeRow(type=kind, gross=parts["gross"], net=parts["net"], events=parts["events"])
            for kind, parts in sorted(split.items())
        ]
        reconciliation = _reconciliation(db, creator_id, first, last)

    query = select(m.Account, m.Ownership).join(m.Ownership, m.Ownership.account_id == m.Account.id)
    query = query.where(m.Account.creator_id == creator_id)
    if account_scope is not None:
        query = query.where(m.Account.id.in_(account_scope))
    week: dict[int, Counter[str]] = defaultdict(Counter)
    for offset in range(1, 8):
        day = local_day(now) - timedelta(days=offset)
        if day < history_start(db):
            break
        for row in cadence_for_day(
            db, day, now, creator_ids=[creator_id], account_ids=account_scope
        ):
            week[row.account_id]["planned"] += row.planned
            if row.state is CadenceState.CANNOT_CONFIRM:
                week[row.account_id]["unconfirmed"] += row.planned
            else:
                week[row.account_id]["published"] += min(row.published, row.planned)
    accounts = [
        AccountOut(
            id=account.id,
            ref=account.ref,
            handle=account.handle,
            platform=account.platform,
            is_primary=account.is_primary,
            owner=people[owner.primary_id].name,
            backup=people[owner.backup_id].name if owner.backup_id else None,
            access_state=account.access_state,
            health_state=account.health_state,
            data_through=account.posts_complete_through,
            planned_7d=week[account.id]["planned"],
            published_7d=week[account.id]["published"],
            unconfirmed_7d=week[account.id]["unconfirmed"],
        )
        for account, owner in db.execute(query.order_by(m.Account.platform, m.Account.handle))
    ]
    return CreatorDetail(
        creator=_brief(creator, people),
        timezone=creator.timezone,
        start_date=creator.start_date,
        commission_bps=creator.commission_bps if shows_revenue else None,
        first=first,
        last=last,
        shows_revenue=shows_revenue,
        figures=figures if shows_revenue else _without_revenue(figures),
        series=series,
        by_type=types,
        reconciliation=reconciliation,
        accounts=accounts,
    )


_SEVERITY = {"mismatch": 3, "stale": 2, "unverified": 1, "verified": 0}


def _reconciliation(db: Db, creator_id: int, first: date, last: date) -> list[ReconDay]:
    cells = db.scalars(
        select(m.FigureCell)
        .where(
            m.FigureCell.kind == "revenue",
            m.FigureCell.creator_id == creator_id,
            m.FigureCell.day.between(first, last),
        )
        .order_by(m.FigureCell.day.desc(), m.FigureCell.sub_key)
    ).all()
    breaks: dict[date, list[BreakOut]] = defaultdict(list)
    for found in db.scalars(
        select(m.ReconciliationBreak)
        .where(
            m.ReconciliationBreak.kind == "revenue",
            m.ReconciliationBreak.creator_id == creator_id,
            m.ReconciliationBreak.day.between(first, last),
        )
        .order_by(m.ReconciliationBreak.id)
    ):
        breaks[found.day].append(
            BreakOut(
                id=found.id,
                kind=found.kind,
                day=found.day,
                cell=found.sub_key,
                state=found.state,
                missing_ids=[str(i) for i in found.missing_ids],
                extra_ids=[str(i) for i in found.extra_ids],
                amount_diffs=list(found.amount_diffs),
                opened_at=found.opened_at,
                closed_at=found.closed_at,
                repair_attempts=found.repair_attempts,
            )
        )
    by_day: dict[date, list[m.FigureCell]] = defaultdict(list)
    for cell in cells:
        by_day[cell.day].append(cell)
    days = []
    for day, group in by_day.items():
        worst = max(group, key=lambda cell: _SEVERITY[cell.status])
        has_statement = any(cell.control_count is not None for cell in group)
        restated = [cell.restated_at for cell in group if cell.restated_at]
        days.append(
            ReconDay(
                day=day,
                status=worst.status,
                reason=worst.reason,
                events=sum(cell.count or 0 for cell in group),
                event_gross=sum(cell.value or 0 for cell in group),
                statement_events=sum(c.control_count or 0 for c in group)
                if has_statement
                else None,
                statement_gross=sum(c.control_value or 0 for c in group) if has_statement else None,
                statement_received_at=max(
                    (cell.pulled_at for cell in group if cell.pulled_at), default=None
                ),
                restated_at=max(restated) if restated else None,
                breaks=breaks.get(day, []),
            )
        )
    return days


@router.get("/search", response_model=list[SearchHit])
def search(
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.VIEW_CREATOR))],
    q: Annotated[str, Query(min_length=2, max_length=60)],
) -> list[SearchHit]:
    """Creators, handles and people, by trigram similarity, inside what the viewer may see."""
    pattern = f"%{q.strip()}%"
    hits: list[SearchHit] = []
    creator_query = (
        select(m.Creator)
        .where(m.Creator.display_name.ilike(pattern))
        .order_by(func.similarity(m.Creator.display_name, q).desc())
        .limit(8)
    )
    account_query = (
        select(m.Account, m.Creator.display_name)
        .join(m.Creator, m.Creator.id == m.Account.creator_id)
        .where(m.Account.handle.ilike(pattern))
        .order_by(func.similarity(m.Account.handle, q).desc())
        .limit(8)
    )
    if viewer.creator_ids is not None:
        creator_query = creator_query.where(m.Creator.id.in_(viewer.creator_ids))
        account_query = account_query.where(m.Account.creator_id.in_(viewer.creator_ids))
    if viewer.account_ids is not None:
        account_query = account_query.where(m.Account.id.in_(viewer.account_ids))
    for creator in db.scalars(creator_query):
        hits.append(
            SearchHit(
                kind="creator",
                id=creator.id,
                label=creator.display_name,
                detail=creator.niche,
                creator_id=creator.id,
            )
        )
    for account, creator_name in db.execute(account_query):
        hits.append(
            SearchHit(
                kind="account",
                id=account.id,
                label=account.handle,
                detail=f"{account.platform}, {creator_name}",
                creator_id=account.creator_id,
            )
        )
    if viewer.scope is Scope.ALL:
        people = db.scalars(
            select(m.Person)
            .where(m.Person.name.ilike(pattern))
            .order_by(func.similarity(m.Person.name, q).desc())
            .limit(5)
        )
        for person in people:
            hits.append(
                SearchHit(
                    kind="person",
                    id=person.id,
                    label=person.name,
                    detail=person.role.replace("_", " "),
                    creator_id=None,
                )
            )
    return hits
