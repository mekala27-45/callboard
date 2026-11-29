"""Write docs/data-dictionary.md from the models and from docs/data-dictionary.toml.

    uv run python scripts/data_dictionary.py            write the file
    uv run python scripts/data_dictionary.py --check    fail if the file is out of date

Types, keys and constraints are read from the models, so that half cannot drift. What a
table, a column or a metric means is written by hand in the toml file. A table or a column
without a line there stops this script, and so does a line for a column that is gone. A test
runs the check, so a new column cannot be merged without a sentence that says what it is.
"""

from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path
from typing import Any

from sqlalchemy import CheckConstraint, Index, MetaData, Table, UniqueConstraint
from sqlalchemy.dialects import postgresql
from sqlalchemy.schema import Column

from callboard.db.models import Base
from callboard.upstream.models import SimBase

ROOT = Path(__file__).resolve().parent.parent
SOURCE = ROOT / "docs" / "data-dictionary.toml"
TARGET = ROOT / "docs" / "data-dictionary.md"
DIALECT = postgresql.dialect()  # type: ignore[no-untyped-call]

INTRO = """# Data dictionary

Every table and column, and every metric with the SQL that computes it.

This file is written by `scripts/data_dictionary.py`. Types, keys and rules come from the
models. The sentences come from `docs/data-dictionary.toml`. Change them there. A test fails
when a column has no sentence or when this file is out of date.

## What holds everywhere

- **Money** is integer cents in US dollars. No amount is ever a float.
- **Times** are stored in UTC, as `timestamp with time zone`.
- **Days** are agency days in America/New_York. A column named `day` holds one. A day is 23,
  24 or 25 hours long.
- **A figure** is never a bare number. It carries its source, its period, its time zone,
  gross or net, when it was pulled and a status.

| Status | Meaning |
| --- | --- |
| verified | The number agrees with its controlling source. |
| unverified | The controlling source is not in yet, or the day is still settling. |
| stale | The number is older than it may be. The source may have changed it since. |
| mismatch | The number and its controlling source differ, and the day has settled. |

A total adds up verified cells only. It says how many cells it leaves out and why. What the
other cells would add is offered beside it as an estimate, and is never added in.
"""

METRICS_HEAD = """## Metrics

In the SQL, `:first` and `:last` are the first and the last agency day of a period, both
included. The first column of a result is the value. For a figure the second column is the
number of cells the value leaves out, because they are not verified.

`tests/integration/test_dictionary_sql.py` runs each statement and compares it with what the
console shows for the same period.
"""


class Incomplete(Exception):
    """The toml file and the models do not describe the same tables and columns."""


def load(source: Path = SOURCE) -> dict[str, Any]:
    with source.open("rb") as handle:
        return tomllib.load(handle)


def _kind(column: Column[Any]) -> str:
    words = [column.type.compile(dialect=DIALECT).lower()]
    if column.primary_key:
        words.append("key")
    elif column.unique:
        words.append("unique")
    for key in column.foreign_keys:
        words.append(f"refers to {key.target_fullname.rsplit('.', 1)[0]}")
    if column.nullable and not column.primary_key:
        words.append("may be empty")
    return ", ".join(words)


def _cell(text: str) -> str:
    return text.replace("|", "\\|")


def _expression(part: Any) -> str:
    """A column of an index by its bare name, anything else as the SQL it is."""
    return part.name if isinstance(part, Column) else str(part.compile(dialect=DIALECT))


def _rules(table: Table) -> list[str]:
    """What the database itself holds for the table, in the order the models give it."""
    lines: list[str] = []
    for constraint in sorted(table.constraints, key=lambda c: str(c.name or "")):
        if isinstance(constraint, CheckConstraint):
            lines.append(f"- `{constraint.name}`: `{constraint.sqltext}`")
        elif isinstance(constraint, UniqueConstraint) and len(constraint.columns) > 1:
            columns = ", ".join(column.name for column in constraint.columns)
            lines.append(f"- One row per `({columns})`.")
    for index in sorted(table.indexes, key=lambda i: str(i.name or "")):
        if not isinstance(index, Index) or not index.unique:
            continue
        columns = ", ".join(_expression(expression) for expression in index.expressions)
        where = index.dialect_options["postgresql"]["where"]
        only = f" among rows where `{where}`" if where is not None else ""
        lines.append(f"- One row per `({columns})`{only}.")
    return lines


