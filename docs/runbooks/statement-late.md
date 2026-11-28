# The daily statement is late

## What it means

The statement for a closed day was due by 4 AM the next morning and is not in. Revenue for that day stays unverified and says so. Totals leave the day out and show how many cells they left out.

## Check first

1. Systems page, the subscriptions tile: is the integration ok?
2. Schedules, the statement schedule: is the pull running every half hour, and what does it answer?
3. Does the vendor report a delay?

## Fix

- The pull runs and the vendor says not published: nothing to do but wait. The pull keeps asking.
- The pull fails: follow the error on the run.
- The file arrives but is refused as corrupt: the download was cut off. The next pull fetches it again. If it is refused twice, tell the vendor.

## Verify

- The statement shows as received on the creator reconciliation table.
- Revenue cells for that day turn verified, or mismatch with a break that says why.
- This alert resolves by itself.

## Escalate

To the backup owner when a statement is more than six hours late.
