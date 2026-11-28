"""Reads the daily statement file and refuses anything that is not whole and well formed."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import date, datetime

from callboard.domain.terms import RevenueType
from callboard.ingest.payloads import UnknownShape

COLUMNS = "event_id,creator,type,gross_cents,fee_cents,net_cents,occurred_at"
_HEADER = re.compile(
    r"^# statement day=(?P<day>\S+) timezone=(?P<tz>\S+) period_start=(?P<start>\S+) "
    r"period_end=(?P<end>\S+) currency=(?P<currency>\S+)$"
)
_TRAILER = re.compile(r"^# rows=(?P<rows>\d+) sha256=(?P<digest>[0-9a-f]{64})$")


class StatementCorrupt(Exception):
    """The file is cut off or altered: its trailer does not match its lines. Never ingested."""


@dataclass(frozen=True)
class StatementLine:
    event_id: str
    creator: str
    type: str
    gross_cents: int
    fee_cents: int
    net_cents: int
    occurred_at: datetime


@dataclass(frozen=True)
class ParsedStatement:
    day: date
    timezone: str
    period_start: datetime
    period_end: datetime
    checksum: str
    lines: tuple[StatementLine, ...]


def parse_statement(body: str, *, expected_day: date, expected_tz: str) -> ParsedStatement:
    rows = body.rstrip("\n").split("\n")
    if len(rows) < 3:
        raise UnknownShape("statement", "The file has no header, columns or trailer.", body[:2000])
    header, columns, *lines, trailer = rows
    head = _HEADER.match(header)
    if head is None:
        raise UnknownShape("statement", "The header line is not in a known form.", header[:500])
    if columns != COLUMNS:
        raise UnknownShape("statement", f"The columns changed: {columns[:200]}", columns[:500])
    tail = _TRAILER.match(trailer)
    if tail is None:
        raise StatementCorrupt("The statement has no trailer line. The download may be cut off.")
    digest = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    if int(tail["rows"]) != len(lines) or tail["digest"] != digest:
        raise StatementCorrupt(
            f"The trailer says {tail['rows']} rows and the file has {len(lines)}, "
            "or the checksum does not match."
        )
    if head["day"] != expected_day.isoformat() or head["tz"] != expected_tz:
        raise UnknownShape(
            "statement",
            f"Asked for {expected_day} in {expected_tz}, got {head['day']} in {head['tz']}.",
            header[:500],
        )
    if head["currency"] != "USD":
        raise UnknownShape("statement", f"Unexpected currency {head['currency']}.", header[:500])

    known_types = {kind.value for kind in RevenueType}
    parsed: list[StatementLine] = []
    for number, line in enumerate(lines, start=1):
        parts = line.split(",")
        try:
            event_id, creator, kind, gross, fee, net, occurred_at = parts
            row = StatementLine(
                event_id=event_id,
                creator=creator,
                type=kind,
                gross_cents=int(gross),
                fee_cents=int(fee),
                net_cents=int(net),
                occurred_at=datetime.fromisoformat(occurred_at),
            )
        except ValueError as exc:
            raise UnknownShape("statement", f"Line {number} cannot be read.", line[:500]) from exc
        if row.type not in known_types or row.net_cents != row.gross_cents - row.fee_cents:
            raise UnknownShape("statement", f"Line {number} breaks a rule.", line[:500])
        parsed.append(row)
    return ParsedStatement(
        day=expected_day,
        timezone=head["tz"],
        period_start=datetime.fromisoformat(head["start"]),
        period_end=datetime.fromisoformat(head["end"]),
        checksum=digest,
        lines=tuple(parsed),
    )
