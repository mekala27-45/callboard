"""The schedules, as data. The seed writes them. Owners and runbooks are part of each row."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from callboard.domain.terms import Platform


@dataclass(frozen=True)
class ScheduleSpec:
    name: str
    job_type: str
    cron: str
    window_minutes: int
    runbook: str
    integration: str | None = None
    payload: dict[str, Any] = field(default_factory=dict)


def _social() -> list[ScheduleSpec]:
    specs: list[ScheduleSpec] = []
    for offset, platform in enumerate(Platform):
        # Posts every ten minutes, each platform on its own minute so the pulls do not bunch.
        specs.append(
            ScheduleSpec(
                name=f"posts.{platform.value}",
                job_type="pull_posts",
                cron=f"{offset * 2}-59/10 * * * *",
                window_minutes=30,
                runbook="data-stale",
                integration=platform.value,
                payload={"platform": platform.value},
            )
        )
        # Daily metrics a little after six in the morning, for the three days still settling.
        specs.append(
            ScheduleSpec(
                name=f"metrics.{platform.value}",
                job_type="pull_metrics",
                cron=f"{15 + offset * 5} 6 * * *",
                window_minutes=26 * 60,
                runbook="data-stale",
                integration=platform.value,
                payload={"platform": platform.value},
            )
        )
    return specs


SCHEDULES: tuple[ScheduleSpec, ...] = (
    *_social(),
    ScheduleSpec(
        name="statement",
        job_type="pull_statement",
        cron="5-59/30 * * * *",
        window_minutes=90,
        runbook="statement-late",
        integration="subscriptions",
    ),
    ScheduleSpec(
        name="link-summary",
        job_type="pull_link_summary",
        cron="10-59/30 * * * *",
        window_minutes=90,
        runbook="break-open",
        integration="links",
    ),
    ScheduleSpec(
        name="sweep",
        job_type="sweep_figures",
        cron="*/5 * * * *",
        window_minutes=20,
        runbook="schedule-missed",
    ),
    ScheduleSpec(
        name="alerts",
        job_type="evaluate_alerts",
        cron="* * * * *",
        window_minutes=10,
        runbook="schedule-missed",
    ),
    # The agency sheet is written every hour and read back half an hour later, so a hand
    # edit is found within the hour.
    ScheduleSpec(
        name="sheet.sync",
        job_type="sync_sheet",
        cron="20 * * * *",
        window_minutes=150,
        runbook="sheet-drift",
    ),
    ScheduleSpec(
        name="sheet.check",
        job_type="check_sheet",
        cron="50 * * * *",
        window_minutes=150,
        runbook="sheet-drift",
    ),
    # The file the legacy script used to write, kept in its old shape for two weeks after
    # the cutover. The statement of yesterday is out by then on a normal day.
    ScheduleSpec(
        name="legacy.morning_report",
        job_type="write_morning_report",
        cron="30 7 * * *",
        window_minutes=26 * 60,
        runbook="schedule-missed",
    ),
    ScheduleSpec(
        name="prune",
        job_type="prune",
        cron="30 4 * * *",
        window_minutes=26 * 60,
        runbook="schedule-missed",
    ),
)
