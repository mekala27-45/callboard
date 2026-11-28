"""The composition root. The only module that knows both the console and the simulator."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI

from callboard.context import Context, build_context
from callboard.log import configure_logging
from callboard.settings import load_settings
from callboard.web.app import create_console_app, mount_interface

PACKAGED_INTERFACE = Path(__file__).parent / "web" / "static"
LOCAL_INTERFACE = Path(__file__).parent.parent / "ui" / "dist"


def assemble(ctx: Context) -> FastAPI:
    app = create_console_app(ctx)
    configured = ctx.settings.static_dir
    static_dir = Path(configured) if configured else PACKAGED_INTERFACE
    if not (static_dir / "index.html").is_file():
        static_dir = LOCAL_INTERFACE
    mount_interface(app, static_dir)
    return app


def create_app() -> FastAPI:
    """Entry point for uvicorn: uvicorn callboard.asgi:create_app --factory"""
    configure_logging()
    return assemble(build_context(load_settings()))
