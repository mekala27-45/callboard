# A credential expires within seven days

## What it means

A vendor credential is close to its end date. Nothing is broken yet. If it is left alone, the integration will move to needs reconnect on the day it expires.

## Check first

1. Systems page, the row of the integration: the credential end date.
2. Who owns the vendor account? The owner of this alert is the owner of the integration.

## Fix

1. Issue a new credential on the vendor side.
2. Store it in the host environment. Never paste it into a chat, a ticket or the repository.
3. Press Reconnect on the integration.

## Verify

- The row shows a new end date.
- The next pull for that integration ends with status ok.
- This alert resolves by itself.

## Escalate

To the backup owner three days before the end date if nobody has rotated it.
