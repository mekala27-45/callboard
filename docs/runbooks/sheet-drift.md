# The agency sheet differs from what was written

## What it means

The sync writes the roll up into the agency sheet every hour. Half an hour later a second job reads the sheet back and compares every cell with what was written. This alert means some cells no longer hold what the sync wrote. The two usual causes are a person who edited the sheet by hand and a write that stopped halfway.

The numbers in the console are not affected. The sheet is a copy.

## Check first

1. Reports page, The agency sheet: read which tab and which cells differ, and what was written and what was found.
2. One or two cells with a changed value: a hand edit. Ask in the team who changed the sheet and why. A number that someone thinks is wrong belongs in the console as a reconciliation break, not in the sheet.
3. A missing tab, or a tab with fewer rows than were written: a write that stopped halfway. Look at the last run of `sheet.sync` on the Systems page.

## Fix

1. On the Systems page, press Run now on `sheet.sync`. The sync writes the whole sheet again, so the hand edit is gone and a half written tab is complete.
2. Then press Run now on `sheet.check`.

## Verify

- Reports page: the sheet says that the read back found no difference.
- This alert resolves by itself within a minute of that check.

## Escalate

To the backup owner if the difference comes back after two syncs with nobody editing the sheet. Then the write itself is going wrong.
