#!/usr/bin/env bash
set -Eeuo pipefail

# V14.6b.2: restore verification of a dump that KEEPS owners and privileges
# (pg_dump --format=custom without --no-owner/--no-acl), as made by install_v14_6b2.sh.
#
#   scripts/v14_6b2_restore_verify.sh /path/to/aegis_nexus_<stamp>_owner_acl.dump [expected_prep_jobs]
#
# Proves that a restore brings back the hardening of 0013/0014 without re-running any
# migration: functions owned by aegis_function_owner, the EXECUTE matrix, the column
# grants of aegis_function_owner and every grant of aegis_app and aegis_worker.
#
#  1. the dump lists ACL entries and the owner aegis_function_owner (else it is a
#     --no-owner/--no-acl dump and cannot prove anything);
#  2. cluster roles first: scripts/v14_6b2_cluster_roles.sql (check only — pg_dump never
#     creates roles; on a new cluster run it once with -v create_function_owner=1);
#  3. createdb <temporary>; pg_restore --exit-on-error keeping owners and ACLs;
#  4. database-level privileges are not part of a pg_dump: the 0013 step
#     REVOKE TEMPORARY ON DATABASE <temporary> FROM PUBLIC, aegis_app, aegis_worker is
#     applied to the copy (exactly what an operator does after a real restore);
#  5. owner/ACL fingerprint of the copy == fingerprint of the live database;
#  6. scripts/v14_6b2_security_checks.sql and v14_6b1_security_checks.sql pass on the copy;
#  7. the temporary database is dropped (also on failure).
#
# Runs every PostgreSQL command inside the aegis-postgres container (as aegis_restore_verify.sh).
# AEGIS_PG_LOCAL=1 runs them directly instead (CI: inside a postgres:17 container with
# PGHOST/POSTGRES_USER/POSTGRES_DB set). Prints counts and PASS lines only, no data.

DUMP_FILE="${1:-}"
EXPECT_PREP_JOBS="${2:-0}"
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
VERIFY_DB="aegis_restore_verify_acl_$(date +%Y%m%d_%H%M%S)"
CREATED=0

fail() {
    echo "ERROR: $*" >&2
    exit 1
}

# pg <shell command> — POSTGRES_USER / POSTGRES_DB are expanded where the command runs.
pg() {
    if [[ "${AEGIS_PG_LOCAL:-0}" == "1" ]]; then
        sh -c "$1"
    else
        docker exec -i aegis-postgres sh -c "$1"
    fi
}

cleanup() {
    local exit_code="${1:-$?}"
    trap - EXIT INT TERM
    if [[ "$CREATED" == "1" ]]; then
        pg "dropdb --if-exists --force --username=\"\$POSTGRES_USER\" '$VERIFY_DB'" </dev/null >/dev/null 2>&1 || true
    fi
    exit "$exit_code"
}
trap 'cleanup $?' EXIT
trap 'exit 130' INT TERM

[[ "$(id -u)" == "0" ]] || fail "run as root"
[[ -n "$DUMP_FILE" && -f "$DUMP_FILE" ]] || fail "usage: $0 /path/to/owner_acl.dump [expected_prep_jobs]"
[[ "$EXPECT_PREP_JOBS" =~ ^-?[0-9]+$ ]] || fail "expected_prep_jobs must be an integer (-1 = do not check)"
if [[ "${AEGIS_PG_LOCAL:-0}" != "1" ]]; then
    docker inspect aegis-postgres --format '{{.State.Health.Status}}' | grep -qx healthy \
        || fail "PostgreSQL is not healthy"
fi

# 1. The dump must carry owners and privileges.
LISTING="$(pg "pg_restore --list" < "$DUMP_FILE")" || fail "pg_restore cannot read the dump"
ACL_ENTRIES="$(grep -cE '^[0-9]+; [0-9]+ [0-9]+ ACL ' <<<"$LISTING" || true)"
OWNED="$(grep -cE '^[0-9]+; [0-9]+ [0-9]+ FUNCTION public ml_(prep_job|train_job|feature_mapping_revoke)[a-z_]*\(.*\) aegis_function_owner$' <<<"$LISTING" || true)"
# issue #93: migration 0017 adds seven ml_train_job_* functions owned by aegis_function_owner
EXPECTED_OWNED=10
if grep -qE '^[0-9]+; [0-9]+ [0-9]+ FUNCTION public ml_train_job_claim\(' <<<"$LISTING"; then EXPECTED_OWNED=17; fi
(( ACL_ENTRIES > 0 )) || fail "the dump has no ACL entries (made with --no-acl?)"
[[ "$OWNED" == "$EXPECTED_OWNED" ]] || fail "the dump lists $OWNED of $EXPECTED_OWNED SECURITY DEFINER functions owned by aegis_function_owner (made with --no-owner, or before 0014?)"
echo "PASS: dump carries owners and privileges ($ACL_ENTRIES ACL entries, $EXPECTED_OWNED functions owned by aegis_function_owner)"

