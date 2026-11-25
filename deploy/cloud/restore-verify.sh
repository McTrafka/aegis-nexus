#!/usr/bin/env bash
# AEGIS NEXUS cloud demo — restore verification of a backup made by deploy/cloud/backup.sh.
#
#   sudo bash /opt/aegis-nexus/deploy/cloud/restore-verify.sh /var/backups/aegis-nexus/cloud/aegis_cloud_<utc>_<commit12>
#
# Never touches the running stack: the restore goes into a NEW temporary PostgreSQL 17 container
# (same image ID as the backed-up server, no network, no published port, its own throw-away data
# directory), which is removed at the end. Order (README_DEPLOY_CLOUD_DEMO.md §10):
#   1. SHA256SUMS (sha256sum --check --strict), exactly the four files, manifest format and the
#      sha256 of the dump and roles.sql recorded in manifest.json;
#   2. temporary PostgreSQL 17: POSTGRES_USER/POSTGRES_DB as in the manifest;
#   3. pg_restore --list: owners and ACLs present (10 functions owned by aegis_function_owner);
#   4. cluster roles first: roles.sql (without its CREATE ROLE of the bootstrap superuser, which
#      the temporary server already has); role attributes and memberships == manifest;
#   5. pg_restore --exit-on-error, owners and ACLs kept; database-level REVOKE TEMPORARY of 0013;
#   6. owner/ACL fingerprint == manifest (taken from the live database at backup time),
#      schema_migrations == 0001-0014 == manifest, public tables == manifest;
#   7. the existing scripts/v14_6b2_restore_verify.sh, run unchanged against the temporary server
#      (AEGIS_PG_LOCAL=1 with psql/pg_restore/createdb/dropdb shims): second restore into a temporary
#      database, owner/ACL comparison, v14_6b1 and v14_6b2 security checks;
#   8. evidence: $AEGIS_BACKUP_ROOT/evidence/<backup>.restore-verify-<utc>.json (0600), PASS or FAIL,
#      without data, passwords or the dump.
set -Eeuo pipefail
umask 077

SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
REPO_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis-nexus/cloud}"
WORK_ROOT="${AEGIS_RESTORE_WORK_ROOT:-/var/tmp}"
readonly EXPECTED_REGISTRY="0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,0012,0013,0014"
readonly LABEL="aegis.restore-verify"
BACKUP="${1:-}"
STEP="start"
SCRATCH=""
WORK=""
WORK_ID=""
CHECKS=()
V14_LINES=""
EVIDENCE=""

log() { echo "restore-verify: $*"; }
pass() { CHECKS+=("$1"); echo "PASS: $1"; }
fail() { echo "restore-verify: ERROR [$STEP]: $*" >&2; exit 1; }
valid_path() { [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ && "$1" != *..* && "$1" != */ ]]; }

for name in BACKUP_ROOT WORK_ROOT; do valid_path "${!name}" || fail "$name is not a plain absolute path"; done
[[ -n "$BACKUP" ]] || fail "usage: $0 /path/to/aegis_cloud_<utc>_<commit12>"
BACKUP="$(readlink -f "$BACKUP")"
valid_path "$BACKUP" || fail "the backup path is not a plain absolute path"
NAME="$(basename "$BACKUP")"
[[ "$NAME" =~ ^aegis_cloud_[0-9]{8}T[0-9]{6}Z_[0-9a-f]{12}$ ]] || fail "not a backup directory name: $NAME"
EVIDENCE_DIR="$BACKUP_ROOT/evidence"
EVIDENCE="$EVIDENCE_DIR/$NAME.restore-verify-$(date -u +%Y%m%dT%H%M%SZ).json"
RESULT=FAIL

