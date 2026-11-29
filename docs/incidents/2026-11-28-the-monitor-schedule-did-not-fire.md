# The outside monitor did not run on its schedule

Date: 28 November 2026. Times are Eastern. This one is not closed.

## What happened

The outside monitor is a GitHub Actions workflow that should run the smoke test against the live address every 15 minutes. For five hours its schedule did not start a single run. The runs that existed had been started by hand. Forty five minutes after one of them, the console opened its own alert: the outside monitor has stopped reporting. That alert was right.

At 20:26 the first scheduled run came, with nothing changed on our side. The two slots after it did not run.

## Timeline

| Time | Event |
| --- | --- |
| 15:19 | The workflow is merged with its schedule. The live address in it is still empty, so a run would end at once without checking anything. |
| 18:40 | The live address is merged into the workflow. From now on a scheduled run would check the live site. |
| 19:01 | No run of the workflow exists. It is started by hand. All seven checks pass and the report reaches the console. |
| 19:47 | The console opens the alert `monitor_failed`: the outside monitor has stopped reporting. Its last report is 45 minutes old. |
| 19:48 | The workflow is started by hand a second time. The alert resolves itself. |
| 20:13 | A pull request is opened to test a guess about the cause: that a schedule follows the account that last changed its cron line, and that every change so far had come through the token of a coding tool. |
| 20:26 | GitHub starts the first scheduled run by itself, for the slot at minute 22, almost five minutes late. It passes and reports. |
| 20:30 | The pull request is closed without merging. The guess was wrong: GitHub lists the owner of the repository as the actor of every run. |
| 20:58 | The slots at minute 37 and minute 52 have not run. One scheduled run exists. |

## Confirmed facts

- At 20:58 GitHub lists one run with the event `schedule` for the whole repository, started at 20:26:44. With a schedule of every 15 minutes since 15:19, more than twenty were due.
- GitHub shows the workflows as active, and lists the owner as the actor of every run, also of the runs that follow a push through the token of a coding tool.
- A run that is started by hand works from end to end: the checks pass, the report is stored, and `/status` shows the uptime it measured.
- The alert rule for a silent monitor works. It opened by itself, with an owner, a backup and a runbook, 45 minutes after the last report, which is its limit. It resolved itself with the next report.
- The documentation of GitHub says that scheduled runs can be delayed when the load is high, that the start of every hour is such a time, and that some can be dropped. A dropped run does not fail. It just does not happen.

## Unknowns

- Why no scheduled run came for five hours, and why the two slots after the first one did not run. The sentence in the documentation would explain late and missing runs. It is not known whether it explains five hours. In a public discussion on the code host, other people report delays of many hours for a new repository. That would fit, and it is a report by users, not a statement of the host.
- Whether the schedule becomes regular. One evening is not enough to tell.

## Effect

Between the runs that someone starts by hand, and the few that the schedule starts, nothing outside the system checks it. The uptime figure on the Systems page rests on those checks, and the page shows their number beside the share. While no report arrives for 45 minutes the alert is open, which is the true state.

The same schedule drives four more workflows. The statement job has an alert for 26 hours of silence. The nightly backup has none: if its schedule is dropped, nothing says so until someone looks at the Drills page or at the Actions tab.

## Fix

None. The workflow is started by hand after every deploy.

## What was tried and thrown away

A change of the cron lines, to be merged by the owner under his own account. It rested on a guess that the facts did not support, and the first scheduled run came before it was merged. It was closed with a comment that says so.

## Follow ups

- Owner: look at the Actions tab on the morning of 29 November. Count the scheduled runs of the monitor through the night, and whether the nightly run at 07:17 UTC and the backup at 08:23 UTC came. Write the counts into this note.
- If the schedule stays this thin, the clock of the monitor has to live somewhere else: a second service that calls the workflow, or one that calls the live address itself. That is a decision with a cost, and it is not made here.
- Until then the alert for a silent monitor is the safety net. Do not raise its limit to make it quiet.
- The backup needs the same net: a report to the console after each run, and an alert when no backup has reported for 26 hours. Not built.
