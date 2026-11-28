"""Importing this module registers every job handler with the worker."""

from __future__ import annotations

from callboard.ingest import processing, pulls
from callboard.ops import alerts, prune
from callboard.trust import sweep

__all__ = ["alerts", "processing", "prune", "pulls", "sweep"]
