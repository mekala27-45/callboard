from __future__ import annotations

import logging
import socket
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import Engine
from sqlalchemy.exc import OperationalError

from callboard.boot import wait_for_database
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
    with pytest.raises(OperationalError):
        wait_for_database(nowhere, attempts=3, pause=5.0, sleep=naps.append)
    assert naps == [5.0, 5.0]  # it waited between tries, and not after the last one
    nowhere.dispose()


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
