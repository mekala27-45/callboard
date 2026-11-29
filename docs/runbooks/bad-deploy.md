# A deploy went wrong

This page is not tied to an alert rule. The signs are a failed deploy on the host, a red smoke test in the monitor, or a page that broke right after a merge.

## What it means

The newest release does not start, or starts and does something wrong. The host deploys a commit only after every check on it passed, and the checks build the same image, start it on an empty database and drive it through a browser. So most bad releases never get here. One that does is wrong in a way the checks did not look at: a setting that exists only on the host, data that only the live database holds, or load.

## Check first

1. `/status` on the live address: which commit is live?
2. The host dashboard: did the last deploy fail, or is it live?
3. The host log of the first minute after the deploy. Boot refuses a wrong setting in one line.
4. What changed in that release? Read its pull request. Its last section is the rollback.

## Fix

### The release does not start

The host goes on serving the one before it. There is time. Fix forward through a pull request, or roll back.

### The release runs and is wrong

Roll back first, understand afterwards. The revert below took 17 minutes 40 seconds in the drill, almost all of it the checks on main. If the release is doing harm and that is too long, put the build before it back from the dashboard of the host, which skips the checks, and then do the revert so that main says what is live. That faster path has not been walked in a drill.

1. Open a pull request that reverts the merge: `git revert -m 1 <merge commit>`.
2. Merge it. It restores code that already passed every check, so it does not have to wait for its own checks. The host still waits for the checks on main before it deploys.
3. Watch `/status` until it reports the commit of the revert, then run the smoke test.

A migration only ever adds. Version N runs on the schema of N plus 1, so a revert of the code does not need the schema to go back. Leave the new tables and columns where they are.

`docs/drills/` has the record of a rollback done this way, with its minutes.

## Verify

- `/status` reports the commit of the revert.
- The smoke test passes.
- Systems page: no schedule shows a missed run for the time of the deploy.

## Escalate

To the backup owner when a rollback did not bring the service back, or when data was written wrongly while the bad release ran. Wrong data needs a decision, not only a revert.
