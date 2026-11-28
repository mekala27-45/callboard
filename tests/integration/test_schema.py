from __future__ import annotations

from datetime import date, timedelta

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from callboard.context import Context
from callboard.db import models as m
from callboard.db.migrate import downgrade, upgrade
from callboard.db.seed import seed
from callboard.domain.days import day_range, local_day
from callboard.domain.terms import RevenueType
from callboard.ingest.vault import unseal
from callboard.world import client_secret_for, history_start

pytestmark = pytest.mark.integration


def table_names(engine: Engine) -> set[str]:
    with engine.connect() as connection:
        rows = connection.execute(text("SELECT tablename FROM pg_tables WHERE schemaname = 'app'"))
        return set(rows.scalars())


def test_every_migration_goes_down_and_comes_back(migrated: Engine) -> None:
    before = table_names(migrated)
    downgrade(migrated, "base")
    assert table_names(migrated) == {"alembic_version"}
    upgrade(migrated)
    assert table_names(migrated) == before
    assert {"people", "figure_status", "inbox", "jobs"} <= before


def test_the_models_and_the_migrations_describe_the_same_tables(migrated: Engine) -> None:
    # A column added to a model and forgotten in a migration works in every test that
    # builds its tables from the migrations, and fails on the first deploy.
    def app_schema_only(name: str | None, kind: str, _parent: object) -> bool:
        return kind != "schema" or name == "app"

    with migrated.connect() as connection:
        context = MigrationContext.configure(
            connection, opts={"include_schemas": True, "include_name": app_schema_only}
        )
        differences = compare_metadata(context, m.Base.metadata)
    # Two things the migrations build that models cannot describe: the version table of
    # the migration tool, and the trigram indexes that search uses.
    unexplained = [
        difference
        for difference in differences
        if not (
            (difference[0] == "remove_table" and difference[1].name == "alembic_version")
            or (difference[0] == "remove_index" and str(difference[1].name).endswith("_trgm"))
        )
    ]
    assert unexplained == []


def test_the_timeline_of_an_incident_cannot_be_changed_or_deleted(
    agency: Context, db: Session
) -> None:
    account = db.scalars(select(m.Account)).first()
    person = db.scalars(select(m.Person)).first()
    assert account is not None and person is not None
    now = agency.clock.now()
    incident = m.HealthIncident(
        account_id=account.id,
        kind="warning",
        summary="The platform sent a community guidelines warning.",
        owner_id=person.id,
        opened_by=person.id,
        opened_at=now,
        updated_at=now,
        follow_up_due=local_day(now) + timedelta(days=2),
    )
    db.add(incident)
    db.flush()
    db.add(
        m.HealthIncidentEvent(incident_id=incident.id, at=now, actor_id=person.id, kind="opened")
    )
    db.commit()
    for statement in (
        "UPDATE app.health_incident_events SET body = 'rewritten'",
        "DELETE FROM app.health_incident_events",
    ):
        with pytest.raises(DBAPIError, match="append only"):
            db.execute(text(statement))
        db.rollback()


def test_an_active_incident_cannot_be_stored_without_a_follow_up_date(
    agency: Context, db: Session
) -> None:
    account = db.scalars(select(m.Account)).first()
    person = db.scalars(select(m.Person)).first()
    assert account is not None and person is not None
    now = agency.clock.now()
    db.add(
        m.HealthIncident(
            account_id=account.id,
            kind="ban",
            summary="The account was banned this morning.",
            owner_id=person.id,
            opened_by=person.id,
            opened_at=now,
            updated_at=now,
        )
    )
    with pytest.raises(IntegrityError, match="active_has_a_follow_up"):
        db.flush()


def test_the_seed_writes_the_agency_once(agency: Context, db: Session) -> None:
    counts = {
        "people": db.scalar(select(func.count()).select_from(m.Person)),
        "creators": db.scalar(select(func.count()).select_from(m.Creator)),
        "accounts": db.scalar(select(func.count()).select_from(m.Account)),
        "integrations": db.scalar(select(func.count()).select_from(m.Integration)),
    }
    assert counts == {"people": 11, "creators": 3, "accounts": 26, "integrations": 7}
    assert seed(db, agency.settings, agency.clock.now()) is False
    assert db.scalar(select(func.count()).select_from(m.Person)) == 11


def test_every_account_has_an_owner_a_plan_and_every_schedule_an_owner(
    agency: Context, db: Session
) -> None:
    accounts = db.scalar(select(func.count()).select_from(m.Account))
    assert db.scalar(select(func.count()).select_from(m.Ownership)) == accounts
    planned = db.scalar(select(func.count(func.distinct(m.PostingPlan.account_id))))
    assert planned == accounts
    schedules = db.scalars(select(m.Schedule)).all()
    assert schedules and all(s.owner_id != s.backup_owner_id for s in schedules)
    assert all(s.next_run_at > agency.clock.now() for s in schedules)
    rules = db.scalars(select(m.AlertRule)).all()
    assert rules and all(rule.runbook and rule.owner_id for rule in rules)


def test_integration_secrets_are_stored_encrypted(agency: Context, db: Session) -> None:
    integration = db.scalars(select(m.Integration).where(m.Integration.kind == "instagram")).one()
    plain = client_secret_for(agency.settings.machine_token, "instagram")
    assert plain not in integration.credential_cipher
    assert unseal(agency.settings.secret_key, integration.credential_cipher) == plain


