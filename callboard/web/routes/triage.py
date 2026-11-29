"""Triage notes, the answer a person gives to a proposed action, and the model ledger."""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select

from callboard.ai.pricing import MODEL
from callboard.ai.provider import key_is_real, spent_today
from callboard.db import models as m
from callboard.domain.days import day_start, local_day
from callboard.domain.permissions import Action
from callboard.domain.terms import AlertState
from callboard.domain.triage import ACTION_WORDS, ActionKind, ActionState, Decision
from callboard.ops import audit
from callboard.queue import jobs
from callboard.web.deps import Ctx, Db, Viewer, require
from callboard.web.errors import conflict, not_found

router = APIRouter(prefix="/api", tags=["triage"])

FLOOR_WORDS = {
    "no_key": "no model key is set on this deployment",
    "over_budget": "the model budget for today is used up",
    "model_failed": "the model did not answer",
    "redaction_refused": "the request held something the model must not see",
    "steps_exhausted": "the model did not hand in a note within eight steps",
    "bad_note": "the model handed in a note that could not be read",
    "cut_off": "the answer of the model was cut off before the note was complete",
}


class Evidence(BaseModel):
    ref: str
    value: str


class FactOut(BaseModel):
    text: str
    evidence: list[Evidence]


class DecisionOut(BaseModel):
    decision: str
    by: str
    at: datetime


class NoteOut(BaseModel):
    id: int
    alert_id: int
    created_at: datetime
    written_by: str
    written_by_words: str
    status: str
    facts: list[FactOut]
    facts_removed: int
    removed: list[str]
    unknowns: list[str]
    likely_cause: str
    risk: str
    flags: list[str]
    steps: int
    action: str
    action_words: str
    action_target: str | None
    action_refused: str | None
    action_state: str
    action_result: str | None
    # The state of the alert the note is about. An action is not offered for a resolved one.
    alert_state: str
    note_hash: str
    decision: DecisionOut | None
    outcome: str | None
    outcome_detail: str | None
    outcome_at: datetime | None


class Answer(BaseModel):
    decision: Literal["approve", "decline"]
    # The hash of the note as the person read it. An answer to an older note is refused.
    note_hash: str


class CallOut(BaseModel):
    at: datetime
    purpose: str
    subject: str
    step: int
    outcome: str
    error: str | None
    input_tokens: int
    output_tokens: int
    cost_cents: str


class Usage(BaseModel):
    model: str
    key_set: bool
    day: str
    budget_cents: int
    spent_cents: str
    percent: int
    calls_today: int
    notes_by_model: int
    notes_by_rules: int
    recent: list[CallOut]


def _words(note: m.TriageNote) -> str:
    if note.written_by == "model":
        return "Written by the model, checked by code."
    reason = FLOOR_WORDS.get(note.floor_reason or "", "the model was not used")
    return f"Written from the rules, because {reason}."


def _out(db: Db, note: m.TriageNote) -> NoteOut:
    body: dict[str, Any] = note.note
    answer = db.execute(
        select(m.Approval, m.Person.name)
        .join(m.Person, m.Person.id == m.Approval.decided_by)
        .where(m.Approval.note_id == note.id)
    ).first()
    return NoteOut(
        id=note.id,
        alert_id=note.alert_id,
        created_at=note.created_at,
        written_by=note.written_by,
        written_by_words=_words(note),
        status=note.status,
        facts=[FactOut(**fact) for fact in body.get("facts", [])],
        facts_removed=note.facts_removed,
        removed=list(body.get("removed", [])),
        unknowns=list(body.get("unknowns", [])),
        likely_cause=str(body.get("likely_cause", "")),
        risk=str(body.get("risk", "")),
        flags=[str(flag) for flag in note.flags],
        steps=note.steps,
        action=note.action,
        action_words=ACTION_WORDS[ActionKind(note.action)],
        action_target=note.action_target,
        action_refused=body.get("action_refused"),
        action_state=note.action_state,
        action_result=note.action_result,
        alert_state=db.get_one(m.Alert, note.alert_id).state,
        note_hash=note.note_hash,
        decision=DecisionOut(decision=answer[0].decision, by=answer[1], at=answer[0].decided_at)
        if answer
        else None,
        outcome=note.outcome,
        outcome_detail=note.outcome_detail,
        outcome_at=note.outcome_at,
    )


