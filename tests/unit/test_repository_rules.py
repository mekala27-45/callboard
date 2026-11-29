"""Rules about the repository itself, kept as tests so they cannot drift."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

from scripts import check_boundaries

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


def test_the_boundary_check_catches_each_kind_of_breach(tmp_path: Path) -> None:
    package = tmp_path / "callboard"
    for folder in ("domain", "trust", "upstream"):
        (package / folder).mkdir(parents=True)
    (package / "domain" / "rules.py").write_text("import sqlalchemy\n")
    (package / "trust" / "peek.py").write_text(
        "import time\n"
        "from callboard.upstream import truth\n"
        'QUERY = "SELECT 1 FROM upstream.truth_revenue"\n'
        "time.sleep(1)\n"
    )
    # Allowed: the simulator knows itself, and the clock module reads the system clock.
    (package / "upstream" / "fine.py").write_text(
        'from callboard.upstream import faults\nQUERY = "SELECT 1 FROM upstream.faults"\n'
    )
    (package / "clock.py").write_text("from datetime import datetime\nNOW = datetime.now()\n")

    assert check_boundaries.check(package) == [
        "callboard/domain/rules.py:1 domain code imports sqlalchemy",
        "callboard/trust/peek.py:2 imports the simulator (callboard.upstream)",
        "callboard/trust/peek.py:3 reads the upstream schema",
        "callboard/trust/peek.py:4 uses time.sleep; take the time from the Clock",
    ]


RUNBOOK_SECTIONS = ["What it means", "Check first", "Fix", "Verify", "Escalate"]


def runbooks() -> list[Path]:
    return sorted((ROOT / "docs" / "runbooks").glob("*.md"))


def test_every_runbook_has_the_five_sections_in_the_same_order() -> None:
    assert len(runbooks()) >= 18
    for page in runbooks():
        lines = page.read_text(encoding="utf-8").splitlines()
        assert lines[0].startswith("# "), page.name
        sections = [line[3:] for line in lines if line.startswith("## ")]
        assert [name for name in sections if name in RUNBOOK_SECTIONS] == RUNBOOK_SECTIONS, (
            page.name
        )


def test_every_runbook_stays_inside_what_the_console_can_draw() -> None:
    """The console shows these pages with a small reader of its own: headings, paragraphs,
    lists and code. A table or bold text would reach the person on call as raw marks."""
    offenders = [
        f"{page.name}:{number}"
        for page in runbooks()
        for number, line in enumerate(page.read_text(encoding="utf-8").splitlines(), start=1)
        if line.lstrip().startswith("|") or "**" in line or line.startswith("#### ")
    ]
    assert offenders == []


PRESSED = re.compile(
    r"[Pp]ress(?:es)? ([A-Z][a-z]+(?: [a-z]+){0,4}?)(?= on\b| again\b|[.,]|$)", re.MULTILINE
)


def test_every_button_a_page_tells_people_to_press_exists_in_the_console() -> None:
    """A runbook once named a button the console does not have. The person on call would
    have looked for it at the worst moment."""
    pages = [*runbooks(), ROOT / "docs" / "operator-guide.md", ROOT / "docs" / "HANDOFF.md"]
    interface = "\n".join(
        path.read_text(encoding="utf-8")
        for path in (ROOT / "ui" / "src").rglob("*.tsx")
        if ".test." not in path.name
    )
    named = [
        (page.name, name)
        for page in pages
        for name in PRESSED.findall(
            page.read_text(encoding="utf-8").replace("*", "").replace("`", "")
        )
    ]
    assert len(named) >= 15, named
    assert [f"{page}: {name}" for page, name in named if name not in interface] == []
