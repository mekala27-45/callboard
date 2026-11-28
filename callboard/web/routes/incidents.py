"""Account health incidents: a warning, a restriction, a ban, or no way in.

Each has one owner, a timeline that cannot be rewritten, and a date for the next follow up
while it is active. Opening or moving an incident also sets what the account shows as its
health and access state, in the same transaction.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, Query
from pydantic import BaseModel, Field
from sqlalchemy import Select, select
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.domain import health as h
from callboard.domain.days import local_day
from callboard.domain.permissions import Action
from callboard.ops import audit
from callboard.web.deps import Ctx, Db, Viewer, require
from callboard.web.errors import invalid, not_found

router = APIRouter(prefix="/api", tags=["health incidents"])

PAGE = 50


class IncidentBrief(BaseModel):
    id: int
    account_id: int
    handle: str
    platform: str
    creator_id: int
    creator: str
    kind: str
    state: str
    summary: str
    owner: str
    opened_at: datetime
    follow_up_due: date | None
    overdue: bool
    ended_at: datetime | None


class TimelineEntry(BaseModel):
    at: datetime
    actor: str
    kind: str
    from_state: str | None
    to_state: str | None
    body: str


class IncidentDetail(IncidentBrief):
    platform_reference: str | None
    opened_by: str
    timeline: list[TimelineEntry]
    # Where it may go next. Empty for a final incident, and for a role that may not move it.
    moves: list[str]


class IncidentCounts(BaseModel):
    active: int
    overdue: int
    ended: int


class IncidentsPage(BaseModel):
    rows: list[IncidentBrief]
    next_cursor: int | None
    counts: IncidentCounts
    today: date


class IncidentIn(BaseModel):
    account_id: int
    kind: h.IncidentKind
    summary: str = Field(max_length=500)
    platform_reference: str | None = Field(default=None, max_length=120)
    follow_up_due: date | None = None


class NoteIn(BaseModel):
    body: str = Field(max_length=2000)


class MoveIn(BaseModel):
    to: h.IncidentState
    note: str = Field(max_length=2000)
    platform_reference: str | None = Field(default=None, max_length=120)
    follow_up_due: date | None = None


def _visible(viewer: Viewer) -> Select[m.HealthIncident, m.Account, str]:
    """The incidents this person may see: those on accounts inside their scope."""
    query = (
        select(m.HealthIncident, m.Account, m.Creator.display_name)
        .join(m.Account, m.Account.id == m.HealthIncident.account_id)
        .join(m.Creator, m.Creator.id == m.Account.creator_id)
    )
    creators = viewer.creator_filter()
    accounts = viewer.account_filter()
    if creators is not None:
        query = query.where(m.Account.creator_id.in_(creators))
    if accounts is not None:
        query = query.where(m.Account.id.in_(accounts))
    return query


def _overdue(incident: m.HealthIncident, today: date) -> bool:
    return (
        incident.state in h.ACTIVE
        and incident.follow_up_due is not None
        and incident.follow_up_due < today
    )


def _brief(
    incident: m.HealthIncident, account: m.Account, creator: str, names: dict[int, str], today: date
) -> IncidentBrief:
    return IncidentBrief(
        id=incident.id,
        account_id=account.id,
        handle=account.handle,
        platform=account.platform,
        creator_id=account.creator_id,
        creator=creator,
        kind=incident.kind,
        state=incident.state,
        summary=incident.summary,
        owner=names[incident.owner_id],
        opened_at=incident.opened_at,
        follow_up_due=incident.follow_up_due,
        overdue=_overdue(incident, today),
        ended_at=incident.ended_at,
    )


def _names(db: Session) -> dict[int, str]:
    return {row.id: row.name for row in db.execute(select(m.Person.id, m.Person.name))}


def sync_account(db: Session, account: m.Account) -> None:
    """Set what the account shows from everything that is still against it."""
    db.flush()
    rows = db.execute(
        select(m.HealthIncident.kind, m.HealthIncident.state).where(
            m.HealthIncident.account_id == account.id
        )
    ).all()
    health, access = h.account_states(
        [(h.IncidentKind(row.kind), h.IncidentState(row.state)) for row in rows]
    )
    account.health_state = health.value
    account.access_state = access.value


def _detail(
    db: Session, viewer: Viewer, incident: m.HealthIncident, account: m.Account, creator: str,
    today: date,
) -> IncidentDetail:  # fmt: skip
    names = _names(db)
    events = db.scalars(
        select(m.HealthIncidentEvent)
        .where(m.HealthIncidentEvent.incident_id == incident.id)
        .order_by(m.HealthIncidentEvent.id)
    ).all()
    moves = (
        sorted(state.value for state in h.MOVES[h.IncidentState(incident.state)])
        if viewer.can(Action.MANAGE_HEALTH)
        else []
    )
    return IncidentDetail(
        **_brief(incident, account, creator, names, today).model_dump(),
        platform_reference=incident.platform_reference,
        opened_by=names[incident.opened_by],
        timeline=[
            TimelineEntry(
                at=entry.at,
                actor=names[entry.actor_id],
                kind=entry.kind,
                from_state=entry.from_state,
                to_state=entry.to_state,
                body=entry.body,
            )
            for entry in events
        ],
        moves=moves,
    )


def active_in_scope(db: Session, viewer: Viewer, today: date) -> list[IncidentBrief]:
    """What the board for today lists: active incidents, the overdue ones first."""
    names = _names(db)
    found = db.execute(
        _visible(viewer)
        .where(m.HealthIncident.state.in_(sorted(h.ACTIVE)))
        .order_by(m.HealthIncident.follow_up_due, m.HealthIncident.id)
    ).all()
    return [
        _brief(incident, account, creator, names, today) for incident, account, creator in found
    ]


def _find(
    db: Session, viewer: Viewer, incident_id: int, *, lock: bool = False
) -> tuple[m.HealthIncident, m.Account, str]:
    query = _visible(viewer).where(m.HealthIncident.id == incident_id)
    if lock:
        query = query.with_for_update(of=m.HealthIncident)
    row = db.execute(query).first()
    if row is None:
        raise not_found()
    return row[0], row[1], row[2]


@router.get("/health-incidents", response_model=IncidentsPage)
def incidents(
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.VIEW_HEALTH))],
    show: Literal["active", "overdue", "ended", "all"] = "active",
    kind: h.IncidentKind | None = None,
    account_id: int | None = None,
    cursor: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = PAGE,
) -> IncidentsPage:
    today = local_day(ctx.clock.now())
    names = _names(db)
    # Newest first. The cursor is the id of the last row of the page before.
    found = db.execute(_visible(viewer).order_by(m.HealthIncident.id.desc())).all()
    counts = IncidentCounts(
        active=sum(1 for incident, _a, _c in found if incident.state in h.ACTIVE),
        overdue=sum(1 for incident, _a, _c in found if _overdue(incident, today)),
        ended=sum(1 for incident, _a, _c in found if incident.state in h.ENDED),
    )
    matching = [
        (incident, account, creator)
        for incident, account, creator in found
        if (kind is None or incident.kind == kind)
        and (account_id is None or account.id == account_id)
        and (
            show == "all"
            or (show == "active" and incident.state in h.ACTIVE)
            or (show == "overdue" and _overdue(incident, today))
            or (show == "ended" and incident.state in h.ENDED)
        )
    ]
    page = [row for row in matching if cursor == 0 or row[0].id < cursor][:limit]
    more = bool(page) and page[-1][0].id > matching[-1][0].id
    return IncidentsPage(
        rows=[
            _brief(incident, account, creator, names, today) for incident, account, creator in page
        ],
        next_cursor=page[-1][0].id if more else None,
        counts=counts,
        today=today,
    )


@router.post("/health-incidents", response_model=IncidentDetail, status_code=201)
def open_incident(
    body: IncidentIn,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.REPORT_HEALTH))],
    idempotency_key: Annotated[str | None, Header(max_length=120)] = None,
) -> IncidentDetail:
    now = ctx.clock.now()
    today = local_day(now)
    if idempotency_key:
        # The same request sent twice, by a double press or a retry, opens one incident.
        earlier = db.execute(
            _visible(viewer).where(m.HealthIncident.idempotency_key == idempotency_key)
        ).first()
        if earlier is not None:
            return _detail(db, viewer, earlier[0], earlier[1], earlier[2], today)
    row = db.execute(
        select(m.Account, m.Creator)
        .join(m.Creator, m.Creator.id == m.Account.creator_id)
        .where(m.Account.id == body.account_id)
    ).first()
    in_scope = row is not None and (
        (viewer.creator_ids is None or row[0].creator_id in viewer.creator_ids)
        and (viewer.account_ids is None or row[0].id in viewer.account_ids)
    )
    if row is None or not in_scope:
        raise invalid({"account_id": "Choose one of your accounts."})
    account, creator = row[0], row[1]
    wrong: dict[str, str] = {}
    if len(body.summary.strip()) < h.MIN_WORDS:
        wrong["summary"] = "Say what happened, in a sentence."
    problem = h.follow_up_problem(body.follow_up_due, today)
    if problem:
        wrong["follow_up_due"] = problem
    if wrong:
        raise invalid(wrong)
    incident = m.HealthIncident(
        account_id=account.id,
        kind=body.kind.value,
        state=h.IncidentState.OPEN.value,
        summary=body.summary.strip(),
        platform_reference=(body.platform_reference or "").strip() or None,
        # The account manager of the creator owns it, whoever reported it.
        owner_id=creator.manager_id,
        opened_by=viewer.id,
        opened_at=now,
        updated_at=now,
        follow_up_due=body.follow_up_due,
        idempotency_key=idempotency_key or None,
    )
    db.add(incident)
    db.flush()
    db.add(
        m.HealthIncidentEvent(
            incident_id=incident.id,
            at=now,
            actor_id=viewer.id,
            kind="opened",
            to_state=incident.state,
            body=incident.summary,
        )
    )
    before = {"health_state": account.health_state, "access_state": account.access_state}
    sync_account(db, account)
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="health_incident.opened",
        entity="health_incident",
        entity_id=incident.id,
        before=before,
        after={
            "account_id": account.id,
            "kind": incident.kind,
            "health_state": account.health_state,
            "access_state": account.access_state,
        },
    )
    answer = _detail(db, viewer, incident, account, creator.display_name, today)
    db.commit()
    return answer


@router.get("/health-incidents/{incident_id}", response_model=IncidentDetail)
def incident(
    incident_id: int,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.VIEW_HEALTH))],
) -> IncidentDetail:
    found, account, creator = _find(db, viewer, incident_id)
    return _detail(db, viewer, found, account, creator, local_day(ctx.clock.now()))


@router.post("/health-incidents/{incident_id}/notes", response_model=IncidentDetail)
def add_note(
    incident_id: int,
    body: NoteIn,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.REPORT_HEALTH))],
) -> IncidentDetail:
    found, account, creator = _find(db, viewer, incident_id, lock=True)
    if len(body.body.strip()) < h.MIN_WORDS:
        raise invalid({"body": "Say what happened, in a sentence."})
    now = ctx.clock.now()
    db.add(
        m.HealthIncidentEvent(
            incident_id=found.id, at=now, actor_id=viewer.id, kind="note", body=body.body.strip()
        )
    )
    found.updated_at = now
    db.flush()
    answer = _detail(db, viewer, found, account, creator, local_day(now))
    db.commit()
    return answer


@router.post("/health-incidents/{incident_id}/move", response_model=IncidentDetail)
def move(
    incident_id: int,
    body: MoveIn,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.MANAGE_HEALTH))],
) -> IncidentDetail:
    found, account, creator = _find(db, viewer, incident_id, lock=True)
    now = ctx.clock.now()
    today = local_day(now)
    current = h.IncidentState(found.state)
    asked = h.Move(
        to=body.to,
        note=body.note,
        platform_reference=body.platform_reference,
        follow_up_due=body.follow_up_due,
    )
    wrong = h.problems(current, found.platform_reference, asked, today)
    if wrong:
        raise invalid(wrong)
    reference = (body.platform_reference or "").strip()
    if reference:
        found.platform_reference = reference
    found.state = body.to.value
    found.updated_at = now
    if body.to in h.ACTIVE:
        found.follow_up_due = body.follow_up_due
        found.ended_at = None
    else:
        found.ended_at = now
    db.add(
        m.HealthIncidentEvent(
            incident_id=found.id,
            at=now,
            actor_id=viewer.id,
            kind="moved",
            from_state=current.value,
            to_state=body.to.value,
            body=body.note.strip(),
        )
    )
    before = {
        "state": current.value,
        "health_state": account.health_state,
        "access_state": account.access_state,
    }
    sync_account(db, account)
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="health_incident.moved",
        entity="health_incident",
        entity_id=found.id,
        before=before,
        after={
            "state": found.state,
            "health_state": account.health_state,
            "access_state": account.access_state,
        },
    )
    answer = _detail(db, viewer, found, account, creator, today)
    db.commit()
    return answer
