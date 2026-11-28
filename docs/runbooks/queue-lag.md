# The queue is falling behind

## What it means

The oldest waiting job has been due for more than ten minutes. Work is arriving faster than it is being done, or the worker has stopped.

## Check first

1. `/readyz`: seconds since the scheduler ticked. No recent tick means the worker process is down.
2. Systems page, Queue: how many jobs wait, and of which type?
3. Runs: is one job type taking far longer than usual?

## Fix

- Worker down: the host restarts the container when a process stops. If it did not, restart the service.
- A backlog after an outage or a large backfill: let it drain. Jobs are idempotent, so nothing is lost or doubled.
- One job stuck: its lease expires after two minutes and another worker takes it over. If it keeps failing it ends as a dead job.

## Verify

- The oldest due job is younger than a minute.
- This alert resolves by itself.

## Escalate

To the backup owner if the queue does not shrink within thirty minutes.
