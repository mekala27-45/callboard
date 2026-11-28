"""The ownership map: who posts for which account, who backs them up, and who is out."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.domain.days import local_day
from callboard.domain.permissions import Action
from callboard.domain.terms import Platform, Role
from callboard.ops import audit
from callboard.ops.coverage import Owned, cover_of, out_on, owned_accounts, uncovered_during
from callboard.web.deps import Ctx, Db, Viewer, require
from callboard.web.errors import conflict, invalid, not_found

router = APIRouter(prefix="/api", tags=["accounts"])

PAGE = 50
MAX_PAGE = 200
MAX_ABSENCE = timedelta(days=60)
MIN_NOTE = 10


class PersonOnDay(BaseModel):
    id: int
    name: str
    out: bool  # out on the day the page was asked for


class AccountRow(BaseModel):
    account_id: int
    handle: str
    platform: str
    creator_id: int
    creator: str
    primary: PersonOnDay
    backup: PersonOnDay | None
    handoff_note: str
    access_state: str
    health_state: str
    covered: bool
    cover: str  # the sentence that says why
    updated_at: datetime


class Operator(BaseModel):
    id: int
    name: str
    out: bool
    primary_for: int
    backup_for: int


class AccountsPage(BaseModel):
    day: date
    rows: list[AccountRow]
    next_cursor: int | None
    total: int
    uncovered: int
    without_backup: int
    operators: list[Operator]


class AbsenceOut(BaseModel):
    id: int
    person_id: int
    person: str
    first_day: date
    last_day: date
    note: str
    uncovered_accounts: int  # accounts with nobody in, on at least one of its days


class AbsenceIn(BaseModel):
    person_id: int
    first_day: date
    last_day: date
    note: str = Field(default="", max_length=500)


class ReassignIn(BaseModel):
    account_ids: list[int] = Field(min_length=1, max_length=MAX_PAGE)
    primary_id: int | None = None
    backup_id: int | None = None
    clear_backup: bool = False
    handoff_note: str = Field(max_length=1000)


class Reassigned(BaseModel):
    ok: bool
    message: str
    changed: int
    uncovered_today: int


def _in_scope(db: Session, viewer: Viewer) -> list[int]:
    query = select(m.Account.id)
    creators = viewer.creator_filter()
    accounts = viewer.account_filter()
    if creators is not None:
        query = query.where(m.Account.creator_id.in_(creators))
    if accounts is not None:
        query = query.where(m.Account.id.in_(accounts))
    return list(db.scalars(query))


@router.get("/accounts", response_model=AccountsPage)
def accounts(
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.VIEW_ACCOUNTS))],
    day: date | None = None,
    operator: int | None = None,
    platform: Platform | None = None,
    creator_id: int | None = None,
    cover: Literal["all", "uncovered", "no_backup"] = "all",
    cursor: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=MAX_PAGE)] = PAGE,
) -> AccountsPage:
    today = local_day(ctx.clock.now())
    day = day or today
    visible = set(_in_scope(db, viewer))
    people = {p.id: p for p in db.scalars(select(m.Person))}
    out = out_on(db, day)
    everyone = [owned for owned in owned_accounts(db) if owned.account_id in visible]

    rows = db.execute(
        select(m.Account, m.Creator.display_name, m.Ownership)
        .join(m.Creator, m.Creator.id == m.Account.creator_id)
        .join(m.Ownership, m.Ownership.account_id == m.Account.id)
        .where(m.Account.id.in_(visible))
        .order_by(m.Account.id)
    ).all()
    matching: list[AccountRow] = []
    for account, creator, ownership in rows:
        owned = Owned(account.id, ownership.primary_id, ownership.backup_id)
        if operator is not None and operator not in (owned.primary_id, owned.backup_id):
            continue
        if platform is not None and account.platform != platform:
            continue
        if creator_id is not None and account.creator_id != creator_id:
            continue
        found = cover_of(owned, out)
        if cover == "uncovered" and found.covered:
            continue
        if cover == "no_backup" and owned.backup_id is not None:
            continue
        backup = people[owned.backup_id] if owned.backup_id is not None else None
        matching.append(
            AccountRow(
                account_id=account.id,
                handle=account.handle,
                platform=account.platform,
                creator_id=account.creator_id,
                creator=creator,
                primary=PersonOnDay(
                    id=owned.primary_id,
                    name=people[owned.primary_id].name,
                    out=owned.primary_id in out,
                ),
                backup=(
                    PersonOnDay(id=backup.id, name=backup.name, out=backup.id in out)
                    if backup is not None
                    else None
                ),
                handoff_note=ownership.handoff_note,
                access_state=account.access_state,
                health_state=account.health_state,
                covered=found.covered,
                cover=found.reason,
                updated_at=ownership.updated_at,
            )
        )
    page = [row for row in matching if row.account_id > cursor][:limit]
    more = bool(page) and page[-1].account_id < matching[-1].account_id
    operators = sorted(
        (p for p in people.values() if p.role == Role.OPERATOR and p.active), key=lambda p: p.name
    )
    return AccountsPage(
        day=day,
        rows=page,
        next_cursor=page[-1].account_id if more else None,
        total=len(matching),
        uncovered=sum(1 for row in matching if not row.covered),
        without_backup=sum(1 for row in matching if row.backup is None),
        operators=[
            Operator(
                id=p.id,
                name=p.name,
                out=p.id in out,
                primary_for=sum(1 for owned in everyone if owned.primary_id == p.id),
                backup_for=sum(1 for owned in everyone if owned.backup_id == p.id),
            )
            for p in operators
        ],
    )


def _absence_out(db: Session, absence: m.Absence, person: str, today: date) -> AbsenceOut:
    first = max(absence.first_day, today)
    affected = uncovered_during(db, first, absence.last_day) if first <= absence.last_day else set()
    return AbsenceOut(
        id=absence.id,
        person_id=absence.person_id,
        person=person,
        first_day=absence.first_day,
        last_day=absence.last_day,
        note=absence.note,
        uncovered_accounts=len(affected),
    )


@router.get("/absences", response_model=list[AbsenceOut])
def absences(
    ctx: Ctx, db: Db, _viewer: Annotated[Viewer, Depends(require(Action.VIEW_ACCOUNTS))]
) -> list[AbsenceOut]:
    """Who is out today or will be. Past absences are not listed."""
    today = local_day(ctx.clock.now())
    rows = db.execute(
        select(m.Absence, m.Person.name)
        .join(m.Person, m.Person.id == m.Absence.person_id)
        .where(m.Absence.last_day >= today)
        .order_by(m.Absence.first_day, m.Absence.id)
    ).all()
    return [_absence_out(db, absence, name, today) for absence, name in rows]


@router.post("/absences", response_model=AbsenceOut, status_code=201)
def mark_out(
    body: AbsenceIn,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.MANAGE_OWNERSHIP))],
) -> AbsenceOut:
    now = ctx.clock.now()
    today = local_day(now)
    person = db.get(m.Person, body.person_id)
    wrong: dict[str, str] = {}
    if person is None or not person.active or person.role != Role.OPERATOR:
        wrong["person_id"] = "Choose an operator. Coverage is about who posts."
    if body.last_day < body.first_day:
        wrong["last_day"] = "The last day is before the first day."
    elif body.last_day < today:
        wrong["last_day"] = "That absence is already over."
    elif body.last_day - body.first_day > MAX_ABSENCE:
        wrong["last_day"] = "An absence can cover 60 days at most. Reassign the accounts instead."
    if wrong or person is None:
        raise invalid(wrong)
    overlapping = db.scalars(
        select(m.Absence).where(
            m.Absence.person_id == person.id,
            m.Absence.first_day <= body.last_day,
            m.Absence.last_day >= body.first_day,
        )
    ).first()
    if overlapping is not None:
        raise conflict(
            f"{person.name} is already marked out from {overlapping.first_day:%-d %B} "
            f"to {overlapping.last_day:%-d %B}. Remove that absence first."
        )
    absence = m.Absence(
        person_id=person.id,
        first_day=body.first_day,
        last_day=body.last_day,
        note=body.note.strip(),
        created_by=viewer.id,
        created_at=now,
    )
    db.add(absence)
    db.flush()
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action="absence.created",
        entity="absence",
        entity_id=absence.id,
        after={
            "person_id": person.id,
            "first_day": body.first_day.isoformat(),
            "last_day": body.last_day.isoformat(),
        },
    )
    answer = _absence_out(db, absence, person.name, today)
    db.commit()
    return answer


@router.delete("/absences/{absence_id}", status_code=204)
def remove_absence(
    absence_id: int,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.MANAGE_OWNERSHIP))],
) -> None:
    absence = db.get(m.Absence, absence_id)
    if absence is None:
        raise not_found()
    audit.record(
        db,
        now=ctx.clock.now(),
        actor_id=viewer.id,
        action="absence.removed",
        entity="absence",
        entity_id=absence.id,
        before={
            "person_id": absence.person_id,
            "first_day": absence.first_day.isoformat(),
            "last_day": absence.last_day.isoformat(),
        },
    )
    db.delete(absence)
    db.commit()


@router.post("/accounts/reassign", response_model=Reassigned)
def reassign(
    body: ReassignIn,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.MANAGE_OWNERSHIP))],
) -> Reassigned:
    """Change the primary, the backup or both for one account or many. All or nothing."""
    now = ctx.clock.now()
    today = local_day(now)
    wanted = sorted(set(body.account_ids))
    visible = set(_in_scope(db, viewer))
    rows = db.execute(
        select(m.Ownership, m.Account.handle)
        .join(m.Account, m.Account.id == m.Ownership.account_id)
        .where(m.Ownership.account_id.in_(wanted))
        .order_by(m.Ownership.account_id)
        .with_for_update(of=m.Ownership)
    ).all()
    if len(rows) != len(wanted) or not set(wanted) <= visible:
        raise not_found()

    wrong: dict[str, str] = {}
    if body.primary_id is None and body.backup_id is None and not body.clear_backup:
        wrong["primary_id"] = "Choose a new primary, a new backup, or both."
    if body.backup_id is not None and body.clear_backup:
        wrong["backup_id"] = "Either name a backup or clear it, not both."
    if len(body.handoff_note.strip()) < MIN_NOTE:
        wrong["handoff_note"] = (
            "Write a handoff note: what the next person has to know about these accounts."
        )
    out = out_on(db, today)
    for field, person_id in (("primary_id", body.primary_id), ("backup_id", body.backup_id)):
        if person_id is None:
            continue
        person = db.get(m.Person, person_id)
        if person is None or not person.active or person.role != Role.OPERATOR:
            wrong[field] = "Choose an operator."
        elif person_id in out:
            wrong[field] = f"{person.name} is out today. Choose someone who is in."
    if not wrong:
        same: list[str] = []
        for ownership, handle in rows:
            primary = body.primary_id if body.primary_id is not None else ownership.primary_id
            if body.clear_backup:
                backup = None
            else:
                backup = body.backup_id if body.backup_id is not None else ownership.backup_id
            if backup is not None and backup == primary:
                same.append(handle)
        if same:
            listed = ", ".join(same[:3]) + (f" and {len(same) - 3} more" if len(same) > 3 else "")
            wrong["backup_id"] = (
                f"The primary and the backup would be the same person on {listed}. "
                "A backup has to be someone else."
            )
    if wrong:
        raise invalid(wrong)

    changed = 0
    note = body.handoff_note.strip()
    for ownership, _handle in rows:
        before = {"primary_id": ownership.primary_id, "backup_id": ownership.backup_id}
        if body.primary_id is not None:
            ownership.primary_id = body.primary_id
        if body.clear_backup:
            ownership.backup_id = None
        elif body.backup_id is not None:
            ownership.backup_id = body.backup_id
        after = {"primary_id": ownership.primary_id, "backup_id": ownership.backup_id}
        if after == before:
            continue
        ownership.handoff_note = note
        ownership.updated_at = now
        changed += 1
        audit.record(
            db,
            now=now,
            actor_id=viewer.id,
            action="ownership.reassigned",
            entity="account",
            entity_id=ownership.account_id,
            before=before,
            after={**after, "handoff_note": note},
        )
    db.flush()
    uncovered = len(uncovered_during(db, today, today))
    db.commit()
    if changed == 0:
        return Reassigned(
            ok=True,
            message="Nothing changed. Those accounts already have these owners.",
            changed=0,
            uncovered_today=uncovered,
        )
    return Reassigned(
        ok=True,
        message=f"Reassigned {changed} {'account' if changed == 1 else 'accounts'}.",
        changed=changed,
        uncovered_today=uncovered,
    )
