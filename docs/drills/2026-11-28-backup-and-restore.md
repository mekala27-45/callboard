# Backup and restore, first run

Date: 28 November 2026, 19:36 Eastern.

## Where it was run

On the build workspace, against the local database with ninety days of history loaded, while the service was running and writing. Not against the live database. That needs two repository secrets, `BACKUP_DATABASE_URL` and `BACKUP_PASSPHRASE`, which only the owner can add. The workflows `backup` and `restore` run the same two scripts against the live database once the secrets exist, and the weekly result appears on the Drills page.

## What was done

1. `scripts/backup.sh` dumped the app schema, wrote the list of its tables with a row count and a checksum each, and encrypted both into one file.
2. `scripts/restore_check.sh` decrypted the file, restored it into an empty database, computed the same list there and compared the two.

## Result

| | |
| --- | --- |
| Tables | 37 |
| Rows | 354,520 |
| Size of the encrypted file | 6,052 kB |
| Time to decrypt, restore and compare | 4 seconds |
| Tables whose count or checksum differs | 0 |

## What was learned

- The list and the dump have to come from the same snapshot. The service was writing during the dump. The list is made inside a transaction that exports its snapshot, and `pg_dump` reads from that snapshot. Without that, a busy table would differ every time and the check would be worthless.
- The dump holds the app schema only, so the restore has to create the text search extension first. The script does.
- `pg_dump` refuses a server newer than itself. The workflow asks the server for its version and installs that client.
- Four seconds is the restore of the data. Getting a service running on it again also needs a new database on the host, the address in the host settings and a deploy. That whole path has not been timed.

## Tested since

`tests/integration/test_backup_restore.py` runs both scripts on every build: a good round trip, a wrong passphrase, and a restore that differs from its list by one row.

## What the first build found, 19:46 Eastern

The round trip passed on the workspace and failed on the first build in CI. The CI runner carries client tools newer than its Postgres 16 server. The newer `pg_dump` wrote the file without complaint. The newer `pg_restore` then sent a setting, `transaction_timeout`, that a server of version 16 does not know, and the restore stopped.

So a backup made with newer tools could not have been read back into the version it came from. The reverse is not promised either: the Postgres manual does not guarantee that the output of a newer `pg_dump` loads into an older version.

Both scripts now ask the server for its major version and insist on client tools of that version. When those are not there, the backup is not made and the restore is not tried, and one line says which version is missing. The major version of the server is written into the backup, and a restore into an older server is refused. Three more tests cover the refusals. CI installs the client tools of its server version, the same way the two workflows do.

## Against the live database, 20:16 and 20:23 Eastern

By 20:16 the owner had added the two repository secrets. Both workflows were then started by hand, because their schedules had not come round yet.

| | Backup | Restore |
| --- | --- | --- |
| Started | 20:16:52 | 20:23:46 |
| Whole run | 29 seconds | 26 seconds |
| Server | Postgres 17, the live database | Postgres 17, a container on the runner |
| Client tools | 17.12, installed by the workflow | 17.12, installed by the workflow |
| Tables | 37 | 37 |
| Rows | 320,522 | 320,522 |
| Result | 5,684 kB encrypted, kept as an artifact until 13 December | Restored and compared in 2 seconds. Every row count and every checksum matches |

The restore posted its result to the console, and the Drills page shows it under Restore the database from a backup: done by a workflow, 1 minute, passed. The page counts in whole minutes and rounds up.

What this run adds to the first one:

- The live database is Postgres 17. CI and the workspace run 16. The workflow asks the server for its version and installs the client tools of that version, and here that mattered for the first time. Since the red build the two scripts check the same thing themselves, so a run by hand on another machine cannot get it wrong.
- The snapshot works through the session pooler of the database host. That was not known before the run.
- The restore went into a server on the runner, never near the live database. The path from a restored database to a running service has still not been walked. `docs/runbooks/database-lost.md` says so under Not tested.
