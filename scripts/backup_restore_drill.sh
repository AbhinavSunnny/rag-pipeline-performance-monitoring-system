#!/usr/bin/env bash
# Backup/restore drill for a disposable PostgreSQL database.
# Required env: PGHOST, PGPORT, PGUSER, PGPASSWORD, PGDATABASE.
# The script dumps PGDATABASE, restores into a fresh drill database, checks table count,
# then drops the drill database. Never run against production without approval.
set -euo pipefail
for name in PGHOST PGPORT PGUSER PGPASSWORD PGDATABASE; do
  if [ -z "${!name:-}" ]; then
    echo "missing required env: ${name}" >&2
    exit 2
  fi
done
if [ "${ALLOW_RESTORE_DRILL:-no}" != "yes" ]; then
  echo "refusing to run without ALLOW_RESTORE_DRILL=yes (mandatory operator approval)" >&2
  exit 3
fi
export PGPASSWORD
WORKDIR=$(mktemp -d)
DRILL_DB="restore_drill_$$"
cleanup() {
  dropdb --if-exists -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" "$DRILL_DB" >/dev/null 2>&1 || true
  rm -rf "$WORKDIR"
}
trap cleanup EXIT
DUMP="$WORKDIR/source.dump"
pg_dump -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -Fc -f "$DUMP" "$PGDATABASE"
createdb -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" "$DRILL_DB"
pg_restore -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$DRILL_DB" --no-owner --exit-on-error "$DUMP"
SOURCE_TABLE_LIST=$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Atc "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY table_name")
RESTORED_TABLE_LIST=$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$DRILL_DB" -Atc "SELECT table_name FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE' ORDER BY table_name")
if [ "$SOURCE_TABLE_LIST" != "$RESTORED_TABLE_LIST" ]; then
  echo "restore drill failed: public table list differs after restore" >&2
  exit 1
fi
TABLE_COUNT=$(printf '%s\n' "$SOURCE_TABLE_LIST" | sed '/^$/d' | wc -l | tr -d ' ')
TOTAL_ROWS=0
while IFS= read -r table; do
  if [ -z "$table" ]; then
    continue
  fi
  SOURCE_ROWS=$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$PGDATABASE" -Atc "SELECT count(*) FROM public.\"$table\"")
  RESTORED_ROWS=$(psql -h "$PGHOST" -p "$PGPORT" -U "$PGUSER" -d "$DRILL_DB" -Atc "SELECT count(*) FROM public.\"$table\"")
  if [ "$SOURCE_ROWS" != "$RESTORED_ROWS" ]; then
    echo "restore drill failed: row count mismatch table=$table source=$SOURCE_ROWS restored=$RESTORED_ROWS" >&2
    exit 1
  fi
  TOTAL_ROWS=$((TOTAL_ROWS + SOURCE_ROWS))
done <<< "$SOURCE_TABLE_LIST"
echo "restore drill passed: tables=$TABLE_COUNT rows=$TOTAL_ROWS"
