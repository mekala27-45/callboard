# Data is stale

## What it means

For one platform, either the posting data is older than thirty minutes, or social figures have not been refreshed for more than 26 hours while the platform may still adjust them.

The board already protects people from this. Today shows cannot confirm, not missed, for the affected accounts. Stale social figures keep their value and carry a stale lamp, and totals leave them out.

## Check first

1. Systems page, the row of the integration for that platform. A state other than OK explains it.
2. Schedules: did the posts pull or the metrics pull for that platform run, and how did it end?
3. Is the vendor rate limiting us? The row shows until when we were asked to wait.

## Fix

- Needs reconnect: follow that runbook.
- Rate limited: nothing. The jobs wait as long as the vendor asked and then go on.
- The pull is failing: read the run error and fix that.
- Then press Run now on the posts or metrics schedule for the platform.

## Verify

- The alert resolves by itself after the next good pull.
- Today no longer shows cannot confirm for that platform.

## Escalate

To the backup owner when the data is still stale after one hour and no cause is found.
