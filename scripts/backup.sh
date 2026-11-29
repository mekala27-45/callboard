#!/usr/bin/env bash
# Dump the app schema with a list of its tables, their row counts and their checksums, and
# encrypt both into one file.
#
# The list and the dump are taken from the same snapshot of the database: the list is made
# inside a transaction that exports its snapshot, and pg_dump reads from that snapshot. So
# a restore can be checked row for row against the list, although the live database kept
# changing while the dump ran.
#
#   BACKUP_DATABASE_URL   the database to dump. Never printed.
#   BACKUP_PASSPHRASE     encrypts the file. Never printed.
#   usage: scripts/backup.sh <output folder>
#
# Needs pg_dump of the same major version as the server. scripts/pg_tools.sh says why and
# where it looks. Ends with 2 and one line when it is not there.
set -euo pipefail
. "$(dirname "$0")/pg_tools.sh"

out="${1:?give an output folder}"
: "${BACKUP_DATABASE_URL:?set BACKUP_DATABASE_URL}"
: "${BACKUP_PASSPHRASE:?set BACKUP_PASSPHRASE}"

major="$(server_major "$BACKUP_DATABASE_URL")"
use_tools_of "$major" pg_dump || { echo "No backup was made: $TOOLS_PROBLEM" >&2; exit 2; }

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
mkdir -p "$out"
export PGDATABASE_URL_FOR_DUMP="$BACKUP_DATABASE_URL"
export DUMP_FILE="$work/app.dump"

psql "$BACKUP_DATABASE_URL" --no-psqlrc --quiet --tuples-only --no-align \
  --set ON_ERROR_STOP=1 --set manifest="$work/manifest.txt" <<'SQL'
SET TIME ZONE 'UTC';
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT pg_export_snapshot() AS snapshot \gset
\setenv DUMP_SNAPSHOT :snapshot
\o :manifest
SELECT format(
  'SELECT %L, count(*), md5(coalesce(string_agg(md5(t::text), '''' ORDER BY md5(t::text)), '''')) FROM app.%I t',
  tablename, tablename)
FROM pg_tables WHERE schemaname = 'app' ORDER BY tablename \gexec
\o
\! pg_dump "$PGDATABASE_URL_FOR_DUMP" --schema=app --format=custom --no-owner --no-privileges --snapshot="$DUMP_SNAPSHOT" --file="$DUMP_FILE"
COMMIT;
SQL

# The restore needs a server at least this new. The number is no secret. It goes into the
# file for the restore check, and beside it for whoever has to prepare that server.
echo "$major" > "$work/server-major.txt"
echo "$major" > "$out/server-major.txt"

tables="$(wc -l < "$work/manifest.txt" | tr -d ' ')"
rows="$(awk -F'|' '{ sum += $2 } END { print sum + 0 }' "$work/manifest.txt")"
stamp="$(date -u +%Y-%m-%dT%H%MZ)"
tar -C "$work" -cf "$work/backup.tar" app.dump manifest.txt server-major.txt
openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt -pass env:BACKUP_PASSPHRASE \
  -in "$work/backup.tar" -out "$out/callboard-backup-$stamp.tar.enc"
echo "backup: $tables tables, $rows rows, $(du -k "$out/callboard-backup-$stamp.tar.enc" | cut -f1) kB encrypted, callboard-backup-$stamp.tar.enc"
