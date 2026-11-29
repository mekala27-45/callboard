"""The drills, as data. A drill breaks one thing on purpose, on the simulated vendors, and
walks a person through seeing it and fixing it. A completion is a record of who did it.

A runbook that nobody has followed is a guess. These are the ones people can practice.
"""

from __future__ import annotations

from dataclasses import dataclass

NOTE_MIN = 10
MINUTES_MAX = 24 * 60


@dataclass(frozen=True)
class Fault:
    integration: str
    kind: str
    strength: int
    minutes: int


@dataclass(frozen=True)
class Drill:
    key: str
    name: str
    teaches: str
    steps: tuple[str, ...]
    expect: tuple[str, ...]
    recover: tuple[str, ...]
    runbook: str | None = None
    fault: Fault | None = None
    # Ask the vendor to send its newest deliveries again, so there is traffic to act on.
    resend: int = 0


DRILLS: tuple[Drill, ...] = (
    Drill(
        key="vendor_refuses_token",
        name="A vendor refuses our token",
        teaches="What a broken integration looks like on every page, and how to bring it back.",
        fault=Fault("youtube", "token_expiry", 2, 5),
        steps=(
            "Start the fault. YouTube now refuses our token and our credentials.",
            "Systems page: press Run now on the schedule posts.youtube.",
            "Alerts page: wait for the alert, then read its first note.",
        ),
        expect=(
            "Systems: YouTube says Needs reconnect, and the row says what to do.",
            "Alerts: one alert with an owner, a backup and a runbook.",
            "Today: YouTube posts say cannot confirm. None of them says missed.",
        ),
        recover=(
            "Wait five minutes for the fault to end, or clear it on the Chaos page.",
            "Systems page: press Reconnect on YouTube.",
            "The alert resolves by itself within a minute. Nobody closes it by hand.",
        ),
        runbook="integration-reconnect",
    ),
    Drill(
        key="delivery_arrives_again",
        name="The same delivery arrives again and again",
        teaches="That a repeated webhook changes nothing, and where to see that it happened.",
        fault=Fault("subscriptions", "duplicates", 3, 3),
        resend=5,
        steps=(
            "Note the gross revenue of today on the Portfolio page.",
            "Start the fault. The last five revenue deliveries arrive again, and every new "
            "one arrives two to five times.",
            "Wait a minute. Open the Systems page.",
        ),
        expect=(
            "Systems: the webhook table counts duplicates for Subscriptions.",
            "Portfolio: revenue grew only by new sales. No sale is counted twice.",
            "No alert opens. A duplicate is expected and handled.",
        ),
        recover=("Nothing to do. The fault ends by itself after three minutes.",),
    ),
    Drill(
        key="statement_is_late",
        name="The statement is late",
        teaches="That revenue without its statement is shown as not verified, never as fact.",
        fault=Fault("subscriptions", "late_statement", 2, 30),
        steps=(
            "Start the fault before the statement of yesterday is out, early in the morning.",
            "Open the Portfolio page for yesterday and press the revenue of one creator.",
        ),
        expect=(
            "The figure says unverified, and the panel says the statement is not in yet.",
            "The total leaves the unverified cells out and says how many.",
            "After the grace time an alert says the statement is late.",
        ),
        recover=(
            "Nothing to do. The statement comes out three hours late and the next pull stores it.",
            "The figures turn to verified and the alert resolves by itself.",
        ),
        runbook="statement-late",
    ),
    Drill(
        key="portal_changes",
        name="The portal of a vendor changes overnight",
        teaches="How a browser job fails when a page is redesigned, and what it leaves behind.",
        fault=Fault("subscriptions", "portal_change", 2, 20),
        steps=(
            "Start the fault. The sign in page of the portal now has other labels.",
            "On GitHub, open Actions, pick the workflow statement and run it by hand.",
            "Open the run when it has ended.",
        ),
        expect=(
            "The run says: FAILED at the step sign in.",
            "The run kept two files: a screenshot of the page and a trace.",
            "Alerts: the statement job failed, with an owner and a runbook.",
        ),
        recover=(
            "Clear the fault on the Chaos page.",
            "Run the workflow by hand again. It says: handed in.",
            "The alert resolves by itself within a minute.",
        ),
        runbook="statement-job-failed",
    ),
    Drill(
        key="rollback",
        name="Roll a release back",
        teaches="How long it takes to get the last good version live again, measured.",
        steps=(
            "Merge a small harmless change and wait until the live site reports its commit.",
            "Decide to roll back. Note the time.",
            "Revert the merge on main through a pull request and merge it at once. The "
            "revert restores a commit that has passed every check already.",
            "Run the smoke test against the live address until it passes on the old code.",
        ),
        expect=(
            "The live site reports the commit of the revert.",
            "The smoke test passes. No scheduled run was missed in between.",
        ),
        recover=("Nothing. The revert is the recovery.",),
    ),
    Drill(
        key="restore",
        name="Restore the database from a backup",
        teaches="That the nightly backup can be read back, and how long that takes.",
        steps=(
            "The workflow restore does this every week by itself, and reports here.",
            "To do it by hand: run the workflow restore on GitHub.",
        ),
        expect=(
            "The dump restores into an empty database.",
            "Row counts and checksums per table match the ones written beside the dump.",
        ),
        recover=("Nothing. The restore runs beside the live database, never over it.",),
    ),
)

BY_KEY = {drill.key: drill for drill in DRILLS}


def problems(minutes: int, note: str) -> dict[str, str]:
    """What is wrong with a completion record, field by field."""
    found: dict[str, str] = {}
    if not 1 <= minutes <= MINUTES_MAX:
        found["minutes"] = "Give the minutes it took, from 1 to 1440."
    if len(note.strip()) < NOTE_MIN:
        found["note"] = "Say in a sentence what you saw. That is the record."
    return found