write_evidence() {
    install -d -m 0700 "$EVIDENCE_DIR" || return 1
    local tmp
    tmp="$(mktemp "$EVIDENCE_DIR/.evidence.XXXXXX")" || return 1
    E_RESULT="$RESULT" E_STEP="$STEP" E_CHECKS="$(printf '%s\n' "${CHECKS[@]}")" E_V14="$V14_LINES" \
    E_NAME="$NAME" E_IMAGE="${IMAGE_ID:-}" E_SERVER="${SCRATCH_VERSION:-}" \
    python3 -I - "$BACKUP/manifest.json" "$tmp" <<'PY' || return 1
import json, os, sys
env = os.environ
try:
    manifest = json.load(open(sys.argv[1], encoding="utf-8"))
except Exception:
    manifest = {}
evidence = {
    "format": "aegis-cloud-restore-verify/1",
    "backup": env["E_NAME"],
    "result": env["E_RESULT"],
    "failed_step": None if env["E_RESULT"] == "PASS" else env["E_STEP"],
    "release_commit": manifest.get("release_commit"),
    "versions": manifest.get("versions"),
    "containers_at_backup": manifest.get("containers"),
    "openapi_sha256": manifest.get("openapi_sha256"),
    "migrations": (manifest.get("database") or {}).get("migrations"),
    "owner_acl_fingerprint": (manifest.get("database") or {}).get("owner_acl_fingerprint"),
    "backup_files_sha256": {k: v.get("sha256") for k, v in (manifest.get("files") or {}).items()},
    "restore_server": {"image_id": env["E_IMAGE"] or None, "version": env["E_SERVER"] or None},
    "checks_passed": [c for c in env["E_CHECKS"].splitlines() if c],
    "v14_6b2_restore_verify": [l for l in env["E_V14"].splitlines() if l],
}
with open(sys.argv[2], "w", encoding="utf-8") as handle:
    json.dump(evidence, handle, indent=1, sort_keys=True)
    handle.write("\n")
PY
    chmod 0600 "$tmp" && mv -f "$tmp" "$EVIDENCE"
}

