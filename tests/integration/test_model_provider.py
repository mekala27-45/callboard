"""The door to the model: the wire format, the retries and the ledger. No test calls out."""

from __future__ import annotations

import json
import logging
from typing import Any

import httpx2
import pytest
from sqlalchemy import select

from callboard.ai import provider
from callboard.ai.provider import AnthropicTransport, Model, Reply, TransportError, Unavailable
from callboard.context import Context
from callboard.db import models as m

pytestmark = pytest.mark.integration

KEY = "sk-ant-" + "k" * 40
ANSWER = {
    "content": [{"type": "text", "text": "ok"}],
    "stop_reason": "end_turn",
    "usage": {"input_tokens": 120, "output_tokens": 8, "cache_read_input_tokens": 30},
}


def transport(handler: Any) -> AnthropicTransport:
    return AnthropicTransport(KEY, client=httpx2.Client(transport=httpx2.MockTransport(handler)))


def test_a_call_goes_to_the_messages_address_with_the_key_in_a_header_only() -> None:
    seen: list[httpx2.Request] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return httpx2.Response(200, json=ANSWER)

    reply = transport(answer).send({"model": "m", "max_tokens": 5, "messages": []})
    assert reply == Reply(
        content=[{"type": "text", "text": "ok"}],
        stop_reason="end_turn",
        input_tokens=150,
        output_tokens=8,
    )
    (request,) = seen
    assert str(request.url) == "https://api.anthropic.com/v1/messages" and request.method == "POST"
    assert request.headers["x-api-key"] == KEY
    assert request.headers["anthropic-version"] == "2023-06-01"
    assert KEY not in request.content.decode()


@pytest.mark.parametrize(
    ("status", "kind", "retry"),
    [
        (429, "rate_limited", True),
        (500, "provider_error", True),
        (529, "provider_error", True),
        (401, "key_refused", False),
        (403, "key_refused", False),
        (400, "request_refused", False),
    ],
)
def test_a_refusal_becomes_one_of_our_own_words_and_says_whether_to_try_again(
    status: int, kind: str, retry: bool
) -> None:
    said = {"type": "error", "error": {"message": f"your key {KEY} is no good"}}
    with pytest.raises(TransportError) as failed:
        transport(lambda _request: httpx2.Response(status, json=said)).send({})
    assert (failed.value.kind, failed.value.retry) == (kind, retry)
    assert KEY not in str(failed.value) and "no good" not in str(failed.value)


def test_a_timeout_and_an_answer_that_cannot_be_read_have_their_own_words() -> None:
    def slow(request: httpx2.Request) -> httpx2.Response:
        raise httpx2.ReadTimeout("too slow", request=request)

    with pytest.raises(TransportError) as timed_out:
        transport(slow).send({})
    assert (timed_out.value.kind, timed_out.value.retry) == ("timeout", True)
    with pytest.raises(TransportError) as garbled:
        transport(lambda _request: httpx2.Response(200, json={"content": []})).send({})
    assert (garbled.value.kind, garbled.value.retry) == ("unreadable_answer", False)


class Flaky:
    def __init__(self, *outcomes: Reply | TransportError) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def send(self, _body: dict[str, Any]) -> Reply:
        outcome = self.outcomes[self.calls]
        self.calls += 1
        if isinstance(outcome, TransportError):
            raise outcome
        return outcome


def call(model: Model, ctx: Context) -> Reply:
    with ctx.sessions() as db:
        return model.call(
            db,
            purpose="triage",
            subject="alert:1",
            step=1,
            system="s",
            messages=[{"role": "user", "content": "Alert 1 has opened."}],
            tools=[],
        )


def ledger(ctx: Context) -> list[tuple[str, str | None, int]]:
    with ctx.sessions() as db:
        rows = db.scalars(select(m.ModelCall).order_by(m.ModelCall.id)).all()
        return [(row.outcome, row.error, row.attempts) for row in rows]


def test_a_call_is_tried_three_times_at_most_and_the_ledger_says_how_it_ended(
    ctx: Context, caplog: pytest.LogCaptureFixture
) -> None:
    good = Reply(content=[], stop_reason="end_turn", input_tokens=100, output_tokens=10)
    busy = TransportError("provider_error", retry=True)
    naps: list[float] = []

    second_try = Model(ctx, Flaky(busy, busy, good), names=list, pause=naps.append)
    assert call(second_try, ctx) == good
    assert naps == [2.0, 4.0]

    gives_up = Flaky(busy, busy, busy, good)
    with caplog.at_level(logging.WARNING), pytest.raises(Unavailable) as fell:
        call(Model(ctx, gives_up, names=list, pause=naps.append), ctx)
    assert fell.value.reason == provider.MODEL_FAILED and gives_up.calls == 3

    refused = Flaky(TransportError("key_refused", retry=False), good)
    with pytest.raises(Unavailable):
        call(Model(ctx, refused, names=list, pause=naps.append), ctx)
    assert refused.calls == 1  # a refused key is not tried again

    assert ledger(ctx) == [
        ("ok", None, 3),
        ("failed", "provider_error", 3),
        ("failed", "key_refused", 1),
    ]
    with ctx.sessions() as db:
        state = db.get(m.SystemState, provider.SPEND_KEY)
        assert state is not None and state.value["spent_cents"] == "0.001500"
    assert "ai.call_failed" in caplog.text


def test_without_a_real_key_there_is_no_transport_and_nothing_is_called(ctx: Context) -> None:
    assert provider.transport_for(ctx.settings) is None
    with pytest.raises(Unavailable) as fell:
        call(Model(ctx, None, names=list), ctx)
    assert fell.value.reason == provider.NO_KEY and ledger(ctx) == []


def test_the_request_holds_the_model_and_nothing_about_the_key(ctx: Context) -> None:
    sent: list[dict[str, Any]] = []

    class Keeps:
        def send(self, body: dict[str, Any]) -> Reply:
            sent.append(body)
            return Reply(content=[], stop_reason="end_turn", input_tokens=1, output_tokens=1)

    call(Model(ctx, Keeps(), names=list), ctx)
    assert sent[0]["model"] == "claude-haiku-5-5" and sent[0]["max_tokens"] == 3000
    assert "sk-ant" not in json.dumps(sent)
