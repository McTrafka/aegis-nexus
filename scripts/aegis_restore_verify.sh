#!/usr/bin/env bash
set -Eeuo pipefail

DUMP_FILE="${1:-}"
VERIFY_DB="aegis_restore_verify_$(date +%Y%m%d_%H%M%S)"
CREATED=0

fail() {
    echo "ERROR: $*" >&2
    exit 1
}

cleanup() {
    local exit_code="${1:-$?}"
    trap - EXIT INT TERM
    if [[ "$CREATED" == "1" ]]; then
        docker exec aegis-postgres sh -c \
          "dropdb --if-exists --force --username=\"\$POSTGRES_USER\" '$VERIFY_DB'" \
          >/dev/null 2>&1 || true
    fi
    exit "$exit_code"
}
trap 'cleanup $?' EXIT
trap 'exit 130' INT TERM

[[ "$(id -u)" == "0" ]] || fail "run as root"
[[ -n "$DUMP_FILE" && -f "$DUMP_FILE" ]] || fail "usage: $0 /path/to/backup.dump"
docker inspect aegis-postgres --format '{{.State.Health.Status}}' | grep -qx healthy \
    || fail "PostgreSQL is not healthy"
docker exec -i aegis-postgres pg_restore --list < "$DUMP_FILE" >/dev/null

docker exec aegis-postgres sh -c \
  "createdb --username=\"\$POSTGRES_USER\" '$VERIFY_DB'"
CREATED=1

docker exec -i aegis-postgres sh -c \
  "pg_restore --exit-on-error --no-owner --no-acl \
    --username=\"\$POSTGRES_USER\" --dbname='$VERIFY_DB'" \
  < "$DUMP_FILE" >/dev/null

RESULT="$(docker exec aegis-postgres sh -c \
  "psql --username=\"\$POSTGRES_USER\" --dbname='$VERIFY_DB' \
    --tuples-only --no-align --command=\"SELECT \
      (SELECT count(*) FROM information_schema.tables WHERE table_schema='public'), \
      (SELECT count(*) FROM schema_migrations);\"")"

TABLES="${RESULT%%|*}"
MIGRATIONS="${RESULT##*|}"
[[ "$TABLES" =~ ^[0-9]+$ && "$TABLES" -ge 19 ]] || fail "restored table count is invalid: $TABLES"
[[ "$MIGRATIONS" =~ ^[0-9]+$ && "$MIGRATIONS" -ge 2 ]] || fail "restored migration count is invalid: $MIGRATIONS"

echo "RESTORE VERIFY: PASS"
echo "Temporary database: $VERIFY_DB"
echo "Public tables: $TABLES"
echo "Schema migrations: $MIGRATIONS"
