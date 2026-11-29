from __future__ import annotations

from fastapi import APIRouter

from callboard.web.routes import (
    accounts,
    board,
    drills,
    health,
    incidents,
    reports,
    statement_job,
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
    statement_job.router,
    drills.router,
    systems.router,
]
