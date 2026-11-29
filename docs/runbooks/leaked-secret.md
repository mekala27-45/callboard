# A secret has leaked

This page is not tied to an alert rule. The signs are a finding of the secret scan in CI, a secret seen in a log, a screenshot, a message or a commit, or a notice from a vendor.

## What it means

Someone who should not have it may hold a value that opens something: the database, the machine routes, a session, a webhook, the model account. Treat a value as leaked as soon as it was anywhere it should not be. Do not first try to find out whether anyone used it.

This has happened once here. `docs/incidents/` has the note: the tail of the database password reached the host log through a driver message.

## Check first

1. Which secret, and where was it seen? Do not paste it anywhere while finding out.
2. Since when has it been there?
3. What does it open? The table below says.

| Secret | Lives in | Opens |
| --- | --- | --- |
| `DATABASE_URL` | host settings | all data |
| `BACKUP_DATABASE_URL` | repository secrets | all data |
| `SECRET_KEY` | host settings | sessions, and the stored vendor credentials |
| `WEBHOOK_SECRET` | host settings | lets someone send deliveries that look signed |
| `MACHINE_TOKEN` | host settings and repository secrets | the machine routes, and the service login of the portal |
| `ANTHROPIC_API_KEY` | host settings | spending on the model account |
| `BACKUP_PASSPHRASE` | repository secrets | reading a backup file |

## Fix

Replace the value first. Clean up afterwards.

- **Database password.** Reset it at the database host, with letters and digits only. Put the new address into the host settings and into `BACKUP_DATABASE_URL`. Deploy.
- **`MACHINE_TOKEN`.** Make a new random value. Set it in the host settings and in the repository secrets, the same value in both. Deploy. Boot writes the stored credentials again, as for `SECRET_KEY`. The monitor and the statement job use the new one on their next run.
- **`SECRET_KEY`.** Set a new one and deploy. Everyone is signed out. The stored vendor credentials no longer open under the new key, so boot writes them again and logs `credentials_resealed`. An integration that was refused in between says needs reconnect on the Systems page. Reconnect it there. With real vendors a person would type the new credentials instead.
- **`WEBHOOK_SECRET`.** Set a new one and deploy. Deliveries signed with the old one are refused from then on.
- **`ANTHROPIC_API_KEY`.** Delete the key in the console of the model provider and make a new one. Until it is set, notes are written from the rules.
- **`BACKUP_PASSPHRASE`.** Set a new one. Backups made before can only be read with the old one. Keep it until they have expired, 14 days.

Then remove the value from where it was seen, where that is possible. A commit cannot be unpublished. That is why the value is replaced first.

## Verify

- The old value no longer works. Try it once, on purpose.
- The smoke test passes with the new values.
- The secret scan in CI is green.

## Afterwards

Write an incident note: where the value was, since when, what it opened, when it was replaced, and what is not known. Then close the way it got out, with a test where one fits.

## Escalate

To the backup owner at once, before the fix, when the secret opens data.
