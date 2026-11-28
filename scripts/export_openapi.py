"""Write the service interface to openapi.json. The interface types are generated from it.

    uv run python scripts/export_openapi.py            write the file
    uv run python scripts/export_openapi.py --check    fail if the file is out of date

CI runs the check, then regenerates ui/src/api/schema.d.ts and fails on any difference. So a
change to a route that the interface has not seen cannot be merged.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from callboard.context import build_context
from callboard.settings import Settings
from callboard.web.app import create_console_app

TARGET = Path(__file__).resolve().parent.parent / "openapi.json"


def build() -> dict[str, Any]:
    """The contract with demo mode on, so the demo sign in routes are part of it. Nothing
    here connects to a database: the engine is made and never used."""
    settings = Settings(
        database_url="postgresql+psycopg://nobody@127.0.0.1:1/none",
        secret_key="export",
        webhook_secret="export",
        machine_token="export",
        public_base_url="http://127.0.0.1:8000",
        internal_base_url="http://127.0.0.1:8000",
        demo_mode=True,
        environment="export",
        commit="export",
    )
    ctx = build_context(settings)
    try:
        return create_console_app(ctx).openapi()
    finally:
        ctx.upstream.close()
        ctx.engine.dispose()


def render() -> str:
    return json.dumps(build(), indent=2, sort_keys=True) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    options = parser.parse_args(argv)
    wanted = render()
    if options.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.is_file() else ""
        if current != wanted:
            print("openapi.json is out of date. Run: uv run python scripts/export_openapi.py")
            return 1
        print("openapi.json is current.")
        return 0
    TARGET.write_text(wanted, encoding="utf-8")
    print(f"Wrote {TARGET.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
