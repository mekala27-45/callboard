"""Rules about the repository itself, kept as tests so they cannot drift."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
TEXT_SUFFIXES = {
    ".py", ".ts", ".tsx", ".css", ".html", ".md", ".yml", ".yaml", ".toml", ".json", ".sql",
    ".txt", ".ini", ".mako", ".js", ".mjs",
}  # fmt: skip
SKIPPED_PARTS = {".git", ".venv", "node_modules", "dist", ".mypy_cache", ".ruff_cache", "static"}
SKIPPED_NAMES = {"pnpm-lock.yaml", "uv.lock", "schema.d.ts", "openapi.json"}


def tracked_text_files() -> list[Path]:
    found = []
    for path in ROOT.rglob("*"):
        if not path.is_file() or path.suffix not in TEXT_SUFFIXES:
            continue
        if SKIPPED_PARTS & set(path.relative_to(ROOT).parts) or path.name in SKIPPED_NAMES:
            continue
        found.append(path)
    return found


def test_no_em_dash_or_en_dash_anywhere() -> None:
    dashes = (chr(0x2014), chr(0x2013))
    offenders = [
        f"{path.relative_to(ROOT)}:{number}"
        for path in tracked_text_files()
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if any(dash in line for dash in dashes)
    ]
    assert offenders == []


def test_no_todo_markers_in_code() -> None:
    markers = ("TO" + "DO", "FIX" + "ME", "X" * 3)
    offenders = [
        f"{path.relative_to(ROOT)}:{number}"
        for path in tracked_text_files()
        if path.suffix in {".py", ".ts", ".tsx", ".css"}
        for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1)
        if any(marker in line for marker in markers)
    ]
    assert offenders == []


def test_the_boundary_check_passes() -> None:
    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_boundaries.py")],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stdout