@router.get("/triage", response_model=list[NoteOut])
def notes(
    db: Db,
    _viewer: Annotated[Viewer, Depends(require(Action.ACK_ALERT))],
    state: str = "live",
) -> list[NoteOut]:
    """The notes of the alerts that are not resolved, or of the newest two hundred alerts."""
    query = (
        select(m.TriageNote)
        .join(m.Alert, m.Alert.id == m.TriageNote.alert_id)
        .order_by(m.TriageNote.id.desc())
        .limit(200)
    )
    if state == "live":
        query = query.where(m.Alert.state != "resolved")
    return [_out(db, note) for note in db.scalars(query)]


@router.get("/triage/{note_id}", response_model=NoteOut)
def one_note(
    note_id: int, db: Db, _viewer: Annotated[Viewer, Depends(require(Action.ACK_ALERT))]
) -> NoteOut:
    note = db.get(m.TriageNote, note_id)
    if note is None:
        raise not_found()
    return _out(db, note)


@router.post("/triage/{note_id}/decision", response_model=NoteOut)
def decide(
    note_id: int,
    answer: Answer,
    ctx: Ctx,
    db: Db,
    viewer: Annotated[Viewer, Depends(require(Action.APPROVE_ACTION))],
) -> NoteOut:
    note = db.get(m.TriageNote, note_id, with_for_update=True)
    if note is None:
        raise not_found()
    if note.action_state != ActionState.PROPOSED:
        raise conflict("This note has no action waiting for an answer.")
    if answer.note_hash != note.note_hash:
        raise conflict("The note changed after you read it. Read it again before you answer.")
    resolved = db.get_one(m.Alert, note.alert_id).state == AlertState.RESOLVED
    if resolved and answer.decision == "approve":
        # The action was proposed for a condition that is gone. Pausing an integration or
        # replaying a delivery for an alert that has cleared would be acting on old news.
        raise conflict("The alert has resolved. There is nothing left to approve.")
    now = ctx.clock.now()
    decision = Decision.APPROVED if answer.decision == "approve" else Decision.DECLINED
    db.add(
        m.Approval(
            note_id=note.id,
            decision=decision,
            decided_by=viewer.id,
            decided_at=now,
            note_hash=note.note_hash,
            evidence_shown=list(note.note.get("facts", [])),
        )
    )
    note.action_state = (
        ActionState.APPROVED if decision is Decision.APPROVED else ActionState.DECLINED
    )
    audit.record(
        db,
        now=now,
        actor_id=viewer.id,
        action=f"triage.{decision.value}",
        entity="triage_note",
        entity_id=note.id,
        after={"action": note.action, "target": note.action_target, "note_hash": note.note_hash},
    )
    if decision is Decision.APPROVED:
        # The worker runs it. The request only records the yes.
        jobs.enqueue(
            db,
            type="run_approved_action",
            now=now,
            payload={"note_id": note.id},
            dedupe_key=f"action:{note.id}",
            max_attempts=1,
        )
    db.commit()
    return _out(db, note)


@router.get("/ai/usage", response_model=Usage)
def usage(
    ctx: Ctx, db: Db, _viewer: Annotated[Viewer, Depends(require(Action.VIEW_SYSTEMS))]
) -> Usage:
    now = ctx.clock.now()
    today = local_day(now)
    start = day_start(today)
    budget = ctx.settings.model_daily_budget_cents
    spent = spent_today(db, now)
    calls = db.scalar(select(func.count()).select_from(m.ModelCall).where(m.ModelCall.at >= start))
    written = dict(
        db.execute(
            select(m.TriageNote.written_by, func.count())
            .where(m.TriageNote.created_at >= start)
            .group_by(m.TriageNote.written_by)
        ).all()
    )
    recent = db.scalars(select(m.ModelCall).order_by(m.ModelCall.id.desc()).limit(20)).all()
    return Usage(
        model=MODEL,
        key_set=key_is_real(ctx.settings.anthropic_api_key),
        day=today.isoformat(),
        budget_cents=budget,
        spent_cents=str(spent.quantize(Decimal("0.0001"))),
        percent=int(spent * 100 / budget) if budget else 0,
        calls_today=int(calls or 0),
        notes_by_model=int(written.get("model", 0)),
        notes_by_rules=int(written.get("rules", 0)),
        recent=[
            CallOut(
                at=call.at,
                purpose=call.purpose,
                subject=call.subject,
                step=call.step,
                outcome=call.outcome,
                error=call.error,
                input_tokens=call.input_tokens,
                output_tokens=call.output_tokens,
                cost_cents=str(call.cost_cents),
            )
            for call in recent
        ],
    )
