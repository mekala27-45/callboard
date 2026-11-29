"""Importing this module registers every job handler with the worker."""

from __future__ import annotations

from callboard.ai import actions, triage
from callboard.ingest import processing, pulls
from callboard.ops import alerts, prune
from callboard.sheets import sync as sheet_sync
from callboard.trust import sweep

__all__ = ["actions", "alerts", "processing", "prune", "pulls", "sheet_sync", "sweep", "triage"]
