"""What routes depend on: the context, a database session, and who is asking.

Every access decision is made here, on the server, from the session. Nothing in a request
says who the person is or what they may do.
"""

from __future__ import annotations

import hmac
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from typing import Annotated
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from callboard.context import Context
from callboard.db import models as m
from callboard.domain.permissions import Action, Scope, allows, scope_of
from callboard.web.errors import ApiError, forbidden, not_found, unauthorized
from callboard.web.security import COOKIE, person_for

UNSAFE = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def get_ctx(request: Request) -> Context:
    ctx: Context = request.app.state.ctx
    return ctx


Ctx = Annotated[Context, Depends(get_ctx)]


def get_db(ctx: Ctx) -> Iterator[Session]:
    with ctx.sessions() as db:
        yield db


Db = Annotated[Session, Depends(get_db)]


@dataclass(frozen=True)
class Viewer:
    id: int
    name: str
    role: str
    scope: Scope
    creator_ids: frozenset[int] | None  # None means every creator
    account_ids: frozenset[int] | None  # None means every account of those creators

    def can(self, action: Action) -> bool:
        return allows(self.role, action)

    def creator_filter(self) -> list[int] | None:
        return None if self.creator_ids is None else sorted(self.creator_ids)

    def account_filter(self) -> list[int] | None:
        return None if self.account_ids is None else sorted(self.account_ids)

    def must_see_creator(self, creator_id: int) -> None:
        """Outside your scope a creator does not exist. 404, never 403, so nothing leaks."""
        if self.creator_ids is not None and creator_id not in self.creator_ids:
            raise not_found()


def same_origin(request: Request, ctx: Context) -> bool:
    """A write must come from our own pages. The cookie alone is not proof of that."""
    origin = request.headers.get("origin")
    if not origin:
        return False
    ours, theirs = urlsplit(ctx.settings.public_base_url), urlsplit(origin)
    return (ours.scheme, ours.netloc) == (theirs.scheme, theirs.netloc)


def _viewer_for(db: Session, person: m.Person) -> Viewer:
    scope = scope_of(person.role)
    creator_ids: frozenset[int] | None = None
    account_ids: frozenset[int] | None = None
    if scope is Scope.MANAGED:
        creator_ids = frozenset(
            db.scalars(select(m.Creator.id).where(m.Creator.manager_id == person.id))
        )
    elif scope is Scope.ASSIGNED:
        owned = db.execute(
            select(m.Account.id, m.Account.creator_id)
            .join(m.Ownership, m.Ownership.account_id == m.Account.id)
            .where(or_(m.Ownership.primary_id == person.id, m.Ownership.backup_id == person.id))
        ).all()
        account_ids = frozenset(row.id for row in owned)
        creator_ids = frozenset(row.creator_id for row in owned)
    return Viewer(
        id=person.id,
        name=person.name,
        role=person.role,
        scope=scope,
        creator_ids=creator_ids,
        account_ids=account_ids,
    )


def current_viewer(request: Request, ctx: Ctx, db: Db) -> Viewer:
    person = person_for(db, request.cookies.get(COOKIE), ctx.clock.now())
    if person is None:
        raise unauthorized()
    request.state.actor_id = person.id  # for the request log line: an id, never a name
    if request.method in UNSAFE and not same_origin(request, ctx):
        raise ApiError(403, "bad_origin", "This request did not come from the console.")
    return _viewer_for(db, person)


Signed = Annotated[Viewer, Depends(current_viewer)]


def require(action: Action) -> Callable[[Viewer], Viewer]:
    """A dependency that lets the request through only if the role allows the action."""

    def check(viewer: Signed) -> Viewer:
        if not viewer.can(action):
            raise forbidden()
        return viewer

    check.action = action  # type: ignore[attr-defined]  # read by the permission matrix test
    return check


def machine(request: Request, ctx: Ctx) -> None:
    """The monitor, the drills and the statement upload carry MACHINE_TOKEN as a bearer token."""
    scheme, _, given = request.headers.get("authorization", "").partition(" ")
    expected = ctx.settings.machine_token
    if scheme.lower() != "bearer" or not hmac.compare_digest(given.encode(), expected.encode()):
        raise unauthorized("A machine token is required.")
    request.state.actor_id = "machine"


def chaos_guard(ctx: Context) -> Callable[[Request], str]:
    """Guards the simulator's admin routes: the machine token, or an admin in demo mode."""

    def guard(request: Request) -> str:
        scheme, _, given = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer" and hmac.compare_digest(
            given.encode(), ctx.settings.machine_token.encode()
        ):
            return "machine"
        with ctx.sessions() as db:
            person = person_for(db, request.cookies.get(COOKIE), ctx.clock.now())
        if person is None:
            raise HTTPException(status_code=401, detail="Sign in to continue.")
        if not ctx.settings.demo_mode or not allows(person.role, Action.USE_CHAOS):
            raise HTTPException(status_code=404, detail="Not found.")
        if request.method in UNSAFE and not same_origin(request, ctx):
            raise HTTPException(
                status_code=403, detail="This request did not come from the console."
            )
        return f"person:{person.id}"

    return guard
