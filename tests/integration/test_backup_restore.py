"""The backup and the restore check, run for real against two databases."""

from __future__ import annotations

import os
import shutil
import subprocess
import tarfile
from collections.abc import Iterator
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.engine import make_url

from callboard.context import Context
from callboard.db.session import make_engine

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not all(shutil.which(tool) for tool in ("pg_dump", "pg_restore", "psql", "openssl")),
        reason="needs the Postgres client tools and openssl",
    ),
]

SCRIPTS = Path(__file__).resolve().parents[2] / "scripts"
PASSPHRASE = "a passphrase made for this test"
SCRATCH = "callboard_restore_check"


def plain(url: str) -> str:
    return url.replace("postgresql+psycopg://", "postgresql://", 1)


@pytest.fixture
def empty_database(agency: Context) -> Iterator[str]:
    """A database of its own to restore into, made new for each test."""
    source = agency.settings.database_url
    admin = make_engine(source, pool_size=1).execution_options(isolation_level="AUTOCOMMIT")
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH}"))
        connection.execute(text(f"CREATE DATABASE {SCRATCH}"))
    yield plain(make_url(source).set(database=SCRATCH).render_as_string(hide_password=False))
    with admin.connect() as connection:
        connection.execute(text(f"DROP DATABASE IF EXISTS {SCRATCH} WITH (FORCE)"))
    admin.dispose()


def backup(agency: Context, folder: Path) -> Path:
    done = subprocess.run(
        [str(SCRIPTS / "backup.sh"), str(folder)],
        env={
            **os.environ,
            "BACKUP_DATABASE_URL": plain(agency.settings.database_url),
            "BACKUP_PASSPHRASE": PASSPHRASE,
        },
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.startswith("backup: ") and " tables, " in done.stdout
    assert "callboard:" not in done.stdout + done.stderr  # the address is never printed
    (file,) = folder.glob("callboard-backup-*.tar.enc")
    return file


def restore(
    file: Path, into: str, passphrase: str = PASSPHRASE
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [str(SCRIPTS / "restore_check.sh"), str(file), str(file.parent / "result.txt")],
        env={**os.environ, "BACKUP_PASSPHRASE": passphrase, "RESTORE_DATABASE_URL": into},
        capture_output=True,
        text=True,
        check=False,
    )


def crypt(source: Path, target: Path, *, decrypt: bool) -> None:
    subprocess.run(
        ["openssl", "enc", "-aes-256-cbc", "-pbkdf2", "-iter", "200000"]
        + (["-d"] if decrypt else ["-salt"])
        + ["-pass", "env:BACKUP_PASSPHRASE", "-in", str(source), "-out", str(target)],
        env={**os.environ, "BACKUP_PASSPHRASE": PASSPHRASE},
        check=True,
    )


def test_a_backup_restores_into_an_empty_database_with_every_count_and_checksum_equal(
    agency: Context, empty_database: str, tmp_path: Path
) -> None:
    file = backup(agency, tmp_path)
    assert b"creators" not in file.read_bytes()  # nothing readable without the passphrase
    done = restore(file, empty_database)
    assert done.returncode == 0, done.stdout + done.stderr
    said = (tmp_path / "result.txt").read_text()
    assert " tables and " in said and "Every row count and every checksum matches." in said
    restored = make_engine(empty_database.replace("postgresql://", "postgresql+psycopg://", 1))
    with restored.connect() as connection, agency.sessions() as db:
        there = connection.execute(text("SELECT count(*) FROM app.accounts")).scalar()
        here = db.execute(text("SELECT count(*) FROM app.accounts")).scalar()
    restored.dispose()
    assert there == here and there


def test_the_wrong_passphrase_restores_nothing(
    agency: Context, empty_database: str, tmp_path: Path
) -> None:
    done = restore(backup(agency, tmp_path), empty_database, passphrase="not the passphrase")
    assert done.returncode != 0
    assert not (tmp_path / "result.txt").exists()


def test_a_restore_that_differs_from_its_list_says_which_tables(
    agency: Context, empty_database: str, tmp_path: Path
) -> None:
    file = backup(agency, tmp_path)
    opened = tmp_path / "opened"
    opened.mkdir()
    crypt(file, opened / "backup.tar", decrypt=True)
    with tarfile.open(opened / "backup.tar") as archive:
        archive.extractall(opened, filter="data")
    lines = (opened / "manifest.txt").read_text().splitlines()
    changed = next(line for line in lines if line.startswith("people|"))
    name, rows, digest = changed.split("|")
    lines[lines.index(changed)] = f"{name}|{int(rows) + 1}|{digest}"  # as if a row were lost
    (opened / "manifest.txt").write_text("\n".join(lines) + "\n")
    with tarfile.open(opened / "again.tar", "w") as archive:
        archive.add(opened / "app.dump", arcname="app.dump")
        archive.add(opened / "manifest.txt", arcname="manifest.txt")
    crypt(opened / "again.tar", file, decrypt=False)

    done = restore(file, empty_database)
    assert done.returncode == 1
    assert done.stdout.startswith(f"1 of {len(lines)} tables differ after the restore")
    assert "people|" in done.stdout
