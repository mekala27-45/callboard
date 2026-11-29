# The host is down

This page is not tied to an alert rule. A service that is down cannot raise its own alert. The outside monitor notices and opens an issue labeled incident on GitHub.

## What it means

The live address does not answer, or answers 502 or 503 from the edge of the host. Nobody can open the console. Nothing is lost while it is down: the vendors keep their data, the statements stay on the portal, and the schedules catch up when the service is back. A schedule that was missed runs once, not once per missed turn.

## Check first

1. Is it the host or the service? Open the status page of the host.
2. The dashboard of the host, the service `callboard`: is the last deploy live, failed or still in progress?
3. The log of the service. A start that fails says why in its first lines. `boot.refused` names a setting. `boot.database_not_ready` means the database, and the page for a lost database applies.
4. Was a setting changed or a deploy made just before? That is the first suspect.

## Fix

- **A deploy failed.** The host keeps serving the release before it. If it does not, see the page for a bad deploy.
- **The service keeps restarting.** Read the reason in the log and fix that setting. A wrong database address is refused with a message that says what to change.
- **Out of memory.** The instance has 512 MB and the processes use about 300. If the log says the instance was killed for memory, restart it and look at what grew. Do not raise the plan first.
- **The host has an outage.** Wait. Nothing needs to be done when it ends.

## Verify

- `/healthz` answers 200 and `/status` reports the commit on main.
- The smoke test passes against the live address.
- Systems page: the scheduler ticked within the last minute, and the lamps are OK or say what they wait for.
- The monitor closes its issue on the next pass, within 15 minutes.

## Escalate

To the backup owner after 30 minutes without a cause. Say what the log shows and what was already tried.
