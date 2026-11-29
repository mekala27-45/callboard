# The outside monitor did not run on its schedule

Date: 28 November 2026. Times are Eastern. This one is not closed.

## What happened

The outside monitor is a GitHub Actions workflow that should run the smoke test against the live address every 15 minutes. Its schedule did not start a single run. The two runs that exist were started by hand. Forty five minutes after the first of them, the console opened its own alert: the outside monitor has stopped reporting. That alert was right.

## Timeline

| Time | Event |
| --- | --- |
| 15:19 | The workflow is merged with its schedule. The live address in it is still empty, so a run would end at once without checking anything. |
| 18:40 | The live address is merged into the workflow. From now on a scheduled run would check the live site. |
| 19:01 | No run of the workflow exists. It is started by hand. All seven checks pass and the report reaches the console. |
| 19:47 | The console opens the alert `monitor_failed`: the outside monitor has stopped reporting. Its last report is 45 minutes old. |
| 19:48 | The workflow is started by hand a second time. |

## Confirmed facts

- GitHub lists two runs of the workflow `monitor`, both with the event `workflow_dispatch`. At 20:02 it lists no run with the event `schedule` for any workflow of the repository. With a schedule of every 15 minutes since 15:19, about nineteen were due.
- GitHub shows both workflows as active.
- A run that is started by hand works from end to end: the checks pass, the report is stored, and `/status` shows the uptime it measured.
- The alert rule for a silent monitor works. It opened by itself, with an owner, a backup and a runbook, 45 minutes after the last report, which is its limit.

## Unknowns

- Why the schedule does not fire. The cause has not been found. The workflow file is valid: GitHub lists the workflow as active and runs it when asked.
- Whether it starts by itself after some time. The nightly workflow is due at 07:17 UTC and will show that.

## Effect

Between the runs that someone starts by hand, nothing outside the system checks it. The uptime figure on the Systems page rests on those few checks and says how many they are. While no report arrives the alert stays open, which is the true state.

## Fix

None yet. The workflow is started by hand after every deploy.

## Follow ups

- Owner: look at the Actions tab on the morning of 29 November. If the nightly run and the monitor runs are there, write the time of the first one into this note and close it.
- Owner: if they are not, switch the workflow off and on again on its Actions page. Record whether that helped.
- Owner: one thing to try, a guess and not a finding. Every commit so far reached GitHub through the token of a coding tool, not through a person signed in. Change the minute of the cron line of `monitor.yml` in the web editor of GitHub, signed in as the owner, and commit. If scheduled runs start after that, a schedule follows the account that last changed it.
- If the schedule of the code host cannot be relied on, the clock of the monitor has to live somewhere else. That is a decision with a cost, and it is not made here.
