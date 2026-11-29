"""The alert rules, as data. Each one has a severity, an owner role, a backup and a runbook.

The key is also the name of the runbook page under docs/runbooks.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from callboard.domain.terms import Role, Severity


@dataclass(frozen=True)
class RuleSpec:
    key: str
    name: str
    description: str
    severity: Severity
    owner: Role
    backup: Role
    threshold: dict[str, Any] = field(default_factory=dict)

    @property
    def runbook(self) -> str:
        return self.key.replace("_", "-")


RULES: tuple[RuleSpec, ...] = (
    RuleSpec(
        key="integration_reconnect",
        name="An integration needs to be reconnected",
        description="A vendor refused our credentials after one refresh. Pulls have stopped.",
        severity=Severity.HIGH,
        owner=Role.OPS_MANAGER,
        backup=Role.ADMIN,
    ),
    RuleSpec(
        key="job_failed",
        name="A job failed three times",
        description="The same job has failed three times or has run out of attempts.",
        severity=Severity.HIGH,
        owner=Role.OPS_MANAGER,
        backup=Role.ADMIN,
        threshold={"attempts": 3},
    ),
    RuleSpec(
        key="schedule_missed",
        name="A schedule has no good run inside its window",
        description="A scheduled job did not finish well in the time it is given.",
        severity=Severity.HIGH,
        owner=Role.OPS_MANAGER,
        backup=Role.ADMIN,
    ),
    RuleSpec(
        key="data_stale",
        name="Data is stale",
        description="Posting or social data for a platform is older than its limit.",
        severity=Severity.MEDIUM,
        owner=Role.OPS_MANAGER,
        backup=Role.ADMIN,
        threshold={"posts_minutes": 30},
    ),
    RuleSpec(
        key="break_open",
        name="A reconciliation break is open past its grace period",
        description="Our events and the controlling source still differ after the repair.",
        severity=Severity.HIGH,
        owner=Role.FINANCE,
        backup=Role.OPS_MANAGER,
        threshold={"minutes": 30},
    ),
    RuleSpec(
        key="statement_late",
        name="The daily statement is late",
        description="The statement for a closed day was due by 4 AM and is not in.",
        severity=Severity.MEDIUM,
        owner=Role.FINANCE,
        backup=Role.OPS_MANAGER,
    ),
    RuleSpec(
        key="queue_lag",
        name="The queue is falling behind",
        description="The oldest waiting job has been due for longer than the limit.",
        severity=Severity.MEDIUM,
        owner=Role.OPS_MANAGER,
        backup=Role.ADMIN,
        threshold={"minutes": 10},
    ),
    RuleSpec(
        key="dead_letters",
        name="Dead letters are waiting",
        description="Deliveries or batches were set aside and need a person.",
        severity=Severity.MEDIUM,
        owner=Role.OPS_MANAGER,
        backup=Role.ADMIN,
        threshold={"count": 1},
    ),
    RuleSpec(
        key="token_expiring",
        name="A credential expires within seven days",
        description="A vendor credential is close to its end date and should be rotated.",
        severity=Severity.LOW,
        owner=Role.OPS_MANAGER,
        backup=Role.ADMIN,
        threshold={"days": 7},
    ),
    RuleSpec(
        key="monitor_failed",
        name="The outside monitor failed",
        description="The check that runs outside the system failed or stopped reporting.",
        severity=Severity.HIGH,
        owner=Role.ADMIN,
        backup=Role.OPS_MANAGER,
        threshold={"silent_minutes": 45},
    ),
    RuleSpec(
        key="sheet_drift",
        name="The agency sheet differs from what was written",
        description="The read back found cells that no longer hold what the sync wrote.",
        severity=Severity.MEDIUM,
        owner=Role.FINANCE,
        backup=Role.OPS_MANAGER,
    ),
    RuleSpec(
        key="statement_job_failed",
        name="The statement job failed",
        description="The browser job that downloads the statement from the vendor portal "
        "failed or has stopped reporting. No file was handed in.",
        severity=Severity.MEDIUM,
        owner=Role.OPS_MANAGER,
        backup=Role.ADMIN,
        threshold={"silent_hours": 26},
    ),
    RuleSpec(
        key="model_spend",
        name="Model spend is near the budget for today",
        description="Calls to the model have used most of the daily budget. At the budget "
        "the model is no longer called and notes are written from the rules.",
        severity=Severity.LOW,
        owner=Role.ADMIN,
        backup=Role.OPS_MANAGER,
        threshold={"percent": 80},
    ),
)
