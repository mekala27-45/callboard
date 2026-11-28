"""Who covers an account on a given day.

An account has a primary operator and, usually, a backup. It is covered on a day when at
least one of them is in. This is the rule the coverage page, the absence form and the
reassign form all use, so they cannot disagree.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Cover:
    covered: bool
    by: int | None  # who posts that day
    reason: str


def cover(*, primary_id: int, primary_out: bool, backup_id: int | None, backup_out: bool) -> Cover:
    if not primary_out:
        return Cover(True, primary_id, "The primary operator is in.")
    if backup_id is None:
        return Cover(False, None, "The primary operator is out and there is no backup.")
    if backup_out:
        return Cover(False, None, "The primary operator and the backup are both out.")
    return Cover(True, backup_id, "The primary operator is out. The backup covers.")
