# A reconciliation break is open past its grace period

## What it means

For one creator, day and revenue type (or one link and day), what we hold and what the controlling source says still differ after the repair was tried. The cell says mismatch and is left out of every total. The number is not hidden. It is shown with both sides.

## Check first

1. The page of the creator, the table of days. The day in question has a row under it that begins with Break.
2. Read what differs: ids the statement has and we lack, ids we hold and the statement lacks, or the same id with another amount.
3. Look at the break state. Repair requested means we asked the vendor to send again. Failed means three repairs did not close it, or the vendor said it cannot resend those events.

## Fix

- Missing ids, state failed: press Ask the platform again on that row. If the vendor answers that it cannot resend them, raise it with the vendor. Do not adjust the number by hand to make it match.
- Extra ids: we hold an event the statement does not list. Ask the vendor whether it was voided. Leave the break open until there is an answer.
- Another amount: keep both amounts on the break and ask the vendor which is right.

## Verify

- The cell turns verified and the break closes on the next recheck.
- If the day changed after its grace period, it carries a restated mark. That is expected.

## Escalate

To the backup owner if the vendor cannot explain the difference within one business day.
