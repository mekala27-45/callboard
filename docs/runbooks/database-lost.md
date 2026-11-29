# The database is lost

This page is not tied to an alert rule. When the database is gone, the service that would raise the alert is down with it. The outside monitor is what notices: it opens an issue labeled incident on GitHub.

## What it means

The service cannot reach its database, or the database answers and the data is gone or damaged. The console answers 503 on every page or does not start. Nothing is shown as fact from a database that cannot be read.

## Check first

1. The host log of the service. Boot says in one line why it cannot connect: the host name does not resolve, the user or the password was refused, nothing listens there, no free connection, no answer in time.
2. The status page of the database host. An outage there ends by itself.
3. The database project itself: is it paused, deleted, or out of its plan?
4. If it connects and the data is wrong: stop. Do not let the service run on it. Switch the service off on the host first.

## Fix

### The database is there and unreachable

Fix what the boot line names: the address in the host settings, the password, or wait for the outage. Then deploy. Nothing was lost.

### The database is gone or damaged

Restore the newest backup into a new database.

1. Create a new, empty database at the database host. Give it a password of letters and digits.
2. On GitHub, open the newest good run of the workflow `backup` and download the artifact `callboard-backup`. It holds one encrypted file and the version of the server it came from.
3. On a machine with the Postgres client tools of that version, set `BACKUP_PASSPHRASE` from the password manager and `RESTORE_DATABASE_URL` to the new, empty database. Then:

   ```
   scripts/restore_check.sh callboard-backup-<stamp>.tar.enc
   ```

   The script refuses in one line when the client tools are of another version than the server. `PG_BIN` names the folder of the right ones.

4. The script ends with one line. Go on only if it says that every row count and every checksum matches.
5. Put the address of the new database into `DATABASE_URL` in the host settings and into the repository secret `BACKUP_DATABASE_URL`. Deploy.

What is lost is everything after the last nightly backup, at most one day. The connectors pull posts, metrics and statements again for the last days by themselves. Webhook deliveries of the lost hours are asked for again by the reconciliation, day by day, when its statement arrives.

## Verify

- `/status` answers with the commit that is on main.
- The smoke test passes: `python3 scripts/smoke.py --base-url <live address>`.
- Portfolio for yesterday: figures are verified, or say why they are not.
- The monitor issue closes itself on its next pass.

## Not tested

The backup holds the schema of the console. The simulated vendors keep their own schema, which is not in the backup, and build their world again from their seed when the service starts on a new database. Whether the restored console data then agrees with the rebuilt vendor data has not been tried. If figures show a mismatch after a restore, that is the likely reason. They are then shown as mismatch, not as fact, which is the rule working.

The whole path, from a new database to a green smoke test, has not been timed. The restore of the data alone took four seconds for 354,520 rows.

## Escalate

To the backup owner at once when data is gone. A restore is not a job to do alone and quietly.
