# An integration needs to be reconnected

## What it means

A vendor refused our credentials, and one refresh of the token did not help. Pulls for that integration have stopped on purpose, so we do not keep knocking. Figures that depend on it stop being refreshed, and Today shows cannot confirm for its accounts.

## Check first

1. Systems page, the row of the integration: read the last error and when the last good pull was.
2. Was a credential rotated or revoked on the vendor side today?
3. Is the vendor having an outage? If yes, wait for it to end before reconnecting.

## Fix

1. On the Systems page, press Reconnect on the integration.
2. If it answers that the vendor still refuses, the stored credential is no longer valid. Issue a new one on the vendor side and store it, then press Reconnect again.

Reconnect also queues the pulls for that integration, so there is nothing else to start.

## Verify

- The row says OK and shows a new last good pull.
- This alert resolves by itself within a minute.
- Today no longer says cannot confirm for those accounts after the next posts pull.

## Escalate

To the backup owner if two reconnects fail and the vendor reports no outage.
