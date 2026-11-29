"""The HTTP face of the simulated vendors.

Social platforms are pulled: metrics and posts per account, paged, behind a bearer token and a
rate limit. The subscription platform and the link service push webhooks and offer a few
routes to ask for things again. The admin routes turn faults on and off.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import math
import secrets
import threading
from collections.abc import Callable, Iterator
from datetime import UTC, date, datetime, timedelta
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, FastAPI, Query, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, literal, select, tuple_
from sqlalchemy.orm import Session

from callboard.domain.days import day_close
from callboard.domain.terms import IntegrationKind, Platform
from callboard.settings import AGENCY_TZ
from callboard.upstream import faults, portal
from callboard.upstream.emitter import (
    Emitter,
    queue_click_replay,
    queue_delivery,
    queue_redelivery,
)
from callboard.upstream.faults import FaultKind, FaultRefused
from callboard.upstream.models import Delivery, Fault, SocialDay, Token, TruthClick, TruthPost
from callboard.upstream.simulator import Simulator, read_state
from callboard.upstream.statement import build_statement
from callboard.upstream.truth import as_utc
from callboard.world import client_secret_for

PAGE_SIZE = 50
REQUESTS_PER_MINUTE = 60
TOKEN_LIFETIME = timedelta(minutes=60)
MAX_REDELIVERY_IDS = 500
EPOCH = datetime(2000, 1, 1, tzinfo=UTC)

AdminGuard = Callable[[Request], str]


class VendorError(Exception):
    def __init__(
        self, status: int, code: str, message: str, headers: dict[str, str] | None = None
    ) -> None:
        super().__init__(message)
        self.status = status
        self.code = code
        self.message = message
        self.headers = headers or {}


class TokenRequest(BaseModel):
    grant_type: str
    client_id: str
    client_secret: str


class RedeliveryRequest(BaseModel):
    event_ids: list[str] = Field(min_length=1, max_length=MAX_REDELIVERY_IDS)


class ReplayRequest(BaseModel):
    day: date
    links: list[str] | None = None


class FaultRequest(BaseModel):
    integration: str
    kind: str
    strength: int = 2
    minutes: float = 5
    params: dict[str, Any] = Field(default_factory=dict)


def _encode(cursor: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(cursor).encode()).decode()


def _decode(cursor: str | None) -> dict[str, Any]:
    if not cursor:
        return {}
    try:
        value = json.loads(base64.urlsafe_b64decode(cursor.encode()))
    except ValueError as exc:
        raise VendorError(400, "bad_cursor", "The cursor is not one this service issued.") from exc
    if not isinstance(value, dict):
        raise VendorError(400, "bad_cursor", "The cursor is not one this service issued.")
    return value


def _fault_view(fault: Fault, now: datetime) -> dict[str, Any]:
    ended = min(fault.ends_at, fault.cleared_at) if fault.cleared_at else fault.ends_at
    return {
        "id": fault.id,
        "integration": fault.integration,
        "kind": fault.kind,
        "strength": fault.strength,
        "params": fault.params,
        "starts_at": as_utc(fault.starts_at),
        "ends_at": as_utc(ended),
        "active": fault.starts_at <= now < ended,
        "created_by": fault.created_by,
    }


router = APIRouter()
_windows: dict[tuple[str, int], int] = {}
_windows_lock = threading.Lock()


def get_simulator(request: Request) -> Simulator:
    simulator: Simulator = request.app.state.sim
    return simulator


Sim = Annotated[Simulator, Depends(get_simulator)]


def session(sim: Sim) -> Iterator[Session]:
    with sim.sessions() as db:
        yield db


Db = Annotated[Session, Depends(session)]


def admin(request: Request) -> str:
    guard: AdminGuard = request.app.state.admin_guard
    return guard(request)


Admin = Annotated[str, Depends(admin)]


Active = dict[FaultKind, Fault]


def available(on: Active) -> None:
    if FaultKind.DOWNTIME in on:
        raise VendorError(503, "unavailable", "Service unavailable.", {"Retry-After": "30"})
    storm = on.get(FaultKind.RATE_LIMIT_STORM)
    if storm:
        wait = str(20 * storm.strength)
        raise VendorError(429, "rate_limited", "Too many requests.", {"Retry-After": wait})


def authorised(
    sim: Simulator, request: Request, db: Session, integration: str
) -> tuple[datetime, Active]:
    """Every vendor route passes here: is the service up, is the token good, is there quota.

    Returns the time and the faults that are on, so a route asks for them once.
    """
    now = sim.clock.now()
    on = faults.active_all(db, integration, now)
    available(on)
    scheme, _, raw = request.headers.get("Authorization", "").partition(" ")
    if scheme.lower() != "bearer" or not raw:
        raise VendorError(401, "invalid_token", "A bearer token is required.")
    token = db.get(Token, hashlib.sha256(raw.encode()).hexdigest())
    if (
        token is None
        or token.revoked
        or token.expires_at <= now
        or token.integration != integration
    ):
        raise VendorError(401, "invalid_token", "The token is expired or not valid here.")
    window = int(now.timestamp()) // 60
    with _windows_lock:
        for key in [key for key in _windows if key[1] != window]:
            del _windows[key]
        used = _windows.get((token.token_hash, window), 0) + 1
        _windows[(token.token_hash, window)] = used
    if used > REQUESTS_PER_MINUTE:
        wait = 60 - int(now.timestamp()) % 60
        raise VendorError(429, "rate_limited", "Too many requests.", {"Retry-After": str(wait)})
    return now, on


def fail_page(on: Active, page: int) -> None:
    fault = on.get(FaultKind.PARTIAL_FAILURE)
    if fault and page == int(fault.params.get("page", 2)):
        raise VendorError(500, "internal", "Something went wrong.")


def account_on(sim: Simulator, platform: str, ref: str) -> None:
    account = sim.account_by_ref.get(ref)
    if platform not in {p.value for p in Platform}:
        raise VendorError(404, "not_found", "No such platform.")
    if account is None or account.platform != platform:
        raise VendorError(404, "not_found", "No such account.")


def agency_zone(tz: str) -> None:
    if tz != AGENCY_TZ:
        raise VendorError(400, "unsupported_timezone", f"Reports are offered in {AGENCY_TZ}.")


@router.get("/health")
def health(sim: Sim) -> dict[str, str]:
    return {"status": "ok", "now": as_utc(sim.clock.now())}


@router.post("/oauth/token")
def issue_token(body: TokenRequest, sim: Sim, db: Db) -> dict[str, Any]:
    now = sim.clock.now()
    if body.client_id not in {kind.value for kind in IntegrationKind}:
        raise VendorError(401, "invalid_client", "Unknown client.")
    on = faults.active_all(db, body.client_id, now)
    available(on)
    expected = client_secret_for(sim.settings.machine_token, body.client_id)
    refused = on.get(FaultKind.TOKEN_EXPIRY)
    if (
        body.grant_type != "client_credentials"
        or not hmac.compare_digest(body.client_secret, expected)
        or (refused is not None and refused.strength >= 2)
    ):
        raise VendorError(401, "invalid_client", "The client credentials were refused.")
    raw = secrets.token_urlsafe(32)
    db.add(
        Token(
            token_hash=hashlib.sha256(raw.encode()).hexdigest(),
            integration=body.client_id,
            expires_at=now + TOKEN_LIFETIME,
            revoked=False,
        )
    )
    db.commit()
    return {
        "access_token": raw,
        "token_type": "bearer",
        "expires_in": int(TOKEN_LIFETIME.total_seconds()),
    }


@router.get("/social/v1/{platform}/accounts/{ref}/metrics")
def metrics(
    platform: str,
    ref: str,
    request: Request,
    sim: Sim,
    db: Db,
    first: Annotated[date, Query(alias="from")],
    last: Annotated[date, Query(alias="to")],
    tz: str = "UTC",
    cursor: str | None = None,
) -> dict[str, Any]:
    now, on = authorised(sim, request, db, platform)
    account_on(sim, platform, ref)
    agency_zone(tz)
    position = _decode(cursor)
    page = int(position.get("page", 1))
    fail_page(on, page)
    query = select(SocialDay).where(
        SocialDay.account_ref == ref, SocialDay.day.between(first, last)
    )
    if "after" in position:
        query = query.where(SocialDay.day > date.fromisoformat(position["after"]))
    rows = [
        row
        for row in db.scalars(query.order_by(SocialDay.day).limit(PAGE_SIZE + 1))
        if day_close(row.day) <= now  # a day is reported once it has closed
    ]
    more = len(rows) > PAGE_SIZE
    rows = rows[:PAGE_SIZE]
    next_cursor = _encode({"page": page + 1, "after": rows[-1].day.isoformat()}) if more else None
    dropping = on.get(FaultKind.DROPS)
    if dropping:
        rows = [r for r in rows if not faults.hits(dropping, f"{ref}|{r.day}")]
    changed = FaultKind.SCHEMA_CHANGE in on
    data = [
        {
            "date": row.day.isoformat(),
            "follower_count": row.followers,
            "view_count": str(row.views),
            "likes": row.likes,
        }
        if changed
        else {
            "day": row.day.isoformat(),
            "followers": row.followers,
            "views": row.views,
            "likes": row.likes,
        }
        for row in rows
    ]
    return {"data": data, "next_cursor": next_cursor, "tz": tz, "as_of": as_utc(now)}


@router.get("/social/v1/{platform}/accounts/{ref}/posts")
def posts(
    platform: str,
    ref: str,
    request: Request,
    sim: Sim,
    db: Db,
    since: datetime | None = None,
    cursor: str | None = None,
) -> dict[str, Any]:
    now, on = authorised(sim, request, db, platform)
    account_on(sim, platform, ref)
    position = _decode(cursor)
    page = int(position.get("page", 1))
    fail_page(on, page)
    after_at = datetime.fromisoformat(position["at"]) if "at" in position else (since or EPOCH)
    after_id = str(position.get("id", ""))
    rows = list(
        db.scalars(
            select(TruthPost)
            .where(
                TruthPost.account_ref == ref,
                TruthPost.published_at <= now,
                tuple_(TruthPost.published_at, TruthPost.id)
                > tuple_(literal(after_at), literal(after_id)),
            )
            .order_by(TruthPost.published_at, TruthPost.id)
            .limit(PAGE_SIZE + 1)
        )
    )
    more = len(rows) > PAGE_SIZE
    rows = rows[:PAGE_SIZE]
    last_at, last_id = (rows[-1].published_at, rows[-1].id) if rows else (after_at, after_id)
    # The page number counts within one pull and starts again once the pull has drained.
    resume = {"at": last_at.isoformat(), "id": last_id, "page": page + 1 if more else 1}
    if page > 1 and after_id and FaultKind.DUPLICATES in on:
        repeated = db.get(TruthPost, after_id)
        if repeated is not None:
            rows.insert(0, repeated)  # pages overlap by one item
    changed = FaultKind.SCHEMA_CHANGE in on
    data = [
        {"post_id": row.id, "kind": row.format, "published": int(row.published_at.timestamp())}
        if changed
        else {"id": row.id, "format": row.format, "published_at": as_utc(row.published_at)}
        for row in rows
    ]
    return {"data": data, "cursor": _encode(resume), "has_more": more, "as_of": as_utc(now)}


@router.post("/subscriptions/v1/redeliveries", status_code=202)
def redeliver(body: RedeliveryRequest, request: Request, sim: Sim, db: Db) -> dict[str, Any]:
    authorised(sim, request, db, "subscriptions")
    accepted, unknown = queue_redelivery(db, sim, body.event_ids)
    db.commit()
    return {"accepted": accepted, "unknown": unknown}


@router.get("/subscriptions/v1/statements/{day}")
def statement(day: date, request: Request, sim: Sim, db: Db, tz: str = "UTC") -> PlainTextResponse:
    now, on = authorised(sim, request, db, "subscriptions")
    agency_zone(tz)
    if now < faults.publish_time(db, day):
        raise VendorError(404, "not_published", "The statement for this day is not out yet.")
    changed = FaultKind.SCHEMA_CHANGE in on
    text = build_statement(db, day, tz, shape="v2" if changed else "v1")
    return PlainTextResponse(text, media_type="text/csv")


@router.get("/links/v1/summary")
def link_summary(
    request: Request, sim: Sim, db: Db, day: date, tz: str = "UTC", cursor: str | None = None
) -> dict[str, Any]:
    now, on = authorised(sim, request, db, "links")
    agency_zone(tz)
    if day_close(day) > now:
        raise VendorError(404, "not_ready", "The day has not closed yet.")
    position = _decode(cursor)
    page = int(position.get("page", 1))
    fail_page(on, page)
    links = sorted(
        ref
        for ref, creator in sim.creator_of_account.items()
        if creator.start_date <= day and ref > str(position.get("after", ""))
    )
    more = len(links) > PAGE_SIZE
    links = links[:PAGE_SIZE]
    counted = dict(
        db.execute(
            select(TruthClick.link_ref, func.count())
            .where(TruthClick.day == day, TruthClick.link_ref.in_(links))
            .group_by(TruthClick.link_ref)
        ).all()
    )
    changed = FaultKind.SCHEMA_CHANGE in on
    data = [
        {"link_id": ref, "total": str(counted.get(ref, 0))}
        if changed
        else {"link": ref, "clicks": counted.get(ref, 0)}
        for ref in links
    ]
    next_cursor = _encode({"page": page + 1, "after": links[-1]}) if more else None
    return {
        "data": data,
        "next_cursor": next_cursor,
        "day": day.isoformat(),
        "tz": tz,
        "as_of": as_utc(now),
    }


@router.post("/links/v1/replays", status_code=202)
def replay(body: ReplayRequest, request: Request, sim: Sim, db: Db) -> dict[str, Any]:
    authorised(sim, request, db, "links")
    accepted = queue_click_replay(db, sim, body.day, body.links)
    db.commit()
    return {"accepted": accepted}


@router.get("/admin/faults")
def list_faults(_actor: Admin, sim: Sim, db: Db) -> dict[str, Any]:
    now = sim.clock.now()
    rows = db.scalars(select(Fault).order_by(Fault.id.desc()).limit(50)).all()
    return {
        "faults": [_fault_view(row, now) for row in rows],
        "kinds": {kind.value: sorted(faults.APPLIES_TO[kind]) for kind in FaultKind},
        "max_minutes": faults.MAX_MINUTES,
    }


@router.post("/admin/faults", status_code=201)
def start_fault(body: FaultRequest, actor: Admin, sim: Sim, db: Db) -> dict[str, Any]:
    now = sim.clock.now()
    try:
        fault = faults.open_fault(
            db,
            integration=body.integration,
            kind=body.kind,
            strength=body.strength,
            minutes=body.minutes,
            params=body.params,
            now=now,
            created_by=actor,
        )
    except FaultRefused as exc:
        raise VendorError(422, "fault_refused", str(exc)) from exc
    db.commit()
    return _fault_view(fault, now)


@router.delete("/admin/faults/{fault_id}")
def stop_fault(fault_id: int, _actor: Admin, sim: Sim, db: Db) -> dict[str, Any]:
    now = sim.clock.now()
    fault = faults.clear_fault(db, fault_id, now)
    if fault is None:
        raise VendorError(404, "not_found", "No such fault.")
    db.commit()
    return _fault_view(fault, now)


@router.get("/admin/state")
def state(_actor: Admin, sim: Sim, db: Db) -> dict[str, Any]:
    now = sim.clock.now()
    pending = db.scalar(
        select(func.count()).select_from(Delivery).where(Delivery.status == "pending")
    )
    failed = db.scalar(
        select(func.count()).select_from(Delivery).where(Delivery.status == "failed")
    )
    tick = read_state(db, "emitter_tick") or {}
    seconds = None
    if "at" in tick:
        seconds = math.floor((now - datetime.fromisoformat(str(tick["at"]))).total_seconds())
    return {
        "now": as_utc(now),
        "world": read_state(db, "world"),
        "deliveries_pending": pending,
        "deliveries_failed": failed,
        "seconds_since_emitter_tick": seconds,
    }


class ResendRequest(BaseModel):
    source: Literal["subscriptions", "links"]
    count: int = Field(default=5, ge=1, le=20)


@router.post("/admin/resend", status_code=202)
def resend(body: ResendRequest, _actor: Admin, sim: Sim, db: Db) -> dict[str, int]:
    """Send the newest deliveries again under their old ids, the way a vendor retries after
    a timeout that never happened. A drill uses it so the console has duplicates to count
    without waiting for the next sale."""
    now = sim.clock.now()
    newest = db.scalars(
        select(Delivery)
        .where(Delivery.source == body.source, Delivery.status == "sent")
        .order_by(Delivery.id.desc())
        .limit(body.count)
    ).all()
    for sent in newest:
        queue_delivery(
            db,
            source=sent.source,
            kind=sent.kind,
            shape=sent.shape,
            events=sent.events,
            due_at=now,
            delivery_id=sent.delivery_id,
        )
    db.commit()
    return {"queued": len(newest)}


@router.post("/admin/tick")
def tick(_actor: Admin, sim: Sim) -> dict[str, int]:
    """Run the emitter once now, so a drill does not wait for the next turn of the loop."""
    return Emitter(sim).tick()


def create_upstream_app(sim: Simulator, admin_guard: AdminGuard) -> FastAPI:
    app = FastAPI(title="Upstream simulator", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.sim = sim
    app.state.admin_guard = admin_guard

    @app.exception_handler(VendorError)
    async def _vendor_error(_request: Request, exc: VendorError) -> JSONResponse:
        return JSONResponse(
            {"error": exc.code, "message": exc.message}, status_code=exc.status, headers=exc.headers
        )

    app.include_router(router)
    app.include_router(portal.router)
    return app
