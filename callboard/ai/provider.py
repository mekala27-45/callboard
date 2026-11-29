"""The one door to the model.

Every call goes through `Model.call`. It checks that there is a real key and that the day has
budget left, refuses a request that still holds something the model must not see, makes the
call with a timeout and two retries, and writes the tokens and the cost to the ledger. When
any of that says no it raises `Unavailable` with one fixed word, and the caller falls back to
the rules.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any, Protocol

import httpx2
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from callboard.ai import redact
from callboard.ai.pricing import MODEL, cost_cents
from callboard.context import Context
from callboard.db import models as m
from callboard.domain.days import day_start, local_day
from callboard.log import correlation_id, event
from callboard.settings import Settings

logger = logging.getLogger("callboard.ai")

URL = "https://api.anthropic.com/v1/messages"
VERSION = "2023-06-01"
TIMEOUT_SECONDS = 30.0
RETRIES = 2
SPEND_KEY = "model_spend"

# The words a note may carry for why the rules wrote it.
NO_KEY = "no_key"
OVER_BUDGET = "over_budget"
MODEL_FAILED = "model_failed"
REDACTION_REFUSED = "redaction_refused"
STEPS_EXHAUSTED = "steps_exhausted"
BAD_NOTE = "bad_note"
CUT_OFF = "cut_off"

# Room for one answer, in tokens. By a rough count a whole note with eight facts and their
# evidence is about 2500. The first note written on the live site was cut off at 1200.
ANSWER_ROOM = 3000


class Unavailable(Exception):
    """The model cannot answer now. `reason` is one of the fixed words above."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class TransportError(Exception):
    """A call that did not come back with an answer. `kind` is ours, not the provider's."""

    def __init__(self, kind: str, *, retry: bool) -> None:
        super().__init__(kind)
        self.kind = kind
        self.retry = retry


@dataclass(frozen=True)
class Reply:
    content: list[dict[str, Any]]
    stop_reason: str
    input_tokens: int
    output_tokens: int


class Transport(Protocol):
    def send(self, body: dict[str, Any]) -> Reply: ...


def key_is_real(key: str | None) -> bool:
    """A placeholder typed into the host, such as the word none, is not a key."""
    return bool(key) and str(key).startswith("sk-ant-") and len(str(key)) >= 30


class AnthropicTransport:
    def __init__(self, key: str, client: httpx2.Client | None = None) -> None:
        self._key = key
        self._client = client or httpx2.Client(timeout=httpx2.Timeout(TIMEOUT_SECONDS))

    def send(self, body: dict[str, Any]) -> Reply:
        try:
            response = self._client.post(
                URL,
                json=body,
                headers={
                    "x-api-key": self._key,
                    "anthropic-version": VERSION,
                    "content-type": "application/json",
                },
            )
        except httpx2.TimeoutException:
            raise TransportError("timeout", retry=True) from None
        except httpx2.HTTPError:
            raise TransportError("unreachable", retry=True) from None
        status = response.status_code
        if status == 429:
            raise TransportError("rate_limited", retry=True)
        if status >= 500:
            raise TransportError("provider_error", retry=True)
        if status in (401, 403):
            raise TransportError("key_refused", retry=False)
        if status >= 400:
            raise TransportError("request_refused", retry=False)
        try:
            answer = response.json()
            usage = answer["usage"]
            return Reply(
                content=list(answer["content"]),
                stop_reason=str(answer["stop_reason"]),
                input_tokens=int(usage.get("input_tokens", 0))
                + int(usage.get("cache_creation_input_tokens") or 0)
                + int(usage.get("cache_read_input_tokens") or 0),
                output_tokens=int(usage.get("output_tokens", 0)),
            )
        except (KeyError, TypeError, ValueError):
            raise TransportError("unreadable_answer", retry=False) from None


def transport_for(settings: Settings) -> Transport | None:
    """The real transport when the host holds a real key, and nothing otherwise."""
    if not key_is_real(settings.anthropic_api_key):
        return None
    return AnthropicTransport(str(settings.anthropic_api_key))


def spent_today(db: Session, now: datetime) -> Decimal:
    start = day_start(local_day(now))
    total = db.scalar(
        select(func.coalesce(func.sum(m.ModelCall.cost_cents), 0)).where(m.ModelCall.at >= start)
    )
    return Decimal(total or 0)


