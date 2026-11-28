from __future__ import annotations

import contextlib
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path

import anyio.to_thread
from fastapi import FastAPI, Request, Response
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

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

    @app.middleware("http")
    async def _request_scope(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = new_correlation_id()
        token = correlation_id.set(request_id)
        started = time.perf_counter()
        try:
            response = await call_next(request)
        finally:
            correlation_id.reset(token)
        response.headers["X-Request-Id"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["Content-Security-Policy"] = CONTENT_SECURITY_POLICY
        if request.url.path not in ("/healthz", "/readyz"):
            correlation_id.set(request_id)
            event(
                logger,
                "request",
                method=request.method,
                path=request.url.path,
                status=response.status_code,
                actor_id=getattr(request.state, "actor_id", None),
                duration_ms=round((time.perf_counter() - started) * 1000, 1),
            )
        return response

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