def test_a_handle_that_does_not_end_in_demo_is_refused(agency: Context, db: Session) -> None:
    creator = db.scalars(select(m.Creator)).first()
    assert creator is not None
    db.add(
        m.Account(
            ref="ac_999",
            creator_id=creator.id,
            platform="instagram",
            handle="a_real_looking_handle",
            is_primary=True,
            opened_on=creator.start_date,
        )
    )
    with pytest.raises(IntegrityError, match="handle_is_demo"):
        db.flush()


def test_a_refund_with_a_positive_amount_is_refused(agency: Context, db: Session) -> None:
    creator = db.scalars(select(m.Creator)).first()
    assert creator is not None
    now = agency.clock.now()
    db.add(
        m.RevenueEvent(
            event_id="ev_bad",
            creator_id=creator.id,
            type="refund",
            gross_cents=500,
            fee_cents=100,
            net_cents=400,
            currency="USD",
            occurred_at=now,
            day=local_day(now),
            received_at=now,
        )
    )
    with pytest.raises(IntegrityError, match="sign_follows_type"):
        db.flush()


def test_the_audit_log_cannot_be_changed_or_deleted(ctx: Context, db: Session) -> None:
    db.add(
        m.AuditEntry(
            at=ctx.clock.now(),
            actor_kind="system",
            action="test.write",
            entity="nothing",
            entity_id="1",
        )
    )
    db.commit()
    with pytest.raises(DBAPIError, match="append only"):
        db.execute(text("UPDATE app.audit_log SET action = 'edited'"))
    db.rollback()
    with pytest.raises(DBAPIError, match="append only"):
        db.execute(text("DELETE FROM app.audit_log"))
    db.rollback()
    assert db.scalar(select(func.count()).select_from(m.AuditEntry)) == 1


def test_a_day_has_one_current_statement(ctx: Context, db: Session) -> None:
    now = ctx.clock.now()
    day = local_day(now)

    def statement(version: int) -> m.Statement:
        return m.Statement(
            day=day,
            version=version,
            current=True,
            row_count=0,
            checksum="x",
            timezone="America/New_York",
            period_start=now,
            period_end=now,
            received_at=now,
            source="export",
        )

    db.add(statement(1))
    db.flush()
    db.add(statement(2))
    with pytest.raises(IntegrityError, match="uq_statements_current_day"):
        db.flush()


def test_the_grid_lists_every_cell_that_should_exist(agency: Context, db: Session) -> None:
    today = local_day(agency.clock.now())
    creators = db.scalar(select(func.count()).select_from(m.Creator)) or 0
    accounts = db.scalar(select(func.count()).select_from(m.Account)) or 0
    rows = db.execute(
        text("SELECT kind, count(*) FROM app.figure_grid(:day, :day) GROUP BY kind"), {"day": today}
    ).all()
    assert dict(rows) == {
        "revenue": creators * 7,
        "clicks": accounts,
        "social": accounts * 3,
    }
    # Nothing has been written yet, so every cell says so. None of them is silently zero.
    statuses = db.execute(
        text("SELECT DISTINCT status, value FROM app.figure_cells(:day, :day)"), {"day": today}
    ).all()
    assert [tuple(row) for row in statuses] == [("unverified", None)]


def test_the_grid_starts_where_the_history_starts(agency: Context, db: Session) -> None:
    today = local_day(agency.clock.now())
    first = history_start(today)
    earliest = db.scalar(
        text("SELECT min(day) FROM app.figure_grid(:first, :last) WHERE kind = 'clicks'"),
        {"first": first - timedelta(days=30), "last": today},
    )
    assert earliest == first


def test_the_cell_grid_lists_every_cell_that_should_exist_and_no_other(
    agency: Context, db: Session
) -> None:
    today = local_day(agency.clock.now())
    first, last = today - timedelta(days=5), today
    newest = db.scalars(select(m.Account).order_by(m.Account.id)).first()
    assert newest is not None
    newest.opened_on = today - timedelta(days=2)  # an account that opened inside the period
    db.flush()

    expected: set[tuple[str, int, int | None, date, str]] = set()
    for creator in db.scalars(select(m.Creator)):
        for day in day_range(max(first, creator.start_date), last):
            expected |= {("revenue", creator.id, None, day, kind.value) for kind in RevenueType}
    for account in db.scalars(select(m.Account)):
        for day in day_range(max(first, account.opened_on), last):
            expected.add(("clicks", account.creator_id, account.id, day, "clicks"))
            for metric in ("followers", "views", "likes"):
                expected.add(("social", account.creator_id, account.id, day, metric))

    grid = text("SELECT kind, creator_id, account_id, day, sub_key FROM app.figure_grid(:a, :b)")
    rows = [tuple(row) for row in db.execute(grid, {"a": first, "b": last})]
    assert len(rows) == len(expected) == 3 * 6 * 7 + 25 * 6 * 4 + 3 * 4
    assert set(rows) == expected
    # Every cell of the grid comes back from figure_cells, written or not.
    cells = text("SELECT count(*), count(checked_at) FROM app.figure_cells(:a, :b)")
    assert tuple(db.execute(cells, {"a": first, "b": last}).one()) == (len(expected), 0)
    assert db.execute(grid, {"a": date(2020, 1, 1), "b": date(2020, 1, 3)}).all() == []
    assert db.execute(grid, {"a": last, "b": first}).all() == []  # a period that runs backwards
