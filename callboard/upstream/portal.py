"""The partner portal of the subscription platform: a sign in page and a list of statements.

Some vendors have no interface for a file, only a page a person signs in to. This is that
page. A browser job signs in with the service login, downloads the newest statement and hands
it to the console. The password of the service login is the machine token of this deployment,
so the job needs no secret of its own.

The portal change fault is what such a page does to a job one morning. At strength 1 the
download arrives cut off, without its trailer line. From strength 2 the page itself changes:
the labels and the link names are different, as after a redesign.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterator
from datetime import date, datetime, timedelta
from html import escape
from typing import Annotated
from urllib.parse import parse_qs

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from callboard.domain.days import local_day
from callboard.settings import AGENCY_TZ
from callboard.upstream import faults
from callboard.upstream.faults import FaultKind
from callboard.upstream.simulator import Simulator
from callboard.upstream.statement import build_statement

router = APIRouter(prefix="/portal")

LOGIN = "service"
COOKIE = "portal_session"
SESSION = timedelta(minutes=30)
LISTED_DAYS = 7
NOTICE = "<p>Simulated vendor. Demo data. Fictional agency.</p>"


def _sim(request: Request) -> Simulator:
    sim: Simulator = request.app.state.sim
    return sim


Sim = Annotated[Simulator, Depends(_sim)]


def _session(sim: Sim) -> Iterator[Session]:
    with sim.sessions() as db:
        yield db


Db = Annotated[Session, Depends(_session)]


def _sign(sim: Simulator, expires: int) -> str:
    key = sim.settings.machine_token.encode()
    return hmac.new(key, f"portal:{expires}".encode(), hashlib.sha256).hexdigest()


def _signed_in(request: Request, sim: Simulator, now: datetime) -> bool:
    expires, _, signature = request.cookies.get(COOKIE, "").partition(".")
    if not expires.isdigit() or int(expires) < int(now.timestamp()):
        return False
    return hmac.compare_digest(signature, _sign(sim, int(expires)))


def _page(title: str, body: str, status: int = 200) -> HTMLResponse:
    html = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{escape(title)}</title></head><body><main><h1>{escape(title)}</h1>"
        f"{NOTICE}{body}</main></body></html>"
    )
    return HTMLResponse(html, status_code=status)


def _strength(db: Session, now: datetime) -> int:
    fault = faults.active(db, "subscriptions", FaultKind.PORTAL_CHANGE, now)
    return int(fault.strength) if fault else 0


def _root(request: Request) -> str:
    return str(request.scope.get("root_path", ""))


@router.get("", response_class=HTMLResponse)
def sign_in_page(request: Request, sim: Sim, db: Db, failed: int = 0) -> HTMLResponse:
    changed = _strength(db, sim.clock.now()) >= 2
    login, password, button = (
        ("Account ID", "Passphrase", "Continue") if changed else ("Login", "Password", "Sign in")
    )
    note = '<p role="alert">That login and password do not match.</p>' if failed else ""
    form = (
        f'{note}<form method="post" action="{_root(request)}/portal/session">'
        f'<p><label for="login">{login}</label> '
        '<input id="login" name="login" autocomplete="username" required></p>'
        f'<p><label for="password">{password}</label> '
        '<input id="password" name="password" type="password" '
        'autocomplete="current-password" required></p>'
        f'<p><button type="submit">{button}</button></p></form>'
    )
    return _page("Partner portal", form, 401 if failed else 200)


@router.post("/session")
async def sign_in(request: Request, sim: Sim) -> Response:
    # The form is read by hand. Two fields do not need a form parsing library.
    fields = parse_qs((await request.body()).decode("utf-8", errors="replace"))
    login = fields.get("login", [""])[0]
    password = fields.get("password", [""])[0]
    expected = sim.settings.machine_token
    good = hmac.compare_digest(login.encode(), LOGIN.encode()) and hmac.compare_digest(
        password.encode(), expected.encode()
    )
    if not good:
        return RedirectResponse(f"{_root(request)}/portal?failed=1", status_code=303)
    expires = int((sim.clock.now() + SESSION).timestamp())
    answer = RedirectResponse(f"{_root(request)}/portal/statements", status_code=303)
    answer.set_cookie(
        COOKIE,
        f"{expires}.{_sign(sim, expires)}",
        max_age=int(SESSION.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=sim.settings.secure_cookies,
        path=f"{_root(request)}/portal",
    )
    return answer


def published(db: Session, now: datetime) -> list[date]:
    """The newest statements that are out, newest first."""
    today = local_day(now)
    days = [today - timedelta(days=back) for back in range(1, LISTED_DAYS + 1)]
    return [day for day in days if now >= faults.publish_time(db, day)]


@router.get("/statements", response_model=None)
def statements(request: Request, sim: Sim, db: Db) -> Response:
    now = sim.clock.now()
    if not _signed_in(request, sim, now):
        return RedirectResponse(f"{_root(request)}/portal", status_code=303)
    changed = _strength(db, now) >= 2
    days = published(db, now)
    if not days:
        return _page("Statements", "<p>No statement is out yet.</p>")
    items = []
    for day in days:
        href = f"{_root(request)}/portal/statements/{day}/download"
        # After the redesign the link no longer says which day it is for.
        name = "Export CSV" if changed else f"Download the statement for {day}"
        items.append(f'<li>{day} <a href="{href}">{name}</a></li>')
    return _page("Statements", "<ul>" + "".join(items) + "</ul>")


@router.get("/statements/{day}/download", response_model=None)
def download(day: date, request: Request, sim: Sim, db: Db) -> Response:
    now = sim.clock.now()
    if not _signed_in(request, sim, now):
        return RedirectResponse(f"{_root(request)}/portal", status_code=303)
    if day not in published(db, now):
        return _page("Statements", "<p>There is no statement for that day.</p>", 404)
    cut_off = _strength(db, now) >= 1
    body = build_statement(db, day, AGENCY_TZ, shape="v1")
    if cut_off:
        # The connection dropped near the end: the last rows and the trailer never arrived.
        lines = body.rstrip("\n").split("\n")
        body = "\n".join(lines[: max(2, len(lines) - 3)]) + "\n"
    return PlainTextResponse(
        body,
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="statement-{day}.csv"'},
    )
