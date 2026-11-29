"""Alert rules are data. This module asks each rule what is wrong right now.

An alert opens when a condition appears and resolves itself when the condition clears. The
times of both are recorded. Each alert carries the owner, the backup and the runbook of its
rule, so the person who sees it knows whose it is and what to do.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any

import httpx2
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from callboard.context import Context
from callboard.db import models as m
from callboard.db.state import get_state, history_start
from callboard.domain.days import closed_days, day_close, local_day
from callboard.domain.terms import proper
from callboard.log import correlation_id, event
from callboard.queue.jobs import enqueue
from callboard.queue.worker import Run, handler
from callboard.trust.cells import GRACE

logger = logging.getLogger("callboard.alerts")

Firing = dict[str, tuple[str, dict[str, Any]]]  # subject -> title, detail
Check = Callable[[Session, dict[str, Any], datetime], Firing]
SNOOZE = timedelta(hours=24)  # after a person resolves an alert, how long it stays quiet
HISTORY_LOAD = timedelta(hours=1)  # how long the first load of history may take


def _integration_reconnect(db: Session, _threshold: dict[str, Any], _now: datetime) -> Firing:
    rows = db.scalars(select(m.Integration).where(m.Integration.state == "needs_reconnect"))
    return {
        row.kind: (
            f"{proper(row.kind)} needs to be reconnected",
            {"integration": row.kind, "last_error": row.last_error},
        )
        for row in rows
    }


def _job_failed(db: Session, threshold: dict[str, Any], now: datetime) -> Firing:
    rows = db.execute(
        text(
            """
            SELECT id, type, attempts, status, last_error FROM app.jobs
            WHERE (status = 'dead' AND finished_at > :since)
               OR (status = 'queued' AND attempts >= :attempts)
            """
        ),
        {"since": now - timedelta(hours=24), "attempts": int(threshold.get("attempts", 3))},
    )
    return {
        f"job:{row.id}": (
            f"The job {row.type} failed {row.attempts} times",
            {"job_id": row.id, "status": row.status, "error": row.last_error},
        )
        for row in rows
    }


def _schedule_missed(db: Session, _threshold: dict[str, Any], now: datetime) -> Firing:
    rows = db.execute(
        text(
            """
            SELECT s.name, s.window_minutes, s.job_type, last.ended_at AS last_good
            FROM app.schedules s
            LEFT JOIN LATERAL (
                SELECT max(r.ended_at) AS ended_at
                FROM app.job_runs r
                JOIN app.jobs j ON j.id = r.job_id
                WHERE r.status = 'ok' AND j.payload ->> 'schedule' = s.name
            ) last ON true
            WHERE s.enabled
              AND COALESCE(last.ended_at, (SELECT min(connected_at) FROM app.integrations))
                  < :now - make_interval(mins => s.window_minutes)
            """
        ),
        {"now": now},
    )
    return {
        f"schedule:{row.name}": (
            f"The schedule {row.name} has no good run inside its window",
            {
                "schedule": row.name,
                "window_minutes": row.window_minutes,
                "last_good_run": row.last_good.isoformat() if row.last_good else None,
            },
        )
        for row in rows
    }


def _data_stale(db: Session, threshold: dict[str, Any], now: datetime) -> Firing:
    limit = timedelta(minutes=int(threshold.get("posts_minutes", 30)))
    rows = db.execute(
        text(
            """
            SELECT a.platform, count(*) AS accounts, min(a.posts_complete_through) AS oldest
            FROM app.accounts a
            JOIN app.integrations i ON i.kind = a.platform
            WHERE COALESCE(a.posts_complete_through, i.connected_at) < :before
            GROUP BY a.platform
            """
        ),
        {"before": now - limit},
    )
    firing: Firing = {
        f"posts:{row.platform}": (
            f"Posting data for {proper(row.platform)} is stale",
            {
                "platform": row.platform,
                "accounts": row.accounts,
                "seen_through": row.oldest.isoformat() if row.oldest else None,
                "effect": "Today shows cannot confirm for these accounts.",
            },
        )
        for row in rows
    }
    stale = db.execute(
        text(
            """
            SELECT a.platform, count(DISTINCT f.account_id) AS accounts
            FROM app.figure_status f JOIN app.accounts a ON a.id = f.account_id
            WHERE f.kind = 'social' AND f.status = 'stale'
            GROUP BY a.platform
            """
        )
    )
    for row in stale:
        firing[f"social:{row.platform}"] = (
            f"Social figures for {proper(row.platform)} are stale",
            {"platform": row.platform, "accounts": row.accounts},
        )
    return firing


def _break_open(db: Session, threshold: dict[str, Any], now: datetime) -> Firing:
    rows = db.execute(
        text(
            """
            SELECT b.id, b.kind, b.day, b.sub_key, b.state, c.ref
            FROM app.reconciliation_breaks b JOIN app.creators c ON c.id = b.creator_id
            WHERE b.state = 'failed' OR (b.state <> 'closed' AND b.opened_at < :before)
            """
        ),
        {"before": now - timedelta(minutes=int(threshold.get("minutes", 30)))},
    )
    return {
        f"break:{row.id}": (
            f"{proper(row.kind)} for {row.ref} on {row.day} does not add up",
            {
                "break_id": row.id,
                "day": row.day.isoformat(),
                "state": row.state,
                "cell": row.sub_key,
            },
        )
        for row in rows
    }


def _statement_late(db: Session, _threshold: dict[str, Any], now: datetime) -> Firing:
    have = set(db.scalars(select(m.Statement.day).where(m.Statement.current)))
    first = history_start(db)
    connected = db.scalar(
        select(m.Integration.connected_at).where(m.Integration.kind == "subscriptions")
    )

    def due(day: date) -> datetime:
        normal = day_close(day) + GRACE
        # A day that had closed before the connection comes in with the history load. Give
        # that load an hour before calling its statement late.
        return max(normal, connected + HISTORY_LOAD) if connected else normal

    return {
        f"statement:{day}": (
            f"The statement for {day} is late",
            {"day": day.isoformat(), "due": due(day).isoformat()},
        )
        for day in closed_days(now, 3)
        if day >= first and day not in have and now >= due(day)
    }


def _queue_lag(db: Session, threshold: dict[str, Any], now: datetime) -> Firing:
    limit = timedelta(minutes=int(threshold.get("minutes", 10)))
    row = db.execute(
        text(
            "SELECT count(*) AS waiting, min(run_after) AS oldest FROM app.jobs "
            "WHERE status = 'queued' AND run_after < :before"
        ),
        {"before": now - limit},
    ).one()
    if not row.waiting:
        return {}
    return {
        "queue": (
            "The queue is falling behind",
            {"jobs_overdue": row.waiting, "oldest_due": row.oldest.isoformat()},
        )
    }


def _dead_letters(db: Session, threshold: dict[str, Any], _now: datetime) -> Firing:
    rows = db.execute(
        text(
            "SELECT source, count(*) AS waiting, min(created_at) AS oldest "
            "FROM app.dead_letters WHERE resolved_at IS NULL GROUP BY source"
        )
    ).all()
    if sum(row.waiting for row in rows) < int(threshold.get("count", 1)):
        return {}
    return {
        f"dead_letters:{row.source}": (
            f"{row.waiting} dead letter{'s' if row.waiting != 1 else ''} from {row.source}",
            {"source": row.source, "waiting": row.waiting, "oldest": row.oldest.isoformat()},
        )
        for row in rows
    }


def _token_expiring(db: Session, threshold: dict[str, Any], now: datetime) -> Firing:
    soon = now + timedelta(days=int(threshold.get("days", 7)))
    rows = db.scalars(select(m.Integration).where(m.Integration.credential_expires_at < soon))
    return {
        row.kind: (
            f"The credential for {proper(row.kind)} expires soon",
            {
                "integration": row.kind,
                "expires_at": row.credential_expires_at.isoformat()
                if row.credential_expires_at
                else None,
            },
        )
        for row in rows
    }


def _monitor_failed(db: Session, threshold: dict[str, Any], now: datetime) -> Firing:
    last = db.scalars(select(m.MonitorCheck).order_by(m.MonitorCheck.at.desc()).limit(1)).first()
    if last is None:
        return {}  # the monitor has never reported, so there is nothing to compare with yet
    silent = timedelta(minutes=int(threshold.get("silent_minutes", 45)))
    if not last.ok:
        failed = [c.get("name") for c in last.checks if not c.get("ok")]
        return {
            "monitor": ("The outside monitor failed", {"at": last.at.isoformat(), "failed": failed})
        }
    if now - last.at > silent:
        return {
            "monitor": (
                "The outside monitor has stopped reporting",
                {"last_report": last.at.isoformat()},
            )
        }
    return {}


def _sheet_drift(db: Session, _threshold: dict[str, Any], _now: datetime) -> Firing:
    state = get_state(db, "sheet") or {}
    count = int(str(state.get("difference_count") or 0))
    if count == 0:
        return {}
    named = state.get("differences")
    first = named[0] if isinstance(named, list) and named else {}
    return {
        "sheet": (
            f"The agency sheet differs from what was written in {count} "
            f"{'place' if count == 1 else 'places'}",
            {"count": count, "first": first, "checked_at": state.get("checked_at")},
        )
    }


def _statement_job_failed(db: Session, threshold: dict[str, Any], now: datetime) -> Firing:
    state = get_state(db, "statement_job")
    if not state:
        return {}  # the job has never reported, so there is nothing to compare with
    at = datetime.fromisoformat(str(state["at"]))
    if not state.get("ok"):
        return {
            "statement_job": (
                f"The statement job failed at the step: {state.get('step')}",
                {"step": state.get("step"), "detail": state.get("detail"), "at": state["at"]},
            )
        }
    silent = timedelta(hours=int(threshold.get("silent_hours", 26)))
    if now - at > silent:
        return {
            "statement_job": (
                "The statement job has not reported for more than a day",
                {"last_report": state["at"]},
            )
        }
    return {}


def _model_spend(db: Session, threshold: dict[str, Any], now: datetime) -> Firing:
    state = get_state(db, "model_spend") or {}
    if state.get("day") != local_day(now).isoformat():
        return {}  # nothing was spent today
    spent = Decimal(str(state.get("spent_cents") or "0"))
    budget = int(str(state.get("budget_cents") or 0))
    percent = int(threshold.get("percent", 80))
    if budget <= 0 or spent * 100 < budget * percent:
        return {}
    return {
        "today": (
            f"Model spend is at {int(spent * 100 / budget)} percent of the budget for today",
            {"spent_cents": str(spent), "budget_cents": budget, "day": state.get("day")},
        )
    }


CHECKS: dict[str, Check] = {
    "integration_reconnect": _integration_reconnect,
    "job_failed": _job_failed,
    "schedule_missed": _schedule_missed,
    "data_stale": _data_stale,
    "break_open": _break_open,
    "statement_late": _statement_late,
    "queue_lag": _queue_lag,
    "dead_letters": _dead_letters,
    "token_expiring": _token_expiring,
    "monitor_failed": _monitor_failed,
    "sheet_drift": _sheet_drift,
    "model_spend": _model_spend,
    "statement_job_failed": _statement_job_failed,
}


def evaluate(db: Session, now: datetime) -> list[m.Alert]:
    """Open what is newly wrong, refresh what is still wrong, resolve what has cleared.

    Returns the alerts that opened in this pass.
    """
    opened: list[m.Alert] = []
    rules = db.scalars(select(m.AlertRule).where(m.AlertRule.enabled)).all()
    for rule in rules:
        check = CHECKS.get(rule.key)
        if check is None:
            continue
        firing = check(db, rule.threshold, now)
        live = {
            alert.subject: alert
            for alert in db.scalars(
                select(m.Alert).where(m.Alert.rule_id == rule.id, m.Alert.state != "resolved")
            )
        }
        for subject, alert in live.items():
            if subject in firing:
                alert.title, alert.detail = firing[subject]
            else:
                alert.state = "resolved"
                alert.resolved_at = now  # resolved_by stays empty: the condition cleared itself
        for subject, (title, detail) in firing.items():
            if subject in live or _snoozed(db, rule.id, subject, now):
                continue
            alert = m.Alert(
                rule_id=rule.id,
                subject=subject,
                title=title,
                detail=detail,
                state="open",
                opened_at=now,
                correlation_id=correlation_id.get(),
            )
            db.add(alert)
            opened.append(alert)
    db.flush()
    return opened


def _snoozed(db: Session, rule_id: int, subject: str, now: datetime) -> bool:
    """A person closed this by hand a short while ago. Do not reopen it under them."""
    last = db.scalars(
        select(m.Alert.resolved_at)
        .where(
            m.Alert.rule_id == rule_id,
            m.Alert.subject == subject,
            m.Alert.resolved_by.is_not(None),
        )
        .order_by(m.Alert.resolved_at.desc())
        .limit(1)
    ).first()
    return last is not None and now - last < SNOOZE


def announce(ctx: Context, alerts: list[m.Alert]) -> None:
    """Alerts always show in the console. With ALERT_WEBHOOK_URL set they are also posted there."""
    url = ctx.settings.alert_webhook_url
    for alert in alerts:
        event(logger, "alert.opened", logging.WARNING, alert_id=alert.id, subject=alert.subject)
        if not url:
            continue
        try:
            httpx2.post(url, json={"text": f"Callboard alert: {alert.title}"}, timeout=5.0)
        except httpx2.HTTPError as exc:
            event(logger, "alert.webhook_failed", logging.WARNING, error=type(exc).__name__)


@handler("evaluate_alerts")
def evaluate_alerts(run: Run) -> None:
    now = run.now()
    opened = evaluate(run.db, now)
    run.rows_written += len(opened)
    # Each alert that opens gets a first triage note. The note is written by another job, so
    # a slow or failing model never holds up the evaluation of the rules.
    for alert in opened:
        enqueue(
            run.db,
            type="triage_alert",
            now=now,
            payload={"alert_id": alert.id},
            dedupe_key=f"triage:{alert.id}",
            max_attempts=2,
        )
    run.db.commit()
    announce(run.ctx, opened)
