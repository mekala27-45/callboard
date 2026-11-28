"""Every dependency carries a licence from the allow list, or the check fails.

    uv run python scripts/check_licences.py              both halves
    uv run python scripts/check_licences.py --python     the installed Python packages
    python3 scripts/check_licences.py --interface        the packages under ui/

The Python half reads the metadata of what is installed. The interface half asks pnpm. A
licence written as a choice (A OR B) passes when one side is allowed. One written as a sum
(A AND B) needs every part. Standard library only, so the interface job can run it too.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from dataclasses import dataclass
from fnmatch import fnmatchcase
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

# Permissive licences. Anything here may be used without asking.
ALLOWED = frozenset(
    {
        "0BSD",
        "Apache-2.0",
        "BlueOak-1.0.0",
        "BSD-2-Clause",
        "BSD-3-Clause",
        "CC0-1.0",
        "ISC",
        "MIT",
        "MIT-0",
        "PSF-2.0",
        "Python-2.0",
    }
)

# Licences with conditions, allowed for the named package only. Each line says why the
# condition is met. A new package under one of these licences needs its own line.
EXCEPTIONS: dict[str, tuple[str, str]] = {
    "psycopg": ("LGPL-3.0-only", "used as a library, unchanged"),
    "psycopg-binary": ("LGPL-3.0-only", "used as a library, unchanged"),
    "certifi": ("MPL-2.0", "a file of root certificates, unchanged"),
    "hypothesis": ("MPL-2.0", "a test tool, not shipped"),
    "pathspec": ("MPL-2.0", "a development tool, not shipped"),
    "axe-core": ("MPL-2.0", "a test tool, not shipped"),
    "lightningcss*": ("MPL-2.0", "a build tool, not shipped"),
    "caniuse-lite": ("CC-BY-4.0", "browser data read by build tools, not shipped"),
    "@fontsource-variable/schibsted-grotesk": ("OFL-1.1", "a font, served unchanged"),
    "@fontsource/dm-mono": ("OFL-1.1", "a font, served unchanged"),
}

# Older Python packages name their licence in a classifier instead of an expression.
CLASSIFIERS = {
    "Apache Software License": "Apache-2.0",
    "BSD License": "BSD-3-Clause",
    "ISC License (ISCL)": "ISC",
    "MIT License": "MIT",
    "MIT No Attribution License (MIT-0)": "MIT-0",
    "Mozilla Public License 2.0 (MPL 2.0)": "MPL-2.0",
    "Python Software Foundation License": "PSF-2.0",
    "The Unlicense (Unlicense)": "Unlicense",
}


@dataclass(frozen=True)
class Package:
    name: str
    licence: str  # an expression, or empty when the package names none


def parts(expression: str) -> list[list[str]]:
    """An expression as a choice between sums: "A OR (B AND C)" is [[A], [B, C]]."""
    plain = expression.replace("(", " ").replace(")", " ")
    return [
        [term.strip() for term in choice.split(" AND ") if term.strip()]
        for choice in plain.split(" OR ")
    ]


def exception_for(name: str) -> str | None:
    for pattern, (licence, _why) in EXCEPTIONS.items():
        if fnmatchcase(name.lower(), pattern):
            return licence
    return None


def allowed(package: Package) -> bool:
    if not package.licence:
        return False
    granted = exception_for(package.name)
    choices = parts(package.licence)
    return any(
        bool(choice) and all(term in ALLOWED or term == granted for term in choice)
        for choice in choices
    )


def python_packages() -> list[Package]:
    found: list[Package] = []
    for dist in metadata.distributions():
        name = dist.metadata["Name"]
        if name.lower() == "callboard":
            continue
        expression = dist.metadata.get("License-Expression") or ""
        if not expression:
            named = [
                line.rsplit(" :: ", 1)[-1]
                for line in dist.metadata.get_all("Classifier") or []
                if line.startswith("License ::")
            ]
            known = [CLASSIFIERS[one] for one in named if one in CLASSIFIERS]
            expression = " AND ".join(known) if known and len(known) == len(named) else ""
        if not expression:
            # The last place a package may say it: a short licence field such as "MIT".
            stated = (dist.metadata.get("License") or "").strip()
            expression = stated if stated and "\n" not in stated and len(stated) < 40 else ""
        found.append(Package(name, expression))
    return sorted(found, key=lambda package: package.name.lower())


def interface_packages() -> list[Package]:
    listed = subprocess.run(
        ["pnpm", "licenses", "list", "--json"],
        cwd=ROOT / "ui",
        check=True,
        capture_output=True,
        text=True,
    )
    by_licence: dict[str, list[dict[str, object]]] = json.loads(listed.stdout)
    found = [
        Package(str(package["name"]), "" if licence == "Unknown" else licence)
        for licence, packages in by_licence.items()
        for package in packages
    ]
    return sorted(found, key=lambda package: package.name.lower())


def report(what: str, packages: list[Package], show: bool) -> int:
    refused = [package for package in packages if not allowed(package)]
    if show:
        for package in packages:
            print(f"  {package.name}: {package.licence or 'no licence named'}")
    for package in refused:
        print(f"REFUSED {what}: {package.name} is under {package.licence or 'no named licence'}")
    licences = len({package.licence for package in packages})
    verdict = "all allowed" if not refused else f"{len(refused)} refused"
    print(f"{what}: {len(packages)} packages under {licences} licences, {verdict}.")
    return len(refused)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--python", action="store_true", help="only the Python packages")
    parser.add_argument("--interface", action="store_true", help="only the packages under ui/")
    parser.add_argument("--list", action="store_true", help="print every package")
    args = parser.parse_args(argv)
    both = not args.python and not args.interface

    refused = 0
    if args.python or both:
        refused += report("Python", python_packages(), args.list)
    if args.interface or both:
        refused += report("Interface", interface_packages(), args.list)
    if refused:
        print("Add a permissive licence to ALLOWED, or name the package under EXCEPTIONS.")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
