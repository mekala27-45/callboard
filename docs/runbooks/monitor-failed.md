# The outside monitor failed

## What it means

A check that runs outside the system, every fifteen minutes from GitHub Actions, either failed or stopped reporting. It runs `scripts/smoke.py` against the live address: it asks for health, the release and readiness, signs in, reads the portfolio roll up, checks that no integration is stale without the console saying so, and signs out again. A failure means a person would see the same thing.

## Check first

1. The repository issue labeled incident. The monitor opens one on a failure and lists every check with the one that failed.
2. Run the same check yourself. It needs nothing but Python:

   ```
   python scripts/smoke.py --base-url https://the-live-address
   ```

3. Read the failing line:
   - `health`: the web process does not answer. Look at the host.
   - `release`: another commit is live than the one expected. A deploy is still running or it failed.
   - `ready`: the answer says which part is behind, the scheduler or the queue.
   - `sign in`: the session route or the database write path is broken.
   - `roll up`: a figure came back without part of its contract. Treat this as a defect, not an outage.
   - `freshness`: an integration has not succeeded for 45 minutes and the console does not flag it.
   - `sign out`: a session survived its own removal.

## Fix

- The host is down: see the host status page, then restart the service.
- A bad deploy: revert the last merge on main. The host deploys the revert once CI passes. Time it.
- The database is unreachable: check the database host status and the connection string in the host settings.
- The monitor stopped reporting but the site answers: look at the monitor workflow run. GitHub delays scheduled workflows under load, and it stops them in a repository with no activity for sixty days.

## Verify

- The next monitor run passes. It comments on the incident issue and closes it.
- Systems page, Uptime: the last check is green.

## Escalate

To the backup owner if the site is down for more than fifteen minutes.
