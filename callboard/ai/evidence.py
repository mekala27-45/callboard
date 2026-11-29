"""Evidence: the values a note may cite, and the tools that read them.

Every value has a reference, such as integration:youtube.state. A tool hands the model a set
of references with their values. The verifier later asks `stored` for the same reference and
compares. So the model can only be right about a value by quoting what it was given, and it
is checked against the database either way.

The tools only read. None of them returns a name, an email, a handle or text a person typed.
A line that came from a vendor or from a log is masked and cut where it starts to give
orders, and it is handed over as data.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from callboard.ai import redact
from callboard.db import models as m
from callboard.domain.triage import REFERENCE

RUNBOOKS = Path(__file__).resolve().parents[2] / "docs" / "runbooks"
SECTIONS = ("what-it-means", "check-first", "fix", "verify", "escalate")


def _text(value: Any) -> str:
    if value is None:
        return "none"
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%MZ")
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def _error_class(error: str | None) -> str:
    """The first word of a stored error is the name of its exception. That much is ours."""
    if not error:
        return "none"
    head = error.split(":", 1)[0].strip()
    return head if re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{0,60}", head) else "other"


def _alert(db: Session, key: str) -> dict[str, Any] | None:
    if not key.isdigit():
        return None
    row = db.execute(
        select(m.Alert, m.AlertRule.key, m.AlertRule.severity)
        .join(m.AlertRule, m.AlertRule.id == m.Alert.rule_id)
        .where(m.Alert.id == int(key))
    ).first()
    if row is None:
        return None
    alert, rule, severity = row
    return {
        "rule": rule,
        "severity": severity,
        "state": alert.state,
        "subject": alert.subject,
        "opened_at": alert.opened_at,
    }


def _integration(db: Session, key: str) -> dict[str, Any] | None:
    row = db.scalars(select(m.Integration).where(m.Integration.kind == key)).first()
    if row is None:
        return None
    return {
        "state": row.state,
        "consecutive_failures": row.consecutive_failures,
        "last_success_at": row.last_success_at,
        "last_attempt_at": row.last_attempt_at,
        "token_expires_at": row.token_expires_at,
        "throttled_until": row.throttled_until,
        "last_error_class": _error_class(row.last_error),
    }


def _run(db: Session, key: str) -> dict[str, Any] | None:
    row = db.get(m.JobRun, int(key)) if key.isdigit() else None
    if row is None:
        return None
    return {
        "status": row.status,
        "job_type": row.job_type,
        "attempt": row.attempt,
        "integration": row.integration,
        "ended_at": row.ended_at,
        "error_class": _error_class(row.error),
    }


def _job(db: Session, key: str) -> dict[str, Any] | None:
    row = db.get(m.Job, int(key)) if key.isdigit() else None
    if row is None:
        return None
    return {
        "type": row.type,
        "status": row.status,
        "attempts": row.attempts,
        "max_attempts": row.max_attempts,
        "integration": row.integration,
    }


def _dead_letters(db: Session, key: str) -> dict[str, Any] | None:
    row = db.execute(
        text(
            "SELECT count(*) AS waiting, min(created_at) AS oldest FROM app.dead_letters "
            "WHERE resolved_at IS NULL AND source = :source"
        ),
        {"source": key},
    ).one()
    return {"waiting": row.waiting, "oldest": row.oldest}


def _break(db: Session, key: str) -> dict[str, Any] | None:
    row = db.get(m.ReconciliationBreak, int(key)) if key.isdigit() else None
    if row is None:
        return None
    return {"kind": row.kind, "state": row.state, "day": row.day.isoformat()}


def _schedule(db: Session, key: str) -> dict[str, Any] | None:
    row = db.scalars(select(m.Schedule).where(m.Schedule.name == key)).first()
    if row is None:
        return None
    return {"job_type": row.job_type, "enabled": row.enabled, "next_run_at": row.next_run_at}


READERS: dict[str, Callable[[Session, str], dict[str, Any] | None]] = {
    "alert": _alert,
    "integration": _integration,
    "run": _run,
    "job": _job,
    "dead_letters": _dead_letters,
    "break": _break,
    "schedule": _schedule,
}


def read(db: Session, kind: str, key: str) -> dict[str, str]:
    """Every reference of one thing with its value as text. Empty when it does not exist."""
    reader = READERS.get(kind)
    fields = reader(db, key) if reader else None
    if not fields:
        return {}
    return {f"{kind}:{key}.{name}": _text(value) for name, value in fields.items()}


def stored(db: Session, ref: str) -> str | None:
    """The value behind one reference as it is now. This is what the verifier compares with."""
    match = REFERENCE.match(ref)
    if match is None:
        return None
    return read(db, match.group("kind"), match.group("key")).get(ref)


def exists(db: Session, target: str) -> bool:
    kind, _, key = target.partition(":")
    return bool(read(db, kind, key))


def runbook_section(runbook: str, section: str) -> str | None:
    """One section of a runbook. The text is ours, so it goes to the model as it is."""
    if section not in SECTIONS or not re.fullmatch(r"[a-z][a-z-]{1,40}", runbook):
        return None
    path = RUNBOOKS / f"{runbook}.md"
    if not path.is_file():
        return None
    wanted = section.replace("-", " ")
    lines: list[str] = []
    inside = False
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            inside = line[3:].strip().lower() == wanted
            continue
        if inside:
            lines.append(line)
    return "\n".join(lines).strip() or None


@dataclass
class Reading:
    """What one triage may read. The alert is fixed, so a tool cannot wander to another one."""

    db: Session
    alert_id: int
    runbook: str
    flags: set[str] = field(default_factory=set)
    shown: dict[str, str] = field(default_factory=dict)

    def _show(self, evidence: dict[str, str]) -> dict[str, str]:
        self.shown.update(evidence)
        return evidence

    def _line(self, value: str | None) -> str:
        line, ordered = redact.as_data(value)
        if ordered:
            self.flags.add("instruction_in_data")
        return line

    def read_alert(self, _args: dict[str, Any]) -> dict[str, Any]:
        alert = self.db.get(m.Alert, self.alert_id)
        return {
            "evidence": self._show(read(self.db, "alert", str(self.alert_id))),
            # The title is a sentence of ours, but a part of it can come from outside: the
            # step a job reported, the name of a schedule. So it is a line and no evidence.
            # For an alert whose cause is not in the queue, like a failed statement job, it
            # is the only place where the model can read what happened.
            "title_line": self._line(alert.title if alert else None),
        }

    def integration_state(self, args: dict[str, Any]) -> dict[str, Any]:
        kind = str(args.get("kind", ""))
        evidence = read(self.db, "integration", kind)
        if not evidence:
            return {"error": "There is no integration of that kind."}
        row = self.db.scalars(select(m.Integration).where(m.Integration.kind == kind)).one()
        return {"evidence": self._show(evidence), "last_error_line": self._line(row.last_error)}

    def recent_runs(self, args: dict[str, Any]) -> dict[str, Any]:
        query = select(m.JobRun.id).order_by(m.JobRun.id.desc())
        if args.get("job_type"):
            query = query.where(m.JobRun.job_type == str(args["job_type"]))
        if args.get("integration"):
            query = query.where(m.JobRun.integration == str(args["integration"]))
        limit = max(1, min(int(args.get("limit") or 5), 10))
        evidence: dict[str, str] = {}
        for run_id in self.db.scalars(query.limit(limit)):
            evidence.update(read(self.db, "run", str(run_id)))
        return {"evidence": self._show(evidence)}

    def read_run_log(self, args: dict[str, Any]) -> dict[str, Any]:
        run_id = str(args.get("run_id", ""))
        evidence = read(self.db, "run", run_id)
        if not evidence:
            return {"error": "There is no run with that id."}
        row = self.db.get(m.JobRun, int(run_id))
        return {
            "evidence": self._show(evidence),
            "log_line": self._line(row.error if row else None),
        }

    def read_job(self, args: dict[str, Any]) -> dict[str, Any]:
        job_id = str(args.get("job_id", ""))
        evidence = read(self.db, "job", job_id)
        if not evidence:
            return {"error": "There is no job with that id."}
        row = self.db.get(m.Job, int(job_id))
        return {
            "evidence": self._show(evidence),
            "last_error_line": self._line(row.last_error if row else None),
        }

    def read_break(self, args: dict[str, Any]) -> dict[str, Any]:
        evidence = read(self.db, "break", str(args.get("break_id", "")))
        if not evidence:
            return {"error": "There is no reconciliation break with that id."}
        return {"evidence": self._show(evidence)}

    def dead_letters(self, args: dict[str, Any]) -> dict[str, Any]:
        sources = (
            [str(args["source"])]
            if args.get("source")
            else list(
                self.db.scalars(
                    text(
                        "SELECT DISTINCT source FROM app.dead_letters "
                        "WHERE resolved_at IS NULL ORDER BY source"
                    )
                )
            )
        )
        evidence: dict[str, str] = {}
        reasons: list[str] = []
        for source in sources[:8]:
            evidence.update(read(self.db, "dead_letters", source))
            for reason in self.db.scalars(
                select(m.DeadLetter.reason)
                .where(m.DeadLetter.source == source, m.DeadLetter.resolved_at.is_(None))
                .order_by(m.DeadLetter.id.desc())
                .limit(2)
            ):
                reasons.append(self._line(reason))
        return {"evidence": self._show(evidence), "reason_lines": reasons}

    def read_runbook(self, args: dict[str, Any]) -> dict[str, Any]:
        section = str(args.get("section", ""))
        found = runbook_section(self.runbook, section)
        if found is None:
            return {"error": "The sections are: " + ", ".join(SECTIONS) + "."}
        return {"runbook_text": found}

    def use(self, name: str, args: dict[str, Any]) -> dict[str, Any]:
        tool = TOOLS.get(name)
        if tool is None:
            return {"error": "There is no tool with that name."}
        try:
            return tool(self, args)
        except (TypeError, ValueError):
            return {"error": "The input of this tool was not in the right form."}


TOOLS: dict[str, Callable[[Reading, dict[str, Any]], dict[str, Any]]] = {
    "read_alert": Reading.read_alert,
    "integration_state": Reading.integration_state,
    "recent_runs": Reading.recent_runs,
    "read_run_log": Reading.read_run_log,
    "read_job": Reading.read_job,
    "read_break": Reading.read_break,
    "dead_letters": Reading.dead_letters,
    "read_runbook": Reading.read_runbook,
}
