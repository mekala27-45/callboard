"""Drills: what to break on purpose, what to look for, and who has done it."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import select

from callboard.db import models as m
from callboard.domain import drills as d
from callboard.domain.permissions import Action
from callboard.ops import audit
from callboard.web.deps import Ctx, Db, Viewer, machine, require
from callboard.web.errors import invalid, not_found

router = APIRouter(prefix="/api", tags=["drills"])
SHOWN = 5


class FaultOut(BaseModel):
    integration: str
    kind: str
    strength: int
    minutes: int


class CompletionOut(BaseModel):
    id: int
    by: str
    at: datetime
    minutes: int
    passed: bool
    note: str


class DrillOut(BaseModel):
    key: str
    name: str
    teaches: str
    steps: list[str]
    expect: list[str]
    recover: list[str]
    runbook: str | None
    fault: FaultOut | None
    resend: int
    times_completed: int
    completions: list[CompletionOut]


class Completion(BaseModel):
    minutes: int
    note: str


class MachineCompletion(BaseModel):
    drill: str
    minutes: int
    passed: bool
    note: str


def _completions(db: Db) -> dict[str, list[CompletionOut]]:
    rows = db.execute(
        select(m.DrillCompletion, m.Person.name)
        .outerjoin(m.Person, m.Person.id == m.DrillCompletion.person_id)
        .order_by(m.DrillCompletion.completed_at.desc(), m.DrillCompletion.id.desc())
    )
    found: dict[str, list[CompletionOut]] = {}
    for record, name in rows:
        found.setdefault(record.drill, []).append(
            CompletionOut(
                id=record.id,
                by=name or "a workflow",
                at=record.completed_at,
                minutes=record.minutes,
                passed=record.passed,
                note=record.note,
            )
        )
    return found


@router.get("/drills", response_model=list[DrillOut])
def drills(
    db: Db, _viewer: Annotated[Viewer, Depends(require(Action.VIEW_SYSTEMS))]
) -> list[DrillOut]:
    done = _completions(db)
    return [
        DrillOut(
            key=drill.key,
            name=drill.name,
            teaches=drill.teaches,
            steps=list(drill.steps),
            expect=list(drill.expect),
            recover=list(drill.recover),
            runbook=drill.runbook,
            fault=FaultOut(**drill.fault.__dict__) if drill.fault else None,
            resend=drill.resend,
            times_completed=len(done.get(drill.key, [])),
            completions=done.get(drill.key, [])[:SHOWN],
        )
        for drill in d.DRILLS
    ]


def _record(
    db: Db, ctx: Ctx, key: str, minutes: int, note: str, *, person_id: int | None, passed: bool
) -> m.DrillCompletion:
    if key not in d.BY_KEY:
        raise not_found("There is no drill with that name.")
    wrong = d.problems(minutes, note)
    if wrong:
        raise invalid(wrong)
    now = ctx.clock.now()
    record = m.DrillCompletion(
        drill=key,
        person_id=person_id,
        completed_at=now,
        minutes=minutes,
        passed=passed,
        note=note.strip(),
    )
    db.add(record)
    db.flush()
    audit.record(
        db,
        now=now,
        actor_id=person_id,
        actor_kind=None if person_id is not None else "machine",
        action="drill.complete",
        entity="drill",
        entity_id=key,
        after={"minutes": minutes, "passed": passed},
    )
    db.commit()
    return record


@router.post("/drills/{key}/completions", response_model=CompletionOut, status_code=201)
def complete(
    key: str,
    completion: Completion,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.RECORD_DRILL))],
) -> CompletionOut:
    record = _record(
        db, ctx, key, completion.minutes, completion.note, person_id=viewer.id, passed=True
    )
    return CompletionOut(
        id=record.id,
        by=viewer.name,
        at=record.completed_at,
        minutes=record.minutes,
        passed=True,
        note=record.note,
    )


@router.post("/ops/drill", response_model=CompletionOut, status_code=201)
def complete_by_machine(
    completion: MachineCompletion, ctx: Ctx, db: Db, _machine: Annotated[None, Depends(machine)]
) -> CompletionOut:
    """A drill that a workflow ran, such as the weekly restore."""
    record = _record(
        db,
        ctx,
        completion.drill,
        completion.minutes,
        completion.note,
        person_id=None,
        passed=completion.passed,
    )
    return CompletionOut(
        id=record.id,
        by="a workflow",
        at=record.completed_at,
        minutes=record.minutes,
        passed=record.passed,
        note=record.note,
    )
