"""The six actions a note may propose, and the only place where one of them runs.

Nothing here runs for the model. An action runs when a person with the right role approved
the note that proposes it, and the approval is for the note as it stands: its hash has to be
the hash of the note now. A follow up looks later at the alert and writes down whether its
condition cleared.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from datetime import datetime, timedelta

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.domain.terms import IntegrationState
from callboard.domain.triage import ActionKind, ActionState, Decision, Outcome
from callboard.ops import audit
from callboard.queue import jobs
from callboard.queue.worker import GiveUp, Run, handler
from callboard.trust import breaks

FOLLOW_UP_AFTER = timedelta(minutes=5)

Result = tuple[bool, str]  # whether it was done, and one sentence a person can read


def _retry_job(db: Session, key: str, now: datetime) -> Result:
    if key.isdigit() and jobs.replay(db, int(key), now=now):
        return True, "The job is queued again with its attempts reset."
    return False, "The job is not dead, so there was nothing to send round again."


def _replay_dead_letters(db: Session, key: str, now: datetime) -> Result:
    letters = db.scalars(
        select(m.DeadLetter).where(m.DeadLetter.source == key, m.DeadLetter.resolved_at.is_(None))
    ).all()
    queued = 0
    for letter in letters:
        match = re.fullmatch(r"inbox:(\d+)", letter.reference)
        if match is None:
            continue  # not a stored delivery: a person has to look at this one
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
        letter.replayed_at = letter.resolved_at = now
        queued += 1
    left = len(letters) - queued
    if queued == 0:
        return False, f"None of the {left} letters holds a stored delivery. They need a person."
    tail = f" {left} more need a person." if left else ""
    what = "delivery is" if queued == 1 else "deliveries are"
    return True, f"{queued} {what} queued for processing again.{tail}"


def _request_redelivery(db: Session, key: str, now: datetime) -> Result:
    row = db.get(m.ReconciliationBreak, int(key)) if key.isdigit() else None
    if row is None or row.state == "closed":
        return False, "The break is closed, so there is nothing to ask for."
    if breaks.reopen_failed(db, now, row.id):
        return True, "A new repair is queued for the day of the break."
    breaks.request_repairs(db, row.kind, now)
    return True, "The vendor is asked to send the events of that day again."


def _pause_integration(db: Session, key: str, now: datetime) -> Result:
    row = db.scalars(select(m.Integration).where(m.Integration.kind == key)).first()
    if row is None:
        return False, "There is no integration of that kind."
    before = row.state
    row.state = IntegrationState.PAUSED
    audit.record(
        db,
        now=now,
        actor_id=None,
        action="integration.pause",
        entity="integration",
        entity_id=key,
        before={"state": before},
        after={"state": IntegrationState.PAUSED.value},
    )
    return True, "The integration is paused. Reconnect it on the Systems page to resume."


def _ask_owner(db: Session, key: str, now: datetime) -> Result:
    row = db.scalars(select(m.Integration).where(m.Integration.kind == key)).first()
    if row is None:
        return False, "There is no integration of that kind."
    audit.record(
        db,
        now=now,
        actor_id=None,
        action="integration.owner_asked",
        entity="integration",
        entity_id=key,
        after={"owner_id": row.owner_id},
    )
    return True, "The owner of the integration is asked to reconnect it. The alert shows this."


EXECUTORS: dict[ActionKind, Callable[[Session, str, datetime], Result]] = {
    ActionKind.RETRY_JOB: _retry_job,
    ActionKind.REPLAY_DEAD_LETTERS: _replay_dead_letters,
    ActionKind.REQUEST_REDELIVERY: _request_redelivery,
    ActionKind.PAUSE_INTEGRATION: _pause_integration,
    ActionKind.ASK_OWNER_TO_RECONNECT: _ask_owner,
}


def approved(db: Session, note: m.TriageNote) -> bool:
    """True only for a yes that was given to this note as it stands now."""
    answer = db.scalars(select(m.Approval).where(m.Approval.note_id == note.id)).first()
    return (
        answer is not None
        and answer.decision == Decision.APPROVED
        and answer.note_hash == note.note_hash
    )


def execute(db: Session, note: m.TriageNote, now: datetime) -> Result:
    """Run the action of an approved note. Refuses everything else."""
    if note.action_state != ActionState.APPROVED or not approved(db, note):
        raise GiveUp("This note has no approval, so its action does not run.")
    kind = ActionKind(note.action)
    key = (note.action_target or "").partition(":")[2]
    done, said = EXECUTORS[kind](db, key, now)
    note.action_state = ActionState.DONE if done else ActionState.FAILED
    note.action_result = said
    audit.record(
        db,
        now=now,
        actor_id=None,
        action="triage.action",
        entity="triage_note",
        entity_id=note.id,
        after={"action": note.action, "target": note.action_target, "done": done},
    )
    return done, said


@handler("run_approved_action")
def run_approved_action(run: Run) -> None:
    note = run.db.get(m.TriageNote, int(run.job.payload["note_id"]), with_for_update=True)
    if note is None:
        raise GiveUp("There is no note with that id.")
    now = run.now()
    execute(run.db, note, now)
    jobs.enqueue(
        run.db,
        type="check_follow_up",
        now=now,
        run_after=now + FOLLOW_UP_AFTER,
        payload={"note_id": note.id},
        dedupe_key=f"follow_up:{note.id}",
    )
    run.rows_written += 1
    run.db.commit()


def follow_up(db: Session, note: m.TriageNote, now: datetime) -> Outcome:
    """Did the condition clear? An alert resolves itself when it does, so the alert knows."""
    alert = db.get(m.Alert, note.alert_id)
    cleared = alert is not None and alert.state == "resolved"
    note.outcome = Outcome.CLEARED if cleared else Outcome.NOT_CLEARED
    note.outcome_at = now
    if cleared:
        note.outcome_detail = "The alert resolved after the action."
    else:
        state = alert.state if alert else "gone"
        note.outcome_detail = f"The alert is still {state}. The action did not clear it yet."
    return Outcome(note.outcome)


@handler("check_follow_up")
def check_follow_up(run: Run) -> None:
    note = run.db.get(m.TriageNote, int(run.job.payload["note_id"]), with_for_update=True)
    if note is None:
        raise GiveUp("There is no note with that id.")
    follow_up(run.db, note, run.now())
    run.rows_written += 1
    run.db.commit()
