from __future__ import annotations

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import select

from callboard.context import Context
from callboard.db import models as m
from callboard.domain.permissions import MATRIX, scope_of
from callboard.domain.terms import Role
from callboard.ops import audit
from callboard.web.deps import Ctx, Db, Signed, same_origin
from callboard.web.errors import ApiError, not_found, too_many, unauthorized
from callboard.web.security import (
    ATTEMPT_WINDOW,
    COOKIE,
    SESSION_LIFETIME,
    close_session,
    note_attempt,
    open_session,
    password_matches,
    too_many_attempts,
)
from callboard.world import AGENCY_NAME, DEMO_NOTICE


class SignIn(BaseModel):
    email: str = Field(min_length=3, max_length=200)
    password: str = Field(min_length=1, max_length=200)


class DemoSignIn(BaseModel):
    person_id: int


class Me(BaseModel):
    id: int
    name: str
    role: str
    scope: str
    permissions: list[str]


class SignInOptions(BaseModel):
    agency: str
    notice: str
    demo_mode: bool


class DemoPerson(BaseModel):
    id: int
    name: str
    role: str


def _me(person: m.Person) -> Me:
    return Me(
        id=person.id,
        name=person.name,
        role=person.role,
        scope=scope_of(person.role),
        permissions=sorted(MATRIX[Role(person.role)]),
    )


def _set_cookie(response: Response, ctx: Context, raw: str) -> None:
    response.set_cookie(
        COOKIE,
        raw,
        max_age=int(SESSION_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=ctx.settings.secure_cookies,
        path="/",
    )


def _origin_or_refuse(request: Request, ctx: Context) -> None:
    if not same_origin(request, ctx):
        raise ApiError(403, "bad_origin", "This request did not come from the console.")


def session_router(demo_mode: bool) -> APIRouter:
    router = APIRouter(prefix="/api/session", tags=["session"])

    @router.get("/options", response_model=SignInOptions)
    def options() -> SignInOptions:
        """What the sign in page needs before anyone is signed in."""
        return SignInOptions(agency=AGENCY_NAME, notice=DEMO_NOTICE, demo_mode=demo_mode)

    @router.get("", response_model=Me)
    def me(viewer: Signed) -> Me:
        return Me(
            id=viewer.id,
            name=viewer.name,
            role=viewer.role,
            scope=viewer.scope,
            permissions=sorted(MATRIX[Role(viewer.role)]),
        )

    @router.post("", response_model=Me)
    def sign_in(body: SignIn, request: Request, response: Response, ctx: Ctx, db: Db) -> Me:
        _origin_or_refuse(request, ctx)
        now = ctx.clock.now()
        email = body.email.strip().lower()
        if too_many_attempts(db, email, now):
            raise too_many(
                "Too many failed attempts. Wait a few minutes and try again.",
                int(ATTEMPT_WINDOW.total_seconds()),
            )
        person = db.scalars(
            select(m.Person).where(m.Person.email == email, m.Person.active)
        ).first()
        ok = person is not None and password_matches(person.password_hash, body.password)
        note_attempt(db, email, ok, now)
        if not ok or person is None:
            db.commit()
            # The same answer for a wrong address and a wrong password.
            raise unauthorized("That address and password do not match.")
        _set_cookie(response, ctx, open_session(db, person.id, now))
        audit.record(
            db,
            now=now,
            actor_id=person.id,
            action="session.open",
            entity="person",
            entity_id=person.id,
            after={"method": "password"},
        )
        db.commit()
        return _me(person)

    @router.delete("", status_code=204)
    def sign_out(request: Request, response: Response, db: Db) -> None:
        close_session(db, request.cookies.get(COOKIE))
        db.commit()
        response.delete_cookie(COOKIE, path="/")

    if demo_mode:
        # These two routes exist only when DEMO_MODE is on. Without it they are never
        # registered, so there is nothing to forget to protect.
        @router.get("/demo", response_model=list[DemoPerson])
        def demo_people(db: Db) -> list[DemoPerson]:
            people = db.scalars(
                select(m.Person).where(m.Person.is_demo, m.Person.active).order_by(m.Person.id)
            )
            return [DemoPerson(id=p.id, name=p.name, role=p.role) for p in people]

        @router.post("/demo", response_model=Me)
        def demo_sign_in(
            body: DemoSignIn, request: Request, response: Response, ctx: Ctx, db: Db
        ) -> Me:
            _origin_or_refuse(request, ctx)
            now = ctx.clock.now()
            person = db.get(m.Person, body.person_id)
            if person is None or not person.is_demo or not person.active:
                raise not_found()
            _set_cookie(response, ctx, open_session(db, person.id, now))
            audit.record(
                db,
                now=now,
                actor_id=person.id,
                action="session.open",
                entity="person",
                entity_id=person.id,
                after={"method": "demo"},
            )
            db.commit()
            return _me(person)

    return router
