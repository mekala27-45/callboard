from __future__ import annotations

from fastapi import APIRouter

from callboard.web.routes import board, health, systems, webhooks

routers: list[APIRouter] = [
    health.router,
    systems.public,
    webhooks.router,
    board.router,
    systems.router,
]