cleanup() {
    local code=$?
    trap - EXIT
    # Only the temporary server this run started: name prefix AND our label.
    if [[ -n "$SCRATCH" && "$SCRATCH" == aegis-restore-verify-* \
          && "$(docker container inspect -f "{{index .Config.Labels \"$LABEL\"}}" "$SCRATCH" 2>/dev/null || true)" == "$SCRATCH" ]]; then
        docker rm -f "$SCRATCH" >/dev/null 2>&1 || echo "restore-verify: WARNING: could not remove $SCRATCH" >&2
    fi
    if [[ -n "$WORK" && "$WORK" == "$WORK_ROOT"/aegis-restore-verify.* && -d "$WORK" && ! -L "$WORK" \
          && "$(stat -c '%d:%i' "$WORK")" == "$WORK_ID" ]]; then
        rm -rf -- "$WORK"
    fi
    if (( code != 0 )); then RESULT=FAIL; fi
    if [[ -z "$EVIDENCE" ]]; then exit "$code"; fi
    if write_evidence; then log "evidence $EVIDENCE ($RESULT)"; else echo "restore-verify: WARNING: evidence not written" >&2; fi
    exit "$code"
}
trap cleanup EXIT

[[ "$(id -u)" == 0 ]] || fail "run as root"

# ------------------------------------------------------------------ 1. integrity before anything runs
STEP="integrity"
[[ -d "$BACKUP" && ! -L "$BACKUP" ]] || fail "$BACKUP is not a directory"
[[ "$(cd "$BACKUP" && find . -mindepth 1 -printf '%P\n' | sort | xargs)" == "SHA256SUMS aegis_nexus.dump manifest.json roles.sql" ]] \
    || fail "$BACKUP must contain exactly aegis_nexus.dump, roles.sql, manifest.json and SHA256SUMS"
[[ "$(awk '{ print $2 }' "$BACKUP/SHA256SUMS" | sort | xargs)" == "aegis_nexus.dump manifest.json roles.sql" ]] \
    || fail "SHA256SUMS must list exactly aegis_nexus.dump, roles.sql and manifest.json"
( cd "$BACKUP" && sha256sum --check --strict --quiet SHA256SUMS ) || fail "sha256 mismatch: the backup is damaged or was changed"
pass "SHA256SUMS: aegis_nexus.dump, roles.sql, manifest.json"
MANIFEST_VALUES="$(python3 -I - "$BACKUP" <<'PY'
import hashlib, json, os, re, sys
backup = sys.argv[1]
m = json.load(open(os.path.join(backup, "manifest.json"), encoding="utf-8"))
assert m["format"] == "aegis-cloud-backup/1", "format"
assert m["name"] == os.path.basename(backup), "name"
for name in ("aegis_nexus.dump", "roles.sql"):
    data = open(os.path.join(backup, name), "rb").read()
    assert hashlib.sha256(data).hexdigest() == m["files"][name]["sha256"], name
db = m["database"]
for key, pattern in (("name", r"[a-z_][a-z0-9_]{0,62}"), ("owner", r"[a-z_][a-z0-9_]{0,62}"),
                     ("owner_acl_fingerprint", r"[0-9a-f]{32}\|[0-9]+")):
    assert re.fullmatch(pattern, db[key]), key
image = m["containers"]["aegis-postgres"]["image_id"]
assert re.fullmatch(r"sha256:[0-9a-f]{64}", image), "image"
print("\x1f".join([db["name"], db["owner"], db["owner_acl_fingerprint"], db["migrations"], str(int(db["public_tables"])),
                 str(int(db["prep_jobs"])), ";".join(m["roles"]), ";".join(m["memberships"]), image]))
PY
)" || fail "manifest.json does not match the backup files or the format"
IFS=$'\x1f' read -r DB_NAME DB_OWNER FINGERPRINT REGISTRY TABLES PREP_JOBS ROLES MEMBERSHIPS IMAGE_ID <<<"$MANIFEST_VALUES"
[[ "$REGISTRY" == "$EXPECTED_REGISTRY" ]] || fail "the manifest records migrations '$REGISTRY', expected 0001-0014"
pass "manifest.json: format, file checksums, migrations 0001-0014"
docker image inspect "$IMAGE_ID" >/dev/null 2>&1 || fail "the PostgreSQL image $IMAGE_ID of the backup is not on this host"

# ------------------------------------------------------------------ 2. a new temporary PostgreSQL 17
STEP="temporary server"
WORK="$(mktemp -d "$WORK_ROOT/aegis-restore-verify.XXXXXXXX")"
WORK_ID="$(stat -c '%d:%i' "$WORK")"
install -d -m 0700 "$WORK/pgdata" "$WORK/bin"
SCRATCH="aegis-restore-verify-$(date -u +%Y%m%dt%H%M%Sz)-${WORK##*.}"
SCRATCH="${SCRATCH,,}"
[[ "$SCRATCH" != aegis-postgres ]] || fail "refusing to use the production container name"
docker run -d --name "$SCRATCH" --label "$LABEL=$SCRATCH" --network none --security-opt no-new-privileges:true \
    --pids-limit 256 --memory 1g -e POSTGRES_USER="$DB_OWNER" -e POSTGRES_DB="$DB_NAME" \
    -e POSTGRES_HOST_AUTH_METHOD=trust -v "$WORK/pgdata:/var/lib/postgresql/data:Z" "$IMAGE_ID" >/dev/null \
    || fail "could not start the temporary PostgreSQL"
ready=0
for _ in $(seq 1 90); do
    # the image starts a temporary init server first: wait for the second "ready" line
    if [[ "$(docker logs "$SCRATCH" 2>&1 | grep -c 'database system is ready to accept connections')" -ge 2 ]] \
       && docker exec "$SCRATCH" pg_isready -q -U "$DB_OWNER" -d "$DB_NAME" >/dev/null 2>&1; then
        ready=1; break
    fi
    sleep 1
done
(( ready )) || fail "the temporary PostgreSQL did not become ready"
for tool in psql pg_restore createdb dropdb; do
    printf '#!/bin/sh\nexec docker exec -i "%s" %s "$@"\n' "$SCRATCH" "$tool" > "$WORK/bin/$tool"
    chmod 0700 "$WORK/bin/$tool"
done
scratch_sql() { docker exec -i "$SCRATCH" psql -X -q -At -v ON_ERROR_STOP=1 -U "$DB_OWNER" -d "$DB_NAME" "$@"; }
SCRATCH_VERSION="$(scratch_sql <<<"SHOW server_version")"
[[ "$SCRATCH_VERSION" == 17.* ]] || fail "the temporary server is PostgreSQL $SCRATCH_VERSION, not 17"
pass "temporary PostgreSQL $SCRATCH_VERSION ($SCRATCH, no network)"

# ------------------------------------------------------------------ 3. the dump carries owners and ACLs
STEP="dump listing"
LISTING="$(docker exec -i "$SCRATCH" pg_restore --list < "$BACKUP/aegis_nexus.dump")" || fail "pg_restore cannot read the dump"
ACL_ENTRIES="$(grep -cE '^[0-9]+; [0-9]+ [0-9]+ ACL ' <<<"$LISTING" || true)"
OWNED="$(grep -cE '^[0-9]+; [0-9]+ [0-9]+ FUNCTION public ml_(prep_job|feature_mapping_revoke)[a-z_]*\(.*\) aegis_function_owner$' <<<"$LISTING" || true)"
(( ACL_ENTRIES > 0 )) && [[ "$OWNED" == 10 ]] || fail "the dump lacks owners or ACLs ($ACL_ENTRIES ACL entries, $OWNED/10 functions)"
pass "dump lists $ACL_ENTRIES ACL entries and 10 functions owned by aegis_function_owner"

# ------------------------------------------------------------------ 4. roles first
STEP="roles"
grep -vx "CREATE ROLE $DB_OWNER;" "$BACKUP/roles.sql" | scratch_sql >/dev/null || fail "roles.sql could not be applied"
GOT_ROLES="$(scratch_sql <<<"SELECT string_agg(rolname || ':' || concat_ws(',', 'login=' || rolcanlogin, 'super=' || rolsuper, 'createdb=' || rolcreatedb, 'createrole=' || rolcreaterole, 'replication=' || rolreplication, 'bypassrls=' || rolbypassrls, 'inherit=' || rolinherit), ';' ORDER BY rolname) FROM pg_roles WHERE rolname !~ '^pg_'")"
[[ "$GOT_ROLES" == "$ROLES" ]] || fail "restored role attributes differ from the manifest"
GOT_MEMBERSHIPS="$(scratch_sql <<<"SELECT coalesce(string_agg(m.rolname || '>' || g.rolname, ';' ORDER BY m.rolname, g.rolname), '') FROM pg_auth_members a JOIN pg_roles m ON m.oid = a.member JOIN pg_roles g ON g.oid = a.roleid WHERE m.rolname !~ '^pg_' AND g.rolname !~ '^pg_'")"
[[ "$GOT_MEMBERSHIPS" == "$MEMBERSHIPS" ]] || fail "restored role memberships differ from the manifest"
pass "roles and memberships restored as recorded (no passwords in the backup)"

# ------------------------------------------------------------------ 5. the database, owners and ACLs kept
STEP="restore"
docker exec -i "$SCRATCH" pg_restore --exit-on-error --no-tablespaces -U "$DB_OWNER" -d "$DB_NAME" \
    < "$BACKUP/aegis_nexus.dump" >/dev/null || fail "pg_restore failed"
scratch_sql -c "REVOKE TEMPORARY ON DATABASE \"$DB_NAME\" FROM PUBLIC, aegis_app, aegis_worker" </dev/null >/dev/null \
    || fail "database-level REVOKE TEMPORARY (0013) failed"
pass "pg_restore --exit-on-error with owners and ACLs; REVOKE TEMPORARY ON DATABASE (0013)"

# ------------------------------------------------------------------ 6. same owners, ACLs, migrations
STEP="compare"
FINGERPRINT_SQL="$(python3 -I -c '
import re, sys
text = open(sys.argv[1], encoding="utf-8").read()
m = re.search(r"^FINGERPRINT_SQL=\"(.*?)\"\n", text, re.S | re.M)
print(m.group(1).replace("\\\"", "\""))' "$REPO_DIR/scripts/v14_6b2_restore_verify.sh")"
[[ "$(scratch_sql <<<"$FINGERPRINT_SQL")" == "$FINGERPRINT" ]] || fail "owners/ACLs of the restored database differ from the live database at backup time"
[[ "$(scratch_sql <<<"SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")" == "$EXPECTED_REGISTRY" ]] \
    || fail "schema_migrations of the restored database is not 0001-0014"
[[ "$(scratch_sql <<<"SELECT count(*) FROM information_schema.tables WHERE table_schema = 'public'")" == "$TABLES" ]] \
    || fail "public table count differs from the manifest"
pass "owner/ACL fingerprint = live database at backup time (${FINGERPRINT#*|} entries); migrations 0001-0014; $TABLES public tables"

# ------------------------------------------------------------------ 7. the existing V14.6b.2 verification, unchanged
STEP="v14_6b2_restore_verify"
V14_OUT="$(PATH="$WORK/bin:$PATH" AEGIS_PG_LOCAL=1 POSTGRES_USER="$DB_OWNER" POSTGRES_DB="$DB_NAME" \
    bash "$REPO_DIR/scripts/v14_6b2_restore_verify.sh" "$BACKUP/aegis_nexus.dump" "$PREP_JOBS" 2>&1)" \
    || { echo "$V14_OUT" | tail -20 >&2; fail "scripts/v14_6b2_restore_verify.sh failed"; }
V14_LINES="$(grep -E '^(PASS: |RESTORE VERIFY|Public tables:|Schema migrations:|V14\.6b\.[12] security checks: PASS)' <<<"$V14_OUT" || true)"
grep -qx 'RESTORE VERIFY (owners and privileges): PASS' <<<"$V14_OUT" || fail "scripts/v14_6b2_restore_verify.sh did not report PASS"
pass "scripts/v14_6b2_restore_verify.sh: RESTORE VERIFY (owners and privileges): PASS"

STEP="done"
RESULT=PASS
log "RESTORE VERIFY: PASS ($NAME)"