def _tables(schema: str, metadata: MetaData, described: dict[str, dict[str, str]]) -> list[str]:
    tables = {table.name: table for table in metadata.sorted_tables}
    missing = sorted(tables.keys() - described.keys())
    unknown = sorted(described.keys() - tables.keys())
    problems = [f"{schema}.{name} has no entry" for name in missing]
    problems += [f"{schema}.{name} is no table" for name in unknown]
    out: list[str] = []
    for name in sorted(tables.keys() & described.keys()):
        table, sentences = tables[name], described[name]
        names = [column.name for column in table.columns]
        for column_name in names:
            if not sentences.get(column_name, "").strip():
                problems.append(f"{schema}.{name}.{column_name} has no sentence")
        for key in sorted(sentences.keys() - set(names) - {"_"}):
            problems.append(f"{schema}.{name}.{key} is no column")
        if not sentences.get("_", "").strip():
            problems.append(f"{schema}.{name} has no sentence of its own")
        out += [f"### {schema}.{name}", "", sentences.get("_", ""), ""]
        out += ["| Column | Type | Meaning |", "| --- | --- | --- |"]
        for column in table.columns:
            meaning = _cell(sentences.get(column.name, ""))
            out.append(f"| `{column.name}` | {_kind(column)} | {meaning} |")
        rules = _rules(table)
        if rules:
            out += ["", "Held by the database:", "", *rules]
        out.append("")
    if problems:
        raise Incomplete("; ".join(problems))
    return out


def _metrics(metrics: list[dict[str, str]]) -> list[str]:
    out = [METRICS_HEAD]
    for metric in metrics:
        out += [
            f"### {metric['name']}",
            "",
            metric["definition"],
            "",
            "| | |",
            "| --- | --- |",
            f"| Unit | {_cell(metric['unit'])} |",
            f"| Days and time zone | {_cell(metric['days'])} |",
            f"| Gross or net | {_cell(metric['basis'])} |",
            f"| Controlling source | {_cell(metric['control'])} |",
            "",
            "```sql",
            metric["sql"].strip(),
            "```",
            "",
        ]
    return out


def _objects(objects: list[dict[str, str]]) -> list[str]:
    out = [
        "## Functions, views and triggers",
        "",
        "They are made in the migrations. The models do not know them.",
        "",
        "| Name | Kind | Meaning |",
        "| --- | --- | --- |",
    ]
    out += [f"| `{o['name']}` | {o['kind']} | {_cell(o['meaning'])} |" for o in objects]
    version = "The table `app.alembic_version` holds one row: the migration the schema is at."
    out += ["", version, ""]
    return out


def render(described: dict[str, Any] | None = None) -> str:
    described = load() if described is None else described
    lines = [INTRO]
    lines += _metrics(described["metric"])
    lines += [
        "## Tables of the console",
        "",
        "The schema `app`. The service is the only writer.",
        "",
        *_tables("app", Base.metadata, described["app"]),
    ]
    lines += _objects(described["object"])
    lines += [
        "## Tables of the vendor side",
        "",
        "The schema `upstream`. It belongs to the simulated vendors and holds what really",
        "happened. The console never reads it. It reaches the vendors over HTTP, the way it",
        "would reach real ones.",
        "",
        *_tables("upstream", SimBase.metadata, described["upstream"]),
    ]
    return "\n".join(lines).rstrip("\n") + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="compare, do not write")
    options = parser.parse_args(argv)
    try:
        wanted = render()
    except Incomplete as problem:
        print(f"docs/data-dictionary.toml is incomplete: {problem}")
        return 1
    if options.check:
        current = TARGET.read_text(encoding="utf-8") if TARGET.is_file() else ""
        if current != wanted:
            print(
                "docs/data-dictionary.md is out of date. "
                "Run: uv run python scripts/data_dictionary.py"
            )
            return 1
        print("docs/data-dictionary.md is current.")
        return 0
    TARGET.write_text(wanted, encoding="utf-8")
    print(f"Wrote {TARGET.name}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
