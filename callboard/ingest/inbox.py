"""Webhook intake. Inbox first: the raw delivery is stored before anything is done with it."""

from __future__ import annotations

import hashlib
import hmac
import json
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import text

from callboard.context import Context
from callboard.log import correlation_id
from callboard.queue.jobs import enqueue

MAX_BODY = 512 * 1024
MAX_SKEW = timedelta(minutes=5)
SOURCES = ("subscriptions", "links")


@dataclass(frozen=True)
class Receipt:
    status: int
    outcome: str


def signature_matches(secret: str, timestamp: str, body: bytes, header: str) -> bool:
    """The vendor signs the timestamp and the body, so an old body cannot be sent as new."""
    scheme, _, given = header.partition("=")
    if scheme != "sha256" or not given:
        return False
    expected = hmac.new(secret.encode(), timestamp.encode() + b"." + body, hashlib.sha256)
    return hmac.compare_digest(expected.hexdigest(), given)


def _sent_at(timestamp: str) -> datetime | None:
    try:
        return datetime.fromtimestamp(int(timestamp), UTC)
    except (ValueError, OverflowError, OSError):
        return None


def receive(
    ctx: Context,
    *,
    source: str,
    delivery_id: str,
    timestamp: str,
    signature: str,
    body: bytes,
) -> Receipt:
    """Store one delivery and queue its processing. Answers fast and does no business work.

    The order matters. If the service stopped after the 200 and before the row was written,
    the vendor would believe we had the event and never send it again. So the row and the job
    are committed first, and only then does the caller answer.
    """
    now = ctx.clock.now()
    sent_at = _sent_at(timestamp)
    problem = None
    if not signature_matches(ctx.settings.webhook_secret, timestamp, body, signature):
        problem = "bad_signature"
    elif sent_at is None or abs(now - sent_at) > MAX_SKEW:
        problem = "stale_timestamp"

    digest = hashlib.sha256(body).hexdigest()
    with ctx.sessions.begin() as db:
        if problem:
            # Counted, but its payload is not kept and it takes no delivery id.
            db.execute(
                text(
                    """
                    INSERT INTO app.inbox
                        (source, delivery_id, payload, body_sha256, size, signature_ok,
                         received_at, error, correlation_id)
                    VALUES (:source, :delivery_id, NULL, :digest, :size, false, :now, :error,
                            :correlation_id)
                    """
                ),
                {
                    "source": source,
                    "delivery_id": delivery_id[:200],
                    "digest": digest,
                    "size": len(body),
                    "now": now,
                    "error": problem,
                    "correlation_id": correlation_id.get(),
                },
            )
            return Receipt(401, problem)

        try:
            payload: Any = json.loads(body)
        except ValueError:
            payload = None
        if not isinstance(payload, dict):
            # Signed by the vendor and still not an object. Keep it so a person can look.
            payload = {"unparsed": body.decode("utf-8", errors="replace")[:20_000]}
        inbox_id = db.execute(
            text(
                """
                INSERT INTO app.inbox
                    (source, delivery_id, payload, body_sha256, size, signature_ok, received_at,
                     correlation_id)
                VALUES (:source, :delivery_id, CAST(:payload AS jsonb), :digest, :size, true,
                        :now, :correlation_id)
                ON CONFLICT (source, delivery_id) WHERE signature_ok DO NOTHING
                RETURNING id
                """
            ),
            {
                "source": source,
                "delivery_id": delivery_id,
                "payload": json.dumps(payload),
                "digest": digest,
                "size": len(body),
                "now": now,
                "correlation_id": correlation_id.get(),
            },
        ).scalar()
        if inbox_id is None:
            db.execute(
                text(
                    """
                    UPDATE app.inbox SET duplicates = duplicates + 1
                    WHERE source = :source AND delivery_id = :delivery_id AND signature_ok
                    """
                ),
                {"source": source, "delivery_id": delivery_id},
            )
            return Receipt(200, "duplicate")
        enqueue(
            db,
            type="process_delivery",
            now=now,
            payload={"inbox_id": inbox_id, "source": source},
            dedupe_key=f"delivery:{inbox_id}",
        )
    return Receipt(200, "stored")
