"""The composition root. The only module that knows both the console and the simulator."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI

from callboard.context import Context, build_context
from callboard.log import configure_logging
from callboard.settings import load_settings
from callboard.upstream.app import create_upstream_app
from callboard.upstream.simulator import Simulator, build_simulator
from callboard.web.app import create_console_app, mount_interface
from callboard.web.deps import chaos_guard

PACKAGED_INTERFACE = Path(__file__).parent / "web" / "static"
LOCAL_INTERFACE = Path(__file__).parent.parent / "ui" / "dist"


def assemble(ctx: Context, simulator: Simulator | None = None) -> FastAPI:
    """The console, with the simulated vendors mounted under /upstream when they are given.

    They share a process and nothing else. The console reaches them over HTTP at the public
    address, and they reach the console's webhook intake the same way.
    """
    app = create_console_app(ctx)
    if simulator is not None:
        app.mount("/upstream", create_upstream_app(simulator, chaos_guard(ctx)))
    configured = ctx.settings.static_dir
    static_dir = Path(configured) if configured else PACKAGED_INTERFACE
    if not (static_dir / "index.html").is_file():
        static_dir = LOCAL_INTERFACE
    mount_interface(app, static_dir)
    return app


def create_app() -> FastAPI:
    """Entry point for uvicorn: uvicorn callboard.asgi:create_app --factory"""
    configure_logging()
    ctx = build_context(load_settings(), pool_size=2, max_overflow=3)
    simulator = build_simulator(ctx.settings, clock=ctx.clock, engine=ctx.engine)
    return assemble(ctx, simulator)
