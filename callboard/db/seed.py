"""Write the fictional agency into an empty database. Safe to run again: it does nothing twice."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from callboard.db import models as m
from callboard.domain.days import cron_next, local_day
from callboard.domain.terms import (
    AccessState,
    CreatorStatus,
    HealthState,
    IntegrationKind,
    IntegrationState,
    Role,
)
from callboard.ingest.vault import VaultError, seal, unseal
from callboard.ops.rules import RULES
from callboard.queue.catalog import SCHEDULES
from callboard.settings import AGENCY_TZ, Settings
from callboard.world import (
    HISTORY_DAYS,
    WorldCreator,
    build_world,
    client_secret_for,
    history_start,
)

EMAIL_DOMAIN = "kestrellane.example"

# Eleven invented people. The domain is reserved for examples and can never receive mail.
PEOPLE: tuple[tuple[str, Role], ...] = (
    ("Avery Lindholm", Role.ADMIN),
    ("Dana Whitlock", Role.OPS_MANAGER),
    ("Marcus Bell", Role.ACCOUNT_MANAGER),
    ("Elena Soto", Role.ACCOUNT_MANAGER),
    ("Tariq Hassan", Role.ACCOUNT_MANAGER),
    ("Josie Park", Role.OPERATOR),
    ("Ben Okoro", Role.OPERATOR),
    ("Lily Tran", Role.OPERATOR),
    ("Sam Rivera", Role.OPERATOR),
    ("Nia Coleman", Role.OPERATOR),
    ("Grace Keller", Role.FINANCE),
)
CREDENTIAL_LIFETIME = timedelta(days=60)
# Every thirty first account has no backup, so the coverage view has real gaps to show.
NO_BACKUP_EVERY = 31


def seed(
    db: Session,
    settings: Settings,
    now: datetime,
    creators: Sequence[WorldCreator] | None = None,
    history_days: int = HISTORY_DAYS,
) -> bool:
    """Returns False when the database already holds the agency.

    Tests pass a smaller roster and a shorter history. The live system uses the whole world.
    """
    if db.scalar(select(func.count()).select_from(m.Person)):
        return False

    anchor = local_day(now)
    first_day = history_start(anchor, history_days)
    people = _people(db, now)
    by_role: dict[str, list[m.Person]] = {}
    for person in people:
        by_role.setdefault(person.role, []).append(person)
    managers = by_role[Role.ACCOUNT_MANAGER]
    operators = by_role[Role.OPERATOR]

    account_index = 0
    live_index = 0
    for spec in creators if creators is not None else build_world(anchor):
        if spec.sandbox:
            manager = managers[0]
        else:
            manager = managers[live_index % len(managers)]
            live_index += 1
        creator = m.Creator(
            ref=spec.ref,
            display_name=spec.display_name,
            niche=spec.niche,
            timezone=spec.timezone,
            status=CreatorStatus.ACTIVE,
            is_sandbox=spec.sandbox,
            manager_id=manager.id,
            commission_bps=spec.commission_bps,
            start_date=spec.start_date,
        )
        db.add(creator)
        db.flush()
        for account_spec in spec.accounts:
            account = m.Account(
                ref=account_spec.ref,
                creator_id=creator.id,
                platform=account_spec.platform,
                handle=account_spec.handle,
                is_primary=account_spec.primary,
                access_state=AccessState.OK,
                health_state=HealthState.OK,
                opened_on=max(spec.start_date, first_day),
            )
            db.add(account)
            db.flush()
            for post_format, per_day in account_spec.plan.items():
                db.add(
                    m.PostingPlan(
                        account_id=account.id,
                        format=post_format,
                        per_day=per_day,
                        effective_from=account.opened_on,
                    )
                )
            primary = operators[account_index % len(operators)]
            backup = operators[(account_index + 2) % len(operators)]
            covered = (account_index + 1) % NO_BACKUP_EVERY != 0
            db.add(
                m.Ownership(
                    account_id=account.id,
                    primary_id=primary.id,
                    backup_id=backup.id if covered else None,
                    handoff_note="",
                    updated_at=now,
                )
            )
            account_index += 1

    ops_manager = by_role[Role.OPS_MANAGER][0]
    admin = by_role[Role.ADMIN][0]
    for kind in IntegrationKind:
        db.add(
            m.Integration(
                kind=kind,
                state=IntegrationState.OK,
                credential_cipher=seal(
                    settings.secret_key, client_secret_for(settings.machine_token, kind)
                ),
                credential_expires_at=now + CREDENTIAL_LIFETIME,
                connected_at=now,
                owner_id=ops_manager.id,
                backup_owner_id=admin.id,
            )
        )
    db.flush()
    sync_catalog(db, now)
    db.add(
        m.SystemState(
            key="history",
            value={"anchor": anchor.isoformat(), "start": first_day.isoformat()},
            updated_at=now,
        )
    )
    db.flush()
    return True


def sync_catalog(db: Session, now: datetime) -> int:
    """Write the schedules and alert rules the code knows and the database does not have.

    The seed runs once, and a later release can add a schedule or a rule. Boot calls this
    every time, so the new row reaches a database that was seeded before it existed. A row
    that is already there is left alone: its owner may have been changed since.
    """
    first_of: dict[str, m.Person] = {}
    for person in db.scalars(select(m.Person).order_by(m.Person.id)):
        first_of.setdefault(person.role, person)
    ops_manager, admin = first_of[Role.OPS_MANAGER], first_of[Role.ADMIN]
    added = 0
    have = set(db.scalars(select(m.Schedule.name)))
    for schedule in SCHEDULES:
        if schedule.name in have:
            continue
        added += 1
        db.add(
            m.Schedule(
                name=schedule.name,
                job_type=schedule.job_type,
                payload=schedule.payload,
                integration=schedule.integration,
                cron=schedule.cron,
                timezone=AGENCY_TZ,
                owner_id=ops_manager.id,
                backup_owner_id=admin.id,
                runbook=schedule.runbook,
                window_minutes=schedule.window_minutes,
                next_run_at=cron_next(schedule.cron, now, AGENCY_TZ),
            )
        )
    known = set(db.scalars(select(m.AlertRule.key)))
    for rule in RULES:
        if rule.key in known:
            continue
        added += 1
        db.add(
            m.AlertRule(
                key=rule.key,
                name=rule.name,
                description=rule.description,
                severity=rule.severity,
                owner_id=first_of[rule.owner].id,
                backup_owner_id=first_of[rule.backup].id,
                runbook=rule.runbook,
                threshold=rule.threshold,
            )
        )
    db.flush()
    return added


def _people(db: Session, now: datetime) -> list[m.Person]:
    people = []
    for name, role in PEOPLE:
        first, last = name.lower().split()
        person = m.Person(
            email=f"{first}.{last}@{EMAIL_DOMAIN}",
            name=name,
            role=role,
            # No password. Demo people sign in with one click and only when DEMO_MODE is on.
            password_hash=None,
            active=True,
            is_demo=True,
            created_at=now,
        )
        db.add(person)
        people.append(person)
    db.flush()
    return people


def reseal_vendor_credentials(db: Session, settings: Settings) -> int:
    """Write the vendors' client secrets again if what is stored no longer opens or matches.

    The simulated vendors derive their client secrets from MACHINE_TOKEN, and the console
    keeps them sealed with SECRET_KEY. Change either value in the host settings and every
    stored credential is dead. With real vendors a person would type the new credentials
    into the console. Here boot can work them out, so a changed value heals itself on the
    next start. Returns how many integrations were written.
    """
    written = 0
    for row in db.scalars(select(m.Integration)):
        wanted = client_secret_for(settings.machine_token, row.kind)
        try:
            current = unseal(settings.secret_key, row.credential_cipher)
        except VaultError:
            current = None
        if current != wanted:
            row.credential_cipher = seal(settings.secret_key, wanted)
            row.token_cipher, row.token_expires_at = None, None
            written += 1
    return written
