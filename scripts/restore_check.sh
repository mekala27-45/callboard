#!/usr/bin/env bash
# Restore a backup into an empty database and compare it, table by table, with the list
# that was written beside the dump: the row count and the checksum of every table.
#
# This never touches the database the backup came from. It needs a database of its own.
#
#   BACKUP_PASSPHRASE      decrypts the file. Never printed.
#   RESTORE_DATABASE_URL   an empty database to restore into
#   usage: scripts/restore_check.sh <backup file> [result file]
#
# Ends with 0 when every table matches, with 1 when a table differs, and with 2 when the
# restore could not be tried. Writes one line a person can read to the result file.
#
# Needs pg_restore of the same major version as the server it restores into, and a server
# at least as new as the one the backup came from. scripts/pg_tools.sh says why.
set -euo pipefail
. "$(dirname "$0")/pg_tools.sh"

file="${1:?give the backup file}"
result="${2:-/dev/null}"
: "${BACKUP_PASSPHRASE:?set BACKUP_PASSPHRASE}"
: "${RESTORE_DATABASE_URL:?set RESTORE_DATABASE_URL}"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
started="$(date +%s)"

openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 -pass env:BACKUP_PASSPHRASE \
  -in "$file" -out "$work/backup.tar"
tar -C "$work" -xf "$work/backup.tar"

cannot() { # one line to the result file and to the reader, and out
  echo "The restore was not tried: $1" | tee "$result"
  exit 2
}
major="$(server_major "$RESTORE_DATABASE_URL")"
use_tools_of "$major" pg_restore || cannot "$TOOLS_PROBLEM"
made_on="$(cat "$work/server-major.txt" 2>/dev/null || echo "$major")"
if [ "$made_on" -gt "$major" ]; then
  cannot "the backup was made on Postgres $made_on and this server is Postgres $major. Restore into a server of version $made_on or newer."
fi

# The dump holds the app schema only. Its text search indexes need this extension.
psql "$RESTORE_DATABASE_URL" --no-psqlrc --quiet --set ON_ERROR_STOP=1 \
  -c "CREATE EXTENSION IF NOT EXISTS pg_trgm"
pg_restore --no-owner --no-privileges --exit-on-error --dbname="$RESTORE_DATABASE_URL" "$work/app.dump"

psql "$RESTORE_DATABASE_URL" --no-psqlrc --quiet --tuples-only --no-align \
  --set ON_ERROR_STOP=1 --set found="$work/found.txt" <<'SQL'
SET TIME ZONE 'UTC';
\o :found
SELECT format(
  'SELECT %L, count(*), md5(coalesce(string_agg(md5(t::text), '''' ORDER BY md5(t::text)), '''')) FROM app.%I t',
  tablename, tablename)
FROM pg_tables WHERE schemaname = 'app' ORDER BY tablename \gexec
\o
SQL

seconds="$(( $(date +%s) - started ))"
tables="$(wc -l < "$work/manifest.txt" | tr -d ' ')"
rows="$(awk -F'|' '{ sum += $2 } END { print sum + 0 }' "$work/manifest.txt")"
if diff "$work/manifest.txt" "$work/found.txt" > "$work/differences.txt"; then
  line="$tables tables and $rows rows restored in $seconds seconds. Every row count and every checksum matches."
  echo "$line" | tee "$result"
  exit 0
fi
differing="$(grep -c '^<' "$work/differences.txt" || true)"
line="$differing of $tables tables differ after the restore, which took $seconds seconds."
echo "$line" | tee "$result"
grep '^[<>]' "$work/differences.txt" | cut -d'|' -f1,2 | head -n 20
exit 1
