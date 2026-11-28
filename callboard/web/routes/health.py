from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

router = APIRouter(tags=["health"])


class Alive(BaseModel):
    status: str


@router.get("/healthz", response_model=Alive)
def healthz() -> Alive:
    """The process is up. This route touches nothing else, so the host can call it often."""
    return Alive(status="ok")
