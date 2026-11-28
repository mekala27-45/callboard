"""Where the sheet lives. The sync talks to this interface and never to a vendor directly.

The file backend writes an XLSX workbook. It is what the tests use and what runs when no
spreadsheet credentials are set, so the whole sync, the read back and the comparison work
without an outside account.
"""

from __future__ import annotations

import os
import tempfile
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Protocol

from openpyxl import Workbook, load_workbook

from callboard.reports.tables import Cell

Tabs = dict[str, list[list[Cell]]]


class SheetUnavailable(Exception):
    """The sheet could not be reached or read. Worth another try later."""


class SheetBackend(Protocol):
    name: str

    def write(self, tabs: Tabs) -> None:
        """Replace the sheet with these tabs, whole. A reader never sees half of a write."""

    def read(self) -> Tabs:
        """Every tab as it is now, hand edits included."""


def _number(cell: Cell) -> Decimal | None:
    if cell is None or isinstance(cell, bool):
        return None
    try:
        return Decimal(str(cell).strip())
    except InvalidOperation:
        return None


def same(written: Cell, found: Cell) -> bool:
    """Whether a cell still holds what was written.

    Numbers are compared as numbers: 12.50 and 12.5 are the same amount, whether the sheet
    hands it back as a number or as text. Everything else is compared as text.
    """
    if written is None or written == "":
        return found is None or found == ""
    if found is None:
        return False
    was, now = _number(written), _number(found)
    if was is not None and now is not None:
        return was == now
    return str(found).strip() == str(written).strip()


class FileBackend:
    """An XLSX file on disk. Written to a temporary file first and then moved into place."""

    name = "file"

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    def write(self, tabs: Tabs) -> None:
        book = Workbook()
        blank = book.active
        if blank is not None:
            book.remove(blank)
        for title, rows in tabs.items():
            sheet = book.create_sheet(title=title)
            for row in rows:
                sheet.append(list(row))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        handle, partial = tempfile.mkstemp(dir=self.path.parent, suffix=".partial")
        os.close(handle)
        try:
            book.save(partial)
            os.replace(partial, self.path)
        finally:
            if os.path.exists(partial):
                os.unlink(partial)

    def read(self) -> Tabs:
        if not self.path.is_file():
            raise SheetUnavailable(f"There is no sheet at {self.path} yet.")
        try:
            book = load_workbook(self.path, data_only=True)
        except Exception as exc:  # a truncated or foreign file: say so, do not crash the job
            raise SheetUnavailable(f"The sheet at {self.path} cannot be read: {exc}") from exc
        tabs: Tabs = {}
        for sheet in book.worksheets:
            rows: list[list[Cell]] = []
            for row in sheet.iter_rows(values_only=True):
                cells: list[Cell] = []
                for value in row:
                    if value is None or isinstance(value, str | int):
                        cells.append(value)
                    elif isinstance(value, float | Decimal):
                        cells.append(Decimal(str(value)))
                    else:
                        cells.append(str(value))
                rows.append(cells)
            tabs[sheet.title] = rows
        return tabs