def outgoing_text(system: str, tools: list[dict[str, Any]], messages: list[dict[str, Any]]) -> str:
    """Everything in a request that we wrote. What the model said earlier is left out: it
    never held anything it was not given, and its own block ids look like keys to a scanner."""
    parts = [system, json.dumps(tools)]
    for message in messages:
        if message.get("role") != "user":
            continue
        content = message.get("content")
        if isinstance(content, str):
            parts.append(content)
            continue
        for block in content or []:
            parts.append(json.dumps(block.get("content", block.get("text", ""))))
    return "\n".join(parts)


def _wait(seconds: float) -> None:
    threading.Event().wait(seconds)


class Model:
    def __init__(
        self,
        ctx: Context,
        transport: Transport | None,
        *,
        names: Callable[[], list[str]],
        pause: Callable[[float], None] | None = None,
    ) -> None:
        self.ctx = ctx
        self.transport = transport
        self.names = names
        self.pause = pause or _wait
        self.requests: list[dict[str, Any]] = []

    def ensure_available(self, db: Session, now: datetime) -> None:
        if self.transport is None:
            raise Unavailable(NO_KEY)
        if spent_today(db, now) >= self.ctx.settings.model_daily_budget_cents:
            raise Unavailable(OVER_BUDGET)

    def call(
        self,
        db: Session,
        *,
        purpose: str,
        subject: str,
        step: int,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
        max_tokens: int = ANSWER_ROOM,
    ) -> Reply:
        now = self.ctx.clock.now()
        self.ensure_available(db, now)
        assert self.transport is not None
        found = redact.findings(outgoing_text(system, tools, messages), self.names())
        if found:
            # Says what kind of thing was found, never the thing.
            event(logger, "ai.request_refused", logging.ERROR, subject=subject, found=found)
            self._ledger(now, purpose, subject, step, "refused", REDACTION_REFUSED, 0, None, 0)
            raise Unavailable(REDACTION_REFUSED)
        body = {
            "model": MODEL,
            "max_tokens": max_tokens,
            "system": system,
            "messages": messages,
            "tools": tools,
        }
        self.requests.append(body)
        started = time.monotonic()
        attempts = 0
        while True:
            attempts += 1
            try:
                reply = self.transport.send(body)
                break
            except TransportError as failed:
                if failed.retry and attempts <= RETRIES:
                    self.pause(2.0 * attempts)
                    continue
                elapsed = int((time.monotonic() - started) * 1000)
                event(logger, "ai.call_failed", logging.WARNING, subject=subject, kind=failed.kind)
                self._ledger(
                    now, purpose, subject, step, "failed", failed.kind, attempts, None, elapsed
                )
                raise Unavailable(MODEL_FAILED) from None
        elapsed = int((time.monotonic() - started) * 1000)
        if reply.stop_reason == "max_tokens":
            # The answer ran into the limit on its length. What arrived is a part of an
            # answer, and a part of a note can look whole: facts in place, cause, risk and
            # action missing. It was paid for, so it goes into the ledger with its cost.
            event(logger, "ai.answer_cut_off", logging.WARNING, subject=subject, step=step)
            self._ledger(now, purpose, subject, step, "failed", CUT_OFF, attempts, reply, elapsed)
            raise Unavailable(CUT_OFF)
        self._ledger(now, purpose, subject, step, "ok", None, attempts, reply, elapsed)
        return reply

    def _ledger(
        self,
        now: datetime,
        purpose: str,
        subject: str,
        step: int,
        outcome: str,
        error: str | None,
        attempts: int,
        reply: Reply | None,
        duration_ms: int,
    ) -> None:
        """In a transaction of its own. If the job around it fails, the spend is still known."""
        tokens_in = reply.input_tokens if reply else 0
        tokens_out = reply.output_tokens if reply else 0
        with self.ctx.sessions.begin() as ledger:
            ledger.add(
                m.ModelCall(
                    at=now,
                    purpose=purpose,
                    subject=subject,
                    model=MODEL,
                    step=step,
                    outcome=outcome,
                    error=error,
                    attempts=max(attempts, 1),
                    input_tokens=tokens_in,
                    output_tokens=tokens_out,
                    cost_cents=cost_cents(tokens_in, tokens_out),
                    duration_ms=duration_ms,
                    correlation_id=correlation_id.get(),
                )
            )
            ledger.flush()
            spent = spent_today(ledger, now)
            state = {
                "day": local_day(now).isoformat(),
                "spent_cents": str(spent),
                "budget_cents": self.ctx.settings.model_daily_budget_cents,
            }
            row = ledger.get(m.SystemState, SPEND_KEY)
            if row is None:
                ledger.add(m.SystemState(key=SPEND_KEY, value=state, updated_at=now))
            else:
                row.value, row.updated_at = state, now
