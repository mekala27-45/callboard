from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from callboard.context import Context
from callboard.ingest.inbox import MAX_BODY, SOURCES, receive
from callboard.web.errors import ApiError, not_found

router = APIRouter(tags=["webhooks"])


class Received(BaseModel):
    outcome: str


@router.post("/webhooks/{source}", response_model=Received)
async def webhook(source: str, request: Request) -> Received:
    """Vendors push here. The request is authenticated by its signature, not by a session."""
    if source not in SOURCES:
        raise not_found()
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise ApiError(415, "unsupported_media_type", "Send JSON.")
    declared = request.headers.get("content-length", "0")
    if declared.isdigit() and int(declared) > MAX_BODY:
        raise ApiError(413, "too_large", "The delivery is larger than this intake accepts.")
    body = await request.body()
    if len(body) > MAX_BODY:
        raise ApiError(413, "too_large", "The delivery is larger than this intake accepts.")
    delivery_id = request.headers.get("x-delivery-id", "")
    if not delivery_id:
        raise ApiError(400, "bad_request", "The X-Delivery-Id header is missing.")
    ctx: Context = request.app.state.ctx
    receipt = await run_in_threadpool(
        receive,
        ctx,
        source=source,
        delivery_id=delivery_id,
        timestamp=request.headers.get("x-timestamp", ""),
        signature=request.headers.get("x-signature", ""),
        body=body,
    )
    if receipt.status != 200:
        raise ApiError(receipt.status, "unauthorized", "The delivery was refused.")
    return Received(outcome=receipt.outcome)
