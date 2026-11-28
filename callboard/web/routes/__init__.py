from __future__ import annotations

from fastapi import APIRouter

from callboard.web.routes import (
    accounts,
    board,
    health,
    incidents,
    reports,
    systems,
    triage,
    webhooks,
)

routers: list[APIRouter] = [
    health.router,
    systems.public,
    webhooks.router,
    board.router,
    accounts.router,
    incidents.router,
    reports.router,
    triage.router,
    systems.router,
]
