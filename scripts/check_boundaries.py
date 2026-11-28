"""Three boundaries the build depends on. CI runs this and fails on any line it prints.

1. The simulator is a vendor. Code outside callboard/upstream never imports it and never reads
   the upstream schema. The two exceptions are callboard/asgi.py, which mounts both
   applications in one process, and callboard/boot.py, which prepares both before the first
   request.
2. callboard/domain holds pure rules. It imports nothing from web, db, ingest, queue, trust,
   ops, ai or upstream, and no HTTP or database library.
3. The time of day comes from the Clock in the context, so a test can set it. Only
   callboard/clock.py reads the system clock. Only callboard/boot.py sleeps, while it waits
   for the database before anything else has started.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "callboard"

MAY_IMPORT_UPSTREAM = ("asgi.py", "boot.py")
MAY_USE_SYSTEM_TIME = ("clock.py", "boot.py")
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
SYSTEM_TIME = {
    ("datetime", "now"),
    ("datetime", "utcnow"),
    ("datetime", "today"),
    ("date", "today"),
    ("time", "time"),
    ("time", "sleep"),
}


def imported_modules(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found.extend((node.lineno, alias.name) for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            found.append((node.lineno, node.module))
    return found


def system_time_uses(tree: ast.AST) -> list[tuple[int, str]]:
    return [
        (node.lineno, f"{node.value.id}.{node.attr}")
        for node in ast.walk(tree)
        if isinstance(node, ast.Attribute)
        and isinstance(node.value, ast.Name)
        and (node.value.id, node.attr) in SYSTEM_TIME
    ]


def starts_with(module: str, prefix: str) -> bool:
    return module == prefix or module.startswith(prefix + ".")


def check(package: Path = PACKAGE) -> list[str]:
    problems: list[str] = []
    for path in sorted(package.rglob("*.py")):
        if "migrations" in path.parts:
            continue
        relative = path.relative_to(package.parent)
        inside = path.relative_to(package)
        in_upstream = inside.parts[0] == "upstream"
        in_domain = inside.parts[0] == "domain"
        knows_upstream = in_upstream or str(inside) in MAY_IMPORT_UPSTREAM
        source = path.read_text(encoding="utf-8")
        tree = ast.parse(source, filename=str(path))
        for line, module in imported_modules(tree):
            if starts_with(module, "callboard.upstream") and not knows_upstream:
                problems.append(f"{relative}:{line} imports the simulator ({module})")
            if in_domain and any(starts_with(module, bad) for bad in DOMAIN_FORBIDDEN):
                problems.append(f"{relative}:{line} domain code imports {module}")
        if not knows_upstream:
            for number, text in enumerate(source.splitlines(), start=1):
                if UPSTREAM_SCHEMA.search(text):
                    problems.append(f"{relative}:{number} reads the upstream schema")
        if str(inside) not in MAY_USE_SYSTEM_TIME:
            for line, call in system_time_uses(tree):
                problems.append(f"{relative}:{line} uses {call}; take the time from the Clock")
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
