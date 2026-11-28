# A schedule has no good run inside its window

## What it means

A scheduled job has not finished well in the time it is given. Either the scheduler is not ticking, the worker is not taking jobs, or every run of this job is failing.

## Check first

1. `/readyz`: how many seconds since the last scheduler tick, and how far behind is the queue?
2. Systems page, Schedules: when was this schedule last enqueued, and what was the status of its last run?
3. Systems page, Runs, filtered to this job type: is it failing, or not running at all?

## Fix

- No scheduler tick: the worker process is down. The host restarts the container when a process stops. If it did not, restart the service by hand.
- Ticking, but the job fails: follow the error. For a pull, look at its integration.
- Ticking and nothing fails, but the queue is long: see the queue lag runbook.
- To catch up at once, press Run now on the schedule.

## Verify

- The schedule shows a last run with status ok.
- This alert resolves by itself.

## Escalate

To the backup owner if the scheduler does not tick after a restart.
