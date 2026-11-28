from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import AsyncIterator
from pathlib import Path

import anyio.to_thread
from fastapi import FastAPI, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.datastructures import MutableHeaders
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from callboard import __version__
from callboard.context import Context
from callboard.log import correlation_id, event, new_correlation_id
from callboard.web.errors import ErrorBody, install_error_handlers, not_found
from callboard.web.routes import routers
from callboard.web.routes.session import session_router

logger = logging.getLogger("callboard.web")

# The interface is one static bundle with no outside scripts, fonts or analytics.
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
    "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'self'; "
    "form-action 'self'"
)
NOT_INTERFACE = ("api/", "webhooks/", "upstream/", "healthz", "readyz", "status")
# Requests run in threads and nearly every one needs a database connection. The pool lends
# five at most, so a larger crowd of threads would only stand in line for it.
REQUEST_THREADS = 8
QUIET_PATHS = ("/healthz", "/readyz")


class RequestScope:
    """Gives every request an id, the security headers and one line in the log.

    Plain ASGI on purpose. The decorator form of a middleware runs the response in a second
    task, and a browser that leaves in the middle of a request then surfaces as "No response
    returned", logged as a failure of ours. Every page change in a browser cancels requests.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request_id = new_correlation_id()
        # Not reset afterwards: each request runs in its own task, and the handler for an
        # unexpected error runs outside this middleware and still needs the id.
        correlation_id.set(request_id)
        started = time.perf_counter()
        status: int | None = None

        async def send_with_headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = MutableHeaders(scope=message)
                headers["X-Request-Id"] = request_id
                headers["X-Content-Type-Options"] = "nosniff"
                headers["Referrer-Policy"] = "same-origin"
                headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            if scope["path"] not in QUIET_PATHS:
                event(
                    logger,
                    "request",
                    method=scope["method"],
                    path=scope["path"],
                    # No status means the caller left before an answer was sent.
                    status=status,
                    actor_id=scope.get("state", {}).get("actor_id"),
                    duration_ms=round((time.perf_counter() - started) * 1000, 1),
                )


@contextlib.asynccontextmanager
async def _lifespan(_app: FastAPI) -> AsyncIterator[None]:
    anyio.to_thread.current_default_thread_limiter().total_tokens = REQUEST_THREADS
    yield


def create_console_app(ctx: Context) -> FastAPI:
    app = FastAPI(
        title="Callboard",
        version=__version__,
        docs_url=None,
        redoc_url=None,
        openapi_url="/api/openapi.json",
        lifespan=_lifespan,
        # Every refusal has the same shape, and the contract says so for every route.
        responses={
            "4XX": {"model": ErrorBody, "description": "Refused, with a code and a message."},
            422: {"model": ErrorBody, "description": "Some fields need another look."},
            "5XX": {"model": ErrorBody, "description": "Failed on our side. Quote the request id."},
        },
    )
    app.state.ctx = ctx
    install_error_handlers(app)
    app.add_middleware(GZipMiddleware, minimum_size=1024)

    app.add_middleware(RequestScope)

    app.include_router(session_router(ctx.settings.demo_mode))
    for router in routers:
        app.include_router(router)
    return app


def mount_interface(app: FastAPI, static_dir: Path) -> None:
    """Serve the built React bundle. Every unknown page path gets index.html and the router."""
    index = static_dir / "index.html"
    if not index.is_file():
        return
    assets = static_dir / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    @app.get("/{path:path}", include_in_schema=False)
    def interface(path: str) -> Response:
        if path.startswith(NOT_INTERFACE):
            raise not_found()
        candidate = (static_dir / path).resolve()
        if path and candidate.is_file() and static_dir.resolve() in candidate.parents:
            return FileResponse(candidate)
        return FileResponse(index, headers={"Cache-Control": "no-cache"})
