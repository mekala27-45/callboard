from __future__ import annotations

import json
import logging
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError

from callboard.boot import DatabaseUnreachable, reason_for, wait_for_database
from callboard.context import Context
from callboard.db.session import make_engine
from callboard.web.app import create_console_app, mount_interface
from callboard.web.errors import install_error_handlers


def test_the_process_health_route_answers(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_every_response_carries_a_request_id_and_the_privacy_headers(client: TestClient) -> None:
    response = client.get("/healthz")
    assert len(response.headers["X-Request-Id"]) == 32
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "default-src 'self'" in response.headers["Content-Security-Policy"]


def test_an_unknown_service_route_answers_in_the_one_error_shape(client: TestClient) -> None:
    response = client.get("/api/nothing-here")
    assert response.status_code == 404
    body = response.json()
    assert body["code"] == "not_found"
    assert body["request_id"] == response.headers["X-Request-Id"]
    assert "Traceback" not in response.text


def test_a_request_gets_a_503_when_the_database_does_not_answer() -> None:
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/api/thing")
    def thing() -> None:
        raise OperationalError("SELECT 1", None, RuntimeError("max clients reached"))

    response = TestClient(app, raise_server_exceptions=False).get("/api/thing")
    assert response.status_code == 503 and response.headers["Retry-After"] == "5"
    assert response.json()["code"] == "unavailable"
    assert "max clients" not in response.text


def test_boot_waits_for_a_database_that_is_not_ready_and_gives_up_in_the_end(
    migrated: Engine,
) -> None:
    assert wait_for_database(migrated, attempts=1) == 1

    nowhere = make_engine("postgresql+psycopg://nobody:nothing@127.0.0.1:1/none", pool_size=1)
    naps: list[float] = []
    with pytest.raises(DatabaseUnreachable) as gave_up:
        wait_for_database(nowhere, attempts=3, pause=5.0, sleep=naps.append)
    assert naps == [5.0, 5.0]  # it waited between tries, and not after the last one
    nowhere.dispose()
    # The reason is in our words. Nothing of the address and nothing the driver said.
    assert str(gave_up.value) == "Nothing listens at the host and port in DATABASE_URL."
    assert gave_up.value.__cause__ is None and gave_up.value.__suppress_context__
    for part in ("nobody", "nothing", "127.0.0.1"):
        assert part not in str(gave_up.value)


@pytest.mark.parametrize(
    ("driver_says", "log_says"),
    [
        (
            "failed to resolve host 'tail-of-a-password@db.example': Name or service not known",
            "The host name in DATABASE_URL does not resolve.",
        ),
        (
            'connection failed: FATAL: password authentication failed for user "postgres.ref"',
            "The database refused the user or the password.",
        ),
        ("FATAL: Tenant or user not found", "The database refused the user or the password."),
        (
            "FATAL: MaxClientsInSessionMode: max clients reached",
            "The database or its pooler has no free connection.",
        ),
        ("connection timeout expired", "The database did not answer in time."),
        ("something no one has seen before", "The connection to the database failed."),
    ],
)
def test_the_boot_log_gives_the_meaning_of_a_driver_error_and_never_its_text(
    driver_says: str, log_says: str
) -> None:
    assert reason_for(RuntimeError(driver_says)) == log_says


def test_a_boot_that_is_refused_logs_one_line_and_no_part_of_the_address(
    tmp_path: Path,
) -> None:
    address = "postgresql://postgres.abcdefgh:Kestrel@Lane77@aws-0.pooler.example.com:5432/postgres"
    environment = {
        "PATH": os.environ["PATH"],
        "DATABASE_URL": address,
        "SECRET_KEY": "k" * 32,
        "WEBHOOK_SECRET": "w" * 32,
        "MACHINE_TOKEN": "m" * 32,
    }
    ended = subprocess.run(
        [sys.executable, "-m", "callboard.boot"],
        env=environment,
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    printed = ended.stdout + ended.stderr
    assert ended.returncode == 2
    lines = [json.loads(line) for line in ended.stdout.splitlines() if line.startswith("{")]
    assert [line["event"] for line in lines] == ["boot.refused"]
    assert "password with an @" in lines[0]["reason"]
    assert "Traceback" not in printed
    for part in ("Kestrel", "Lane77", "pooler", "abcdefgh"):
        assert part not in printed


def test_a_large_answer_is_compressed_and_a_small_one_is_left_alone(client: TestClient) -> None:
    listing = client.get("/api/openapi.json", headers={"Accept-Encoding": "gzip"})
    assert listing.status_code == 200 and listing.headers["Content-Encoding"] == "gzip"
    assert "Content-Encoding" not in client.get("/healthz").headers


def test_a_caller_who_leaves_before_the_answer_is_not_logged_as_a_failure(
    ctx: Context, tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    # A browser cancels requests on every page change. This needs a real server and a real
    # socket: the in process client never leaves early.
    (tmp_path / "index.html").write_text("<!doctype html><title>Callboard</title>")
    app = create_console_app(ctx)
    mount_interface(app, tmp_path)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_config=None, lifespan="off"))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [listener]}, daemon=True)
    with caplog.at_level(logging.INFO):
        thread.start()
        try:
            deadline = time.monotonic() + 10
            while not server.started and time.monotonic() < deadline:
                time.sleep(0.02)
            assert server.started
            for _ in range(10):
                caller = socket.create_connection(("127.0.0.1", port))
                caller.sendall(b"GET / HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                caller.close()
            with socket.create_connection(("127.0.0.1", port)) as patient:
                patient.sendall(b"GET /healthz HTTP/1.1\r\nHost: 127.0.0.1\r\n\r\n")
                assert patient.recv(64).startswith(b"HTTP/1.1 200")
        finally:
            server.should_exit = True
            thread.join(timeout=10)
    failures = [record.getMessage() for record in caplog.records if record.levelno >= logging.ERROR]
    assert failures == []
    served = [record for record in caplog.records if record.getMessage() == "request"]
    assert len(served) == 10  # every one of them still has its line in the log
