from __future__ import annotations

from fastapi import APIRouter

from callboard.web.routes import health, webhooks

routers: list[APIRouter] = [health.router, webhooks.router]
