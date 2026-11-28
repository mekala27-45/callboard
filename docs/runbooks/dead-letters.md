# Dead letters are waiting

## What it means

A delivery or a pulled page was set aside whole because part of it could not be trusted. Nothing from it was written. The two usual causes are a shape we do not know (a vendor renamed a field or changed a type) and a row that breaks a rule (an unknown creator, a refund with a positive amount).

## Check first

1. Systems page, Dead letters: read the reason. It names the field or the rule.
2. Is it one letter or many? Many from one source at the same time means the vendor changed something.

## Fix

- A pulled page: nothing to replay. The next pull fetches the same data again. If the vendor is back to the old shape, the letter resolves by itself on that pull.
- A webhook delivery: its events are still missing. The reconciliation will find them against the statement and ask the vendor to send them again. Once the day verifies, mark the letter handled.
- If the new shape is here to stay, the schema guard needs a change. Write a test with the new payload first.
- Replay runs the stored delivery through processing again. Use it after a code fix.

## Verify

- The affected day verifies on the creator page.
- No new letters arrive from that source.

## Escalate

To the backup owner if letters keep arriving for more than an hour.
