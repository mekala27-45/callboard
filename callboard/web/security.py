"""Passwords, sessions and the sign in limit."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta

from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error, InvalidHashError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from callboard.db import models as m

COOKIE = "callboard_session"
SESSION_LIFETIME = timedelta(hours=12)
ATTEMPT_WINDOW = timedelta(minutes=15)
ATTEMPT_LIMIT = 5
SEEN_EVERY = timedelta(minutes=5)

_hasher = PasswordHasher()  # Argon2id with the library defaults


def hash_password(password: str) -> str:
    return _hasher.hash(password)


def password_matches(stored: str | None, given: str) -> bool:
    if not stored:
        return False
    try:
        return _hasher.verify(stored, given)
    except (Argon2Error, InvalidHashError):
        return False


def _key(raw: str) -> str:
    return hashlib.sha256(raw.encode()).hexdigest()


def subject_hash(email: str) -> str:
    """Sign in attempts are counted per address without storing the address."""
    return _key("sign-in:" + email.strip().lower())


def open_session(db: Session, person_id: int, now: datetime) -> str:
    """Returns the cookie value. Only its hash is stored."""
    raw = secrets.token_urlsafe(32)
    db.add(
        m.SessionRow(
            id=_key(raw),
            person_id=person_id,
            created_at=now,
            expires_at=now + SESSION_LIFETIME,
            last_seen_at=now,
        )
    )
    return raw


def person_for(db: Session, raw: str | None, now: datetime) -> m.Person | None:
    if not raw:
        return None
    row = db.execute(
        select(m.SessionRow, m.Person)
        .join(m.Person, m.Person.id == m.SessionRow.person_id)
        .where(m.SessionRow.id == _key(raw), m.SessionRow.expires_at > now, m.Person.active)
    ).first()
    if row is None:
        return None
    session, person = row
    if now - session.last_seen_at >= SEEN_EVERY:
        session.last_seen_at = now
        db.commit()
    return person


def close_session(db: Session, raw: str | None) -> None:
    if raw:
        found = db.get(m.SessionRow, _key(raw))
        if found is not None:
            db.delete(found)


def too_many_attempts(db: Session, email: str, now: datetime) -> bool:
    failed = db.scalar(
        select(func.count())
        .select_from(m.SignInAttempt)
        .where(
            m.SignInAttempt.subject_hash == subject_hash(email),
            m.SignInAttempt.at > now - ATTEMPT_WINDOW,
            m.SignInAttempt.ok.is_(False),
        )
    )
    return (failed or 0) >= ATTEMPT_LIMIT


def note_attempt(db: Session, email: str, ok: bool, now: datetime) -> None:
    db.add(m.SignInAttempt(subject_hash=subject_hash(email), at=now, ok=ok))