# 2. Roles before objects.
pg "psql -X -q -v ON_ERROR_STOP=1 --username=\"\$POSTGRES_USER\" --dbname=\"\$POSTGRES_DB\"" \
    < "$SCRIPT_DIR/v14_6b2_cluster_roles.sql"

# 3. Restore into a temporary database, keeping owners and ACLs.
pg "createdb --username=\"\$POSTGRES_USER\" '$VERIFY_DB'" </dev/null
CREATED=1
pg "pg_restore --exit-on-error --no-tablespaces --username=\"\$POSTGRES_USER\" --dbname='$VERIFY_DB'" \
    < "$DUMP_FILE" >/dev/null

# 4. Database-level hardening of 0013 (not contained in a pg_dump).
pg "psql -X -q -v ON_ERROR_STOP=1 --username=\"\$POSTGRES_USER\" --dbname='$VERIFY_DB' \
    -c 'REVOKE TEMPORARY ON DATABASE \"$VERIFY_DB\" FROM PUBLIC, aegis_app, aegis_worker'" </dev/null

# 5. Owners and privileges of the copy are those of the live database (a NULL ACL is
#    compared as its explicit default: pg_dump omits an ACL equal to the default).
FINGERPRINT_SQL="SELECT md5(string_agg(x, E'\n' ORDER BY x COLLATE \"C\")) || '|' || count(*) FROM (
  SELECT 'F|' || p.oid::regprocedure::text || '|' || pg_get_userbyid(p.proowner) || '|' || p.prosecdef
         || '|' || coalesce(array_to_string(p.proconfig, ';'), '-') || '|' || coalesce(p.proacl, acldefault('f', p.proowner))::text AS x
    FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public'
  UNION ALL
  SELECT 'T|' || c.relname || '|' || pg_get_userbyid(c.relowner) || '|' || coalesce(c.relacl, CASE c.relkind WHEN 'S' THEN acldefault('s', c.relowner) ELSE acldefault('r', c.relowner) END)::text
    FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind IN ('r','p','v','m','S')
  UNION ALL
  SELECT 'C|' || c.relname || '.' || a.attname || '|' || a.attacl::text
    FROM pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace
   WHERE n.nspname = 'public' AND a.attacl IS NOT NULL) s"
fingerprint() {
    pg "psql -X -q -tA -v ON_ERROR_STOP=1 --username=\"\$POSTGRES_USER\" --dbname=\"$1\"" <<<"$FINGERPRINT_SQL"
}
LIVE="$(fingerprint "\$POSTGRES_DB")"
COPY="$(fingerprint "$VERIFY_DB")"
[[ -n "$LIVE" && "$LIVE" == "$COPY" ]] \
    || fail "owners/privileges of the restored copy differ from the live database ($LIVE vs $COPY)"
echo "PASS: owners and privileges of functions, tables and columns identical to the live database (${COPY#*|} entries)"

# 6. Security checks on the copy (no migration re-run).
pg "psql -X -q -v ON_ERROR_STOP=1 -v worker_login=0 -v expect_prep_jobs=$EXPECT_PREP_JOBS \
    --username=\"\$POSTGRES_USER\" --dbname='$VERIFY_DB'" < "$SCRIPT_DIR/v14_6b2_security_checks.sql" \
    | grep -E '^V14\.6b\.2 security checks: PASS$' || fail "v14_6b2 security checks failed on the restored copy"
pg "psql -X -q -v ON_ERROR_STOP=1 -v worker_login=0 \
    --username=\"\$POSTGRES_USER\" --dbname='$VERIFY_DB'" < "$SCRIPT_DIR/v14_6b1_security_checks.sql" \
    | grep -E '^V14\.6b\.1 security checks: PASS$' || fail "v14_6b1 security checks failed on the restored copy"

RESULT="$(pg "psql -X -q -tA --username=\"\$POSTGRES_USER\" --dbname='$VERIFY_DB' -c \
  \"SELECT (SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public') || '|' || \
           (SELECT count(*) FROM schema_migrations) || '|' || \
           (SELECT count(*) FROM schema_migrations WHERE version = '0014')\"" </dev/null)"
IFS='|' read -r TABLES MIGRATIONS HAS_0014 <<<"$RESULT"
[[ "$TABLES" =~ ^[0-9]+$ && "$TABLES" -ge 19 ]] || fail "restored table count is invalid: $TABLES"
[[ "$HAS_0014" == "1" ]] || fail "migration 0014 is not registered in the restored copy"

echo "RESTORE VERIFY (owners and privileges): PASS"
echo "Temporary database: $VERIFY_DB (dropped)"
echo "Public tables: $TABLES"
echo "Schema migrations: $MIGRATIONS"
