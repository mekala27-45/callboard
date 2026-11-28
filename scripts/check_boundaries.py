"""Two boundaries the build depends on. CI runs this and fails on any line it prints.

1. The simulator is a vendor. Code outside callboard/upstream never imports it and never reads
   the upstream schema. The one exception is callboard/asgi.py, which mounts both applications
   in one process.
2. callboard/domain holds pure rules. It imports nothing from web, db, ingest, queue, trust,
   ops, ai or upstream, and no HTTP or database library.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "callboard"

MAY_IMPORT_UPSTREAM = {PACKAGE / "asgi.py"}
DOMAIN_FORBIDDEN = (
    "callboard.web",
    "callboard.db",
    "callboard.ingest",
    "callboard.queue",
    "callboard.trust",
    "callboard.ops",
    "callboard.ai",
    "callboard.upstream",
    "callboard.context",
    "httpx2",
    "sqlalchemy",
    "psycopg",
    "fastapi",
)
UPSTREAM_SCHEMA = re.compile(r"""(?i)\b(from|join|into|update|table|schema)\b[\s="']+upstream\b""")


def imported_modules(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.append((node.lineno, node.module))
    return found


def starts_with(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


def check() -> list[str]:
    problems: list[str] = []
    for path in sorted(PACKAGE.rglob("*.py")):
        relative = path.relative_to(ROOT)
        in_upstream = PACKAGE / "upstream" in path.parents
        in_domain = PACKAGE / "domain" in path.parents
        if "migrations" in path.parts:
            continue
        for line, module in imported_modules(path):
            if (
                starts_with(module, "callboard.upstream")
                and not in_upstream
                and path not in MAY_IMPORT_UPSTREAM
            ):
                problems.append(f"{relative}:{line} imports the simulator ({module})")
            if in_domain and any(starts_with(module, bad) for bad in DOMAIN_FORBIDDEN):
                problems.append(f"{relative}:{line} domain code imports {module}")
        if not in_upstream and path not in MAY_IMPORT_UPSTREAM:
            for number, text in enumerate(path.read_text(encoding="utf-8").splitlines(), start=1):
                if UPSTREAM_SCHEMA.search(text):
                    problems.append(f"{relative}:{number} reads the upstream schema")
    return problems


def main() -> int:
    problems = check()
    for problem in problems:
        print(problem)
    if problems:
        print(f"{len(problems)} boundary problem(s).")
        return 1
    print("Boundaries hold.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
