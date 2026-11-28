# A job failed three times

## What it means

The same job has failed three times, or it has used all five attempts and is now dead. A dead job is not retried again. It stays on the Systems page until a person looks at it.

## Check first

1. Systems page, Runs: find the job by its type and read the error of the last run.
2. Is the error about a vendor (a 5xx, a timeout)? Then look at the row of that integration.
3. Is the error the same on every attempt? A different error each time points at the vendor. The same error points at our code or our data.

## Fix

- Vendor trouble: wait for the vendor, then replay the dead job from the Systems page.
- A bad row or payload: the job should have set it aside as a dead letter. If it did not, that is a defect. Write the failing case down before changing anything.
- A scheduled pull that died: the next scheduled run starts a fresh job, so often nothing needs replaying.

## Verify

- The replayed job ends with status ok in Runs.
- This alert resolves by itself.

## Escalate

To the backup owner if the same job dies again after a replay.
