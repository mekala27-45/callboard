"""The Figure contract. One shape for every number the service hands out.

Every field is required. A figure cannot be built without saying where it came from, what
period and time zone it covers, whether it is gross or net, when it was pulled and what its
status is. The interface has the same shape, generated from this one.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict

from callboard.domain.days import day_close, day_start
from callboard.domain.terms import Status
from callboard.settings import AGENCY_TZ

Unit = Literal["usd_cents", "count"]
Basis = Literal["gross", "net", "count"]

# When a total leaves cells out, its lamp shows the most serious reason among them.
_SERIOUS = {Status.MISMATCH: 3, Status.STALE: 2, Status.UNVERIFIED: 1, Status.VERIFIED: 0}


class Exclusion(BaseModel):
    model_config = ConfigDict(frozen=True)

    status: Status
    reason: str
    cells: int


class Figure(BaseModel):
    model_config = ConfigDict(frozen=True)

    value: int | None
    unit: Unit
    status: Status
    reason: str
    source: str
    period_start: datetime
    period_end: datetime
    timezone: str
    basis: Basis
    pulled_at: datetime | None
    run_id: int | None
    cells: int
    excluded: int
    exclusions: list[Exclusion]
    estimate: int | None
    restated: bool


@dataclass
class Tally:
    """Adds cells up. Verified cells go into the value. The rest are counted and explained."""

    cells: int = 0
    verified: int = 0
    value: int = 0
    estimate: int = 0
    known: int = 0
    pulled_at: datetime | None = None
    run_id: int | None = None
    restated: bool = False
    sources: set[str] = field(default_factory=set)
    excluded: Counter[tuple[str, str]] = field(default_factory=Counter)

    def add(
        self,
        *,
        status: str,
        reason: str,
        cells: int,
        value: int,
        known: int,
        pulled_at: datetime | None,
        run_id: int | None,
        restated: bool,
        sources: Iterable[str],
    ) -> None:
        """One group of cells that share a status and a reason. `value` is their sum and
        `known` is how many of them hold a value at all. `sources` names every source the
        group draws on: followers across five platforms come from five vendors, not one."""
        self.cells += cells
        self.estimate += value
        self.known += known
        self.restated = self.restated or restated
        self.sources.update(source for source in sources if source != "none")
        if pulled_at is not None and (self.pulled_at is None or pulled_at > self.pulled_at):
            self.pulled_at = pulled_at
            self.run_id = run_id
        if status == Status.VERIFIED:
            self.verified += cells
            self.value += value
        else:
            self.excluded[(status, reason)] += cells

    def merge(self, other: Tally) -> None:
        self.cells += other.cells
        self.verified += other.verified
        self.value += other.value
        self.estimate += other.estimate
        self.known += other.known
        self.restated = self.restated or other.restated
        self.sources |= other.sources
        self.excluded.update(other.excluded)
        if other.pulled_at is not None and (
            self.pulled_at is None or other.pulled_at > self.pulled_at
        ):
            self.pulled_at = other.pulled_at
            self.run_id = other.run_id

    def figure(self, *, unit: Unit, basis: Basis, first: date, last: date) -> Figure:
        left_out = self.cells - self.verified
        exclusions = [
            Exclusion(status=Status(status), reason=reason, cells=count)
            for (status, reason), count in sorted(
                self.excluded.items(), key=lambda item: (-_SERIOUS[Status(item[0][0])], -item[1])
            )
        ]
        if self.cells == 0:
            status, reason = Status.UNVERIFIED, "Nothing is expected for this period."
        elif left_out == 0:
            status = Status.VERIFIED
            reason = "Every cell is verified." if self.cells > 1 else "Verified."
        else:
            status = exclusions[0].status
            reason = (
                f"Leaves out {left_out:,} of {self.cells:,} cells. {exclusions[0].reason}"
                if self.cells > 1
                else exclusions[0].reason
            )
        # A total only counts verified cells. What the rest would add is offered beside it,
        # labelled as an estimate, and only when there is something to estimate from.
        estimate = self.estimate if left_out and self.known else None
        value = self.value if self.verified else None
        return Figure(
            value=value,
            unit=unit,
            status=status,
            reason=reason,
            source=", ".join(sorted(self.sources)) or "none",
            period_start=day_start(first),
            period_end=day_close(last),
            timezone=AGENCY_TZ,
            basis=basis,
            pulled_at=self.pulled_at,
            run_id=self.run_id,
            cells=self.cells,
            excluded=left_out,
            exclusions=exclusions,
            estimate=estimate,
            restated=self.restated,
        )
