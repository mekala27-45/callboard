# Sourced by backup.sh and restore_check.sh. Not run by itself.
#
# A dump is written and read with the client tools of the server's own major version. A
# newer pg_restore sends settings that an older server does not know, and the manual does
# not promise that the output of a newer pg_dump loads into an older version. Both scripts
# therefore insist on tools of the same major version as the server, and say so in one
# line when those are not there.
#
#   PG_BIN   a folder that holds pg_dump, pg_restore and psql of that version. Without it
#            the scripts look where Debian and Ubuntu keep each version.

server_major() { # $1: the address of a database. Any psql can ask this.
  psql "$1" --no-psqlrc --quiet --tuples-only --no-align \
    -c "SELECT current_setting('server_version_num')::int / 10000"
}

# $1: the major version of the server, $2: the tool this script is about to use.
# Puts the right folder first on the path. Returns 1 and sets TOOLS_PROBLEM when the
# tool on the path is still of another version.
use_tools_of() {
  local dir found
  for dir in "${PG_BIN:-}" "/usr/lib/postgresql/$1/bin"; do
    if [ -n "$dir" ] && [ -x "$dir/$2" ]; then
      PATH="$dir:$PATH"
      break
    fi
  done
  found="$("$2" --version | sed -E 's/[^0-9]*([0-9]+).*/\1/')"
  if [ "$found" != "$1" ]; then
    TOOLS_PROBLEM="$2 is version $found and the server is version $1. Install the Postgres client tools of version $1, or name their folder in PG_BIN."
    return 1
  fi
}
