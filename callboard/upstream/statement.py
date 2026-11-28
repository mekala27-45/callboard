"""The daily statement of the subscription platform. The controlling source for revenue.

One line per transaction, a header that states the period, and a trailer with the row count
and a checksum so a cut off download can be told from a complete one.
"""

from __future__ import annotations

import hashlib
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from callboard.domain.days import day_close, day_start
from callboard.upstream.models import TruthRevenue
from callboard.upstream.truth import as_utc

COLUMNS = "event_id,creator,type,gross_cents,fee_cents,net_cents,occurred_at"
COLUMNS_V2 = "event_id,creator,type,amount,fee,net,occurred_at"
FEE_PERCENT = 20


def vendor_fee(gross_cents: int) -> int:
    """The platform keeps twenty percent, rounded half away from zero, with the sign of the sale.

    Written here on purpose and not shared with the console. The console computes the fee by
    its own rule, and the reconciliation would show any disagreement.
    """
    magnitude = (abs(gross_cents) * FEE_PERCENT + 50) // 100
    return magnitude if gross_cents >= 0 else -magnitude


def build_statement(db: Session, day: date, tz: str, *, shape: str = "v1") -> str:
    events = db.scalars(
        select(TruthRevenue)
        .where(TruthRevenue.day == day)
        .order_by(TruthRevenue.occurred_at, TruthRevenue.event_id)
    ).all()
    lines: list[str] = []
    for event in events:
        fee = vendor_fee(event.gross_cents)
        net = event.gross_cents - fee
        if shape == "v2":
            amounts = f"{event.gross_cents / 100:.2f},{fee / 100:.2f},{net / 100:.2f}"
        else:
            amounts = f"{event.gross_cents},{fee},{net}"
        lines.append(
            f"{event.event_id},{event.creator_ref},{event.type},{amounts},{as_utc(event.occurred_at)}"
        )
    digest = hashlib.sha256("\n".join(lines).encode()).hexdigest()
    header = (
        f"# statement day={day.isoformat()} timezone={tz} "
        f"period_start={as_utc(day_start(day, tz))} period_end={as_utc(day_close(day, tz))} "
        "currency=USD"
    )
    return "\n".join(
        [
            header,
            COLUMNS_V2 if shape == "v2" else COLUMNS,
            *lines,
            f"# rows={len(lines)} sha256={digest}",
            "",
        ]
    )
