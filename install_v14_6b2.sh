#!/usr/bin/env bash
set -Eeuo pipefail

# AEGIS NEXUS V14.6b.2 security hardening installer: API 0.16.1-working / migration 0013
# -> API 0.16.2-working / migration 0014 (SECURITY DEFINER functions owned by the NOLOGIN,
# non-superuser role aegis_function_owner instead of the bootstrap superuser
# aegis_db_owner). Frontend 0.5.0-working is unchanged and is neither rebuilt nor
# recreated. aegis_db_owner itself is not changed (it stays the migration, backup and
# restore superuser). See README_RELEASE_V14_6B2.md.
#
# The prepare worker stays off: compose.worker.yaml is never used, no worker
# container may exist, aegis_worker must be NOLOGIN without sessions and
# AEGIS_ML_WORKER_ENABLED must be false or absent in .env (C4 is not done).
#
#   cd /opt/aegis-nexus && git fetch --prune origin
#   git show <RELEASE_SHA>:install_v14_6b2.sh > /root/install_v14_6b2.sh
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       bash /root/install_v14_6b2.sh --preflight     # read-only checks
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       bash /root/install_v14_6b2.sh --dry-run       # read-only checks + the exact plan
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       nohup setsid bash /root/install_v14_6b2.sh > /root/install_v14_6b2.log 2>&1 &
#
# Order: prechecks (incl. SECURITY DEFINER owners and the cluster roles, read-only) ->
# backups (PostgreSQL dump, PostgreSQL dump WITH owners and privileges, Git bundle,
# source archive, API rollback image tag, approved-version and approved-mapping
# snapshots, published OpenAPI) -> checkout -> build API -> server tests -> migration
# 0014 (skipped when already registered) -> data and security checks -> the running
# 0.16.1 API on the 0014 schema (health + SECURITY DEFINER probe, rolled back) -> deploy
# API -> runtime checks (OpenAPI byte-identical to the 0.16.1 one) -> restore
# verification (plain dump, and a dump with owners and privileges after 0014).
# Any failure before completion restores the baseline checkout, the API image tag
# and the API container. 0014 is forward-only and is never reverted; the 0.16.1
# runtime works on it (CI job "Release · 0.16.1 on the 0014 schema").
#
# The script never prints passwords, keys, cookies or dataset content.

PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis-nexus}"
LOCK_FILE="${AEGIS_INSTALL_LOCK:-/run/aegis-nexus-install.lock}"
QUARANTINE_DIR="/var/lib/aegis-nexus/ml-quarantine"
API_BIND="${AEGIS_API_BIND:-192.168.1.192:8000}"
FRONTEND_BIND="${AEGIS_FRONTEND_BIND:-192.168.1.192:8080}"
RELEASE="${AEGIS_RELEASE_COMMIT:-}"
BASELINE="${AEGIS_BASELINE_COMMIT:-}"
BASELINE_API_VERSION="0.16.1-working"
EXPECTED_API_VERSION="0.16.2-working"
EXPECTED_API_IMAGE="aegis-nexus-api:0.16.2-working"
EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.5.0-working"
WORKER_CONTAINER="aegis-ml-worker"
# Applied strictly in this order; each one is skipped when already registered.
V14_6B_MIGRATIONS=(
    "0014:0014_security_definer_owner_hardening.sql"
)
REQUIRED_EARLIER_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013)
FUNCTION_OWNER="aegis_function_owner"
BASELINE_BRANCHES=(origin/main)
SCORE_TARGET="${AEGIS_SCORE_TARGET:-impact_score}"
# API and frontend definitions only (the frontend is not touched). No compose.worker.yaml.
COMPOSE_FILES=(-f compose.yaml -f compose.backend.yaml)
MIN_FREE_KB=$((10 * 1024 * 1024))
STAMP="$(date +%Y%m%d_%H%M%S)"
PREFLIGHT=0
DRY_RUN=0

CHECKED_OUT=0
BUILD_STARTED=0
MIGRATIONS_STARTED=0
DEPLOY_STARTED=0
DB_BACKUP=""
ACL_BACKUP_PRE=""
ACL_BACKUP_POST=""
SOURCE_BACKUP=""
API_ROLLBACK_REF=""
API_BASELINE_IMAGE_REF=""
FRONTEND_CONTAINER_ID=""
APPLIED_MIGRATIONS=()
TEST_TREE=""
SNAPSHOT_FILE=""

log() { printf '%s\n' "$*"; }
section() { printf '\n=== %s ===\n' "$*"; }
plan() { printf 'DRY RUN: %s\n' "$*"; }

# The classic BuildKit path is used for the build: the bake session failed once on
# this server ("only one connection allowed"). BuildKit cache mounts still apply.
export COMPOSE_BAKE="${COMPOSE_BAKE:-false}"
export DOCKER_BUILDKIT=1

# The worker flag and split key ID come from .env only: a value exported in the
# operator's shell would override .env in compose interpolation, so it is removed.
compose() {
    (cd "$PROJECT_DIR" && env -u AEGIS_ML_WORKER_ENABLED -u AEGIS_ML_SPLIT_KEY_ID \
        docker compose "${COMPOSE_FILES[@]}" "$@")
}

health_of() { docker inspect "$1" --format '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' 2>/dev/null || echo missing; }

wait_healthy() {
    local container="$1" attempts="$2" status="starting"
    for ((i = 1; i <= attempts; i++)); do
        status="$(health_of "$container")"
        log "$container health $i/$attempts: $status"
        [[ "$status" == "healthy" ]] && return 0
        [[ "$status" == "unhealthy" || "$status" == "missing" ]] && return 1
        sleep 3
    done
    return 1
}

rollback_runtime() {
    local exit_code="${1:-1}"
    # set -E propagates the ERR trap into command substitutions: roll back only
    # once, in the main shell (the failing subshell just reports its status).
    if (( BASH_SUBSHELL > 0 )); then exit "$exit_code"; fi
    trap - ERR INT TERM
    set +e
    echo "ERROR: V14.6b.2 installation failed (exit code ${exit_code})." >&2
    [[ -n "$TEST_TREE" && -d "$TEST_TREE" ]] && rm -rf "$TEST_TREE"
    if [[ "$CHECKED_OUT" == "1" ]]; then
        echo "Rolling back source checkout to baseline ${BASELINE}" >&2
        (cd "$PROJECT_DIR" && git checkout --quiet --force --detach "$BASELINE")
    fi
    if [[ "$BUILD_STARTED" == "1" ]]; then
        # Restore the baseline tags even when no container was replaced yet (a
        # rebuilt tag must never point at the release image after a failure).
        echo "Restoring baseline image tags" >&2
        [[ -n "$API_ROLLBACK_REF" ]] && docker tag "$API_ROLLBACK_REF" "$API_BASELINE_IMAGE_REF"
    fi
    if [[ "$DEPLOY_STARTED" == "1" ]]; then
        echo "Restoring baseline runtime containers" >&2
        compose up -d --no-build --force-recreate --no-deps api
        wait_healthy aegis-api 40 || echo "WARNING: baseline API is not healthy after rollback" >&2
    else
        echo "Running containers were not replaced." >&2
    fi
    if [[ "$MIGRATIONS_STARTED" == "1" ]]; then
        echo "Database migrations applied in this run: ${APPLIED_MIGRATIONS[*]:-none}" >&2
        echo "Migrations are forward-only and were NOT reverted. The baseline (0.16.1) runtime is" >&2
        echo "compatible with the 0014 schema (CI: Release · 0.16.1 on the 0014 schema; README_RELEASE_V14_6B2.md)." >&2
        echo "Restore the database only on a separate Project Lead decision, from:" >&2
        echo "  ${ACL_BACKUP_PRE:-$DB_BACKUP}" >&2
        echo "following README_RELEASE_V14_6B2.md (Rollback; roles before objects)." >&2
    fi
    [[ -n "$SOURCE_BACKUP" ]] && echo "Source backup: $SOURCE_BACKUP" >&2
    exit "$exit_code"
}

fail() {
    echo "ERROR: $*" >&2
    rollback_runtime 1
}

trap 'rollback_runtime $?' ERR
trap 'rollback_runtime 130' INT TERM

for argument in "$@"; do
    case "$argument" in
        --preflight) PREFLIGHT=1 ;;
        --dry-run) DRY_RUN=1 ;;
        *) fail "unknown argument: $argument" ;;
    esac
done

# ----------------------------------------------------------------- prechecks
section "PRECHECKS"
[[ "$(id -u)" == "0" ]] || fail "run the installer as root"
for tool in git docker curl sha256sum awk flock stat python3 cmp df; do
    command -v "$tool" >/dev/null || fail "required tool is missing: $tool"
done
docker compose version >/dev/null || fail "docker compose plugin is required"
[[ -d "$PROJECT_DIR/.git" ]] || fail "Git repository not found at $PROJECT_DIR"
exec 9>"$LOCK_FILE"
flock -n 9 || fail "another AEGIS installation is running"

[[ "$RELEASE" =~ ^[0-9a-f]{40}$ ]] || fail "AEGIS_RELEASE_COMMIT must be a full 40-character commit SHA"
[[ "$BASELINE" =~ ^[0-9a-f]{40}$ ]] || fail "AEGIS_BASELINE_COMMIT must be a full 40-character commit SHA"

cd "$PROJECT_DIR"
git cat-file -e "${RELEASE}^{commit}" 2>/dev/null || fail "release commit is not present; run git fetch origin"
git rev-parse --verify --quiet origin/main >/dev/null || fail "origin/main is unknown; run git fetch origin"
git merge-base --is-ancestor "$RELEASE" origin/main \
    || fail "release commit is not merged into origin/main (unreviewed code is not deployed)"

echo "--- release integrity ---"
SELF_PATH="$(readlink -f "${BASH_SOURCE[0]}")"
git show "${RELEASE}:install_v14_6b2.sh" | cmp -s - "$SELF_PATH" \
    || fail "this installer differs from install_v14_6b2.sh in the release commit"
for entry in "${V14_6B_MIGRATIONS[@]}"; do
    git cat-file -e "${RELEASE}:migrations/${entry#*:}" 2>/dev/null \
        || fail "release commit lacks migrations/${entry#*:}"
done
for file in scripts/v14_6a_release_checks.sql scripts/v14_6b_release_checks.sql scripts/v14_6b1_security_checks.sql \
        scripts/v14_6b2_security_checks.sql scripts/v14_6b2_cluster_roles.sql scripts/v14_6b2_restore_verify.sh \
        scripts/v14_6a_release_smoke.py scripts/run_v14_6a_release_smoke.sh scripts/v14_6b_worker_activate.sh \
        compose.worker.yaml README_RELEASE_V14_6B2.md; do
    git cat-file -e "${RELEASE}:${file}" 2>/dev/null || fail "release commit lacks $file"
done
log "installer sha256: $(sha256sum "$SELF_PATH" | awk '{print $1}') (matches release commit)"
log "release commit:   $RELEASE"
log "release tree:     $(git rev-parse "${RELEASE}^{tree}")"
if [[ "${AEGIS_REQUIRE_SIGNED_COMMIT:-0}" == "1" ]]; then
    git verify-commit "$RELEASE" >/dev/null 2>&1 || fail "release commit signature is not valid"
    log "release signature: valid"
fi

echo "--- baseline ---"
HEAD_COMMIT="$(git rev-parse HEAD)"
[[ "$HEAD_COMMIT" == "$BASELINE" ]] \
    || fail "server HEAD ${HEAD_COMMIT} differs from AEGIS_BASELINE_COMMIT ${BASELINE}"
# An upgrade only moves forward: a release older than (or beside) the running
# baseline would be a silent downgrade, even when both are on origin/main.
git merge-base --is-ancestor "$BASELINE" "$RELEASE" \
    || fail "release commit must be a descendant of the baseline"
log "release descends from the baseline"
BASELINE_BRANCH=""
for candidate in "${BASELINE_BRANCHES[@]}"; do
    if git rev-parse --verify --quiet "$candidate" >/dev/null \
        && git merge-base --is-ancestor "$BASELINE" "$candidate"; then
        BASELINE_BRANCH="$candidate"
        break
    fi
done
[[ -n "$BASELINE_BRANCH" ]] || fail "baseline is not on a reviewed line (${BASELINE_BRANCHES[*]})"
log "baseline reviewed on: $BASELINE_BRANCH"
# Clean means: nothing staged, no untracked files and no content changes. Some
# baseline blobs were committed with CRLF although .gitattributes requires LF;
# differences that consist only of line endings are tolerated (and listed).
UNTRACKED="$(git ls-files --others --exclude-standard)"
if [[ -n "$UNTRACKED" ]] || ! git diff --cached --quiet \
        || ! git diff --quiet --ignore-cr-at-eol HEAD --; then
    echo "Uncommitted or untracked files (paths only):" >&2
    git status --porcelain --untracked-files=all | awk '{print "  " $2}' | head -50 >&2
    fail "Git worktree must be clean (see README_RELEASE_V14.md, Preconditions)"
fi
EOL_ONLY="$(git status --porcelain --untracked-files=no | awk '{print $2}')"
if [[ -n "$EOL_ONLY" ]]; then
    log "line-ending-only differences tolerated (CRLF blobs):"
    printf '  %s\n' $EOL_ONLY
fi
log "baseline: $BASELINE (clean worktree)"

echo "--- configuration ---"
[[ -f "$PROJECT_DIR/.env" ]] || fail ".env with POSTGRES_DB/POSTGRES_USER is required"
for secret in postgres_admin_password app_db_password ml_fingerprint_key; do
    [[ -s "$PROJECT_DIR/secrets/$secret" ]] || fail "secret file secrets/$secret is missing"
done
# The worker is off until C4: the flag must be false or absent in .env.
# The value is read, never sourced.
ENV_FLAG="$(awk -F= '/^[[:space:]]*AEGIS_ML_WORKER_ENABLED[[:space:]]*=/{v=$2} END{gsub(/[[:space:]"'\'']/, "", v); print tolower(v)}' "$PROJECT_DIR/.env")"
[[ -z "$ENV_FLAG" || "$ENV_FLAG" == "false" ]] \
    || fail "AEGIS_ML_WORKER_ENABLED in .env must be false or absent for this hotfix (found '$ENV_FLAG'); use v14_6b_worker_activate.sh --disable first"
log "worker flag in .env: ${ENV_FLAG:-absent} (worker stays disabled)"
if grep -qE '^[[:space:]]*AEGIS_ML_SPLIT_KEY_ID[[:space:]]*=[[:space:]]*[0-9a-f]' "$PROJECT_DIR/.env"; then
    log "note: AEGIS_ML_SPLIT_KEY_ID is already set in .env (C3 was prepared); it has no effect while the flag is false"
fi
compose config --quiet || fail "baseline compose configuration is invalid"

echo "--- runtime ---"
for container in aegis-postgres aegis-api aegis-frontend; do
    [[ "$(health_of "$container")" == "healthy" ]] || fail "$container is not healthy"
done
if [[ -n "$(docker ps -a --filter "name=^${WORKER_CONTAINER}\$" --format '{{.Names}}')" ]]; then
    fail "container $WORKER_CONTAINER exists; the hotfix is installed without a worker (v14_6b_worker_activate.sh --disable)"
fi
log "no $WORKER_CONTAINER container"
CURRENT_VERSION="$(curl -fsS --max-time 5 "http://${API_BIND}/api/v1/version" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
log "running API version: $CURRENT_VERSION"
OPENAPI_BEFORE="$(curl -fsS --max-time 10 "http://${API_BIND}/api/openapi.json" | python3 -c 'import json,sys,hashlib; print(hashlib.sha256(json.dumps(json.load(sys.stdin), sort_keys=True).encode()).hexdigest())')"
log "published OpenAPI (canonical sha256): $OPENAPI_BEFORE"
[[ "$CURRENT_VERSION" == "$BASELINE_API_VERSION" || "$CURRENT_VERSION" == "$EXPECTED_API_VERSION" ]] \
    || fail "running API is $CURRENT_VERSION; this upgrade starts from $BASELINE_API_VERSION"
API_BASELINE_IMAGE_REF="$(docker inspect aegis-api --format '{{.Config.Image}}')"
FRONTEND_IMAGE_REF="$(docker inspect aegis-frontend --format '{{.Config.Image}}')"
[[ "$FRONTEND_IMAGE_REF" == "$EXPECTED_FRONTEND_IMAGE" ]] \
    || fail "running frontend is $FRONTEND_IMAGE_REF, expected $EXPECTED_FRONTEND_IMAGE (it is not changed by this hotfix)"
API_BASELINE_IMAGE_ID="$(docker inspect aegis-api --format '{{.Image}}')"
FRONTEND_CONTAINER_ID="$(docker inspect aegis-frontend --format '{{.Id}}')"
log "running images: $API_BASELINE_IMAGE_REF / $FRONTEND_IMAGE_REF (frontend kept)"

echo "--- migration registry ---"
psql_scalar() {
    docker exec aegis-postgres sh -c \
        'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$1"' sh "$1"
}
registered() { [[ ",$(psql_scalar "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")," == *",$1,"* ]]; }
REGISTERED="$(psql_scalar "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")"
log "registered migrations: $REGISTERED"
for version in "${REQUIRED_EARLIER_MIGRATIONS[@]}"; do
    [[ ",$REGISTERED," == *",$version,"* ]] || fail "required earlier migration $version is not registered"
done
PENDING=()
PREVIOUS_REGISTERED=1
for entry in "${V14_6B_MIGRATIONS[@]}"; do
    version="${entry%%:*}"
    if [[ ",$REGISTERED," == *",$version,"* ]]; then
        [[ "$PREVIOUS_REGISTERED" == "1" ]] || fail "migration $version is registered but an earlier V14.6b migration is not"
    else
        PENDING+=("$entry")
        PREVIOUS_REGISTERED=0
    fi
done
log "pending V14.6b migrations: ${PENDING[*]:-none}"

echo "--- approved external dataset versions and feature mappings ---"
# Identity of every approved version and every approved mapping: ids, checksums,
# approval counts and the profiled target column name. No dataset values.
APPROVED_SNAPSHOT_SQL="SELECT d.id || '|' || d.version_no || '|' || d.status || '|' || coalesce(d.normalized_checksum, '-')
  || '|' || coalesce(p.checksum, '-') || '|' || coalesce(d.target_column, '-') || '|'
  || (SELECT count(*) FROM ml_dataset_approval a WHERE a.dataset_version_id = d.id AND a.review_submission_id IS NOT NULL)
  || '|' || coalesce((SELECT s.status || ':' || s.profile_checksum FROM ml_dataset_review_submission s WHERE s.dataset_version_id = d.id), '-')
  FROM ml_external_dataset_version d LEFT JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
  WHERE d.status = 'approved' ORDER BY d.id"
MAPPING_SNAPSHOT_SQL="SELECT m.id || '|' || m.dataset_version_id || '|' || m.status || '|' || btrim(m.mapping_checksum)
  || '|' || coalesce(btrim(m.policy_snapshot_checksum), '-') || '|' || coalesce(btrim(m.profile_checksum), '-')
  FROM ml_feature_mapping m WHERE m.status = 'approved' ORDER BY m.id"
APPROVED_BEFORE="$(psql_scalar "$APPROVED_SNAPSHOT_SQL")"
MAPPINGS_BEFORE="$(psql_scalar "$MAPPING_SNAPSHOT_SQL")"
APPROVED_COUNT="$(grep -c . <<<"$APPROVED_BEFORE" || true)"
MAPPING_COUNT="$(grep -c . <<<"$MAPPINGS_BEFORE" || true)"
APPROVED_IDS="$(awk -F'|' 'NF {print $1}' <<<"$APPROVED_BEFORE" | paste -sd, -)"
MAPPING_IDS="$(awk -F'|' 'NF {print $1}' <<<"$MAPPINGS_BEFORE" | paste -sd, -)"
log "approved versions: $APPROVED_COUNT; approved mappings: $MAPPING_COUNT"
[[ -n "$APPROVED_IDS" ]] && log "approved version ids: $APPROVED_IDS"
[[ -n "$MAPPING_IDS" ]] && log "approved mapping ids: $MAPPING_IDS"
if [[ "$(psql_scalar "SELECT to_regclass('public.ml_training_prep_job') IS NOT NULL")" == "t" ]]; then
    PREP_JOBS_BEFORE="$(psql_scalar "SELECT count(*) FROM ml_training_prep_job")"
else
    PREP_JOBS_BEFORE=0
fi
TRAINING_RUNS="$(psql_scalar "SELECT count(*) FROM ml_training_run")"
WORKER_ROLE="$(psql_scalar "SELECT rolcanlogin::text || '|' || (SELECT count(*) FROM pg_stat_activity WHERE usename = 'aegis_worker') FROM pg_roles WHERE rolname = 'aegis_worker'")"
[[ "$WORKER_ROLE" == "false|0" ]] || fail "aegis_worker must exist, be NOLOGIN and have no session (found '$WORKER_ROLE'); C4 is not done"
log "aegis_worker: NOLOGIN, no sessions"
[[ "$PREP_JOBS_BEFORE" == "0" ]] || fail "ml_training_prep_job has $PREP_JOBS_BEFORE rows; 0.16.2 is installed before C4 only (0 prepare jobs)"
[[ "$TRAINING_RUNS" == "0" ]] || fail "ml_training_run has $TRAINING_RUNS rows; external training must not exist"
log "prepare jobs: $PREP_JOBS_BEFORE; training runs: 0"

echo "--- SECURITY DEFINER owners and cluster roles (read-only) ---"
# The migration account (POSTGRES_USER) must be a superuser: 0014 creates a role and
# changes function owners. It is recorded, never altered.
MIGRATION_ACCOUNT="$(psql_scalar "/* q:migration_account */ SELECT current_user || '|' || rolsuper::text || '|' || (oid = 10)::text FROM pg_roles WHERE rolname = current_user")"
IFS='|' read -r MIGRATION_USER MIGRATION_SUPER MIGRATION_BOOTSTRAP <<<"$MIGRATION_ACCOUNT"
[[ "$MIGRATION_SUPER" == "true" ]] || fail "the migration account $MIGRATION_USER is not a superuser; 0014 cannot be applied"
SUPERUSERS="$(psql_scalar "/* q:superusers */ SELECT string_agg(rolname, ',' ORDER BY rolname) FROM pg_roles WHERE rolsuper")"
log "migration account: $MIGRATION_USER (superuser, bootstrap=$MIGRATION_BOOTSTRAP); superusers in the cluster: $SUPERUSERS"
log "note: $MIGRATION_USER stays superuser (not changed by 0.16.2; residual risk, separate task)"
# Exactly 10 SECURITY DEFINER functions, all owned either by the migration superuser
# (before 0014) or by $FUNCTION_OWNER (0014 already applied).
DEFINER_OWNERS="$(psql_scalar "/* q:definer_owners */ SELECT count(*) || '|' || coalesce(string_agg(DISTINCT pg_get_userbyid(p.proowner), ','), '-') FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_%'")"
IFS='|' read -r DEFINER_COUNT DEFINER_OWNER <<<"$DEFINER_OWNERS"
[[ "$DEFINER_COUNT" == "10" ]] || fail "expected 10 SECURITY DEFINER functions, found $DEFINER_COUNT"
[[ "$DEFINER_OWNER" == "$MIGRATION_USER" || "$DEFINER_OWNER" == "$FUNCTION_OWNER" ]] \
    || fail "SECURITY DEFINER functions are owned by '$DEFINER_OWNER' (expected $MIGRATION_USER before 0014 or $FUNCTION_OWNER after)"
log "SECURITY DEFINER functions: $DEFINER_COUNT, owner $DEFINER_OWNER"
# The new role either does not exist yet, or has exactly the attributes 0014 requires.
OWNER_ROLE="$(psql_scalar "/* q:function_owner_role */ SELECT coalesce((SELECT CASE WHEN NOT (rolsuper OR rolcanlogin OR rolinherit OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls) AND NOT EXISTS (SELECT 1 FROM pg_auth_members m WHERE m.roleid = r.oid OR m.member = r.oid) THEN 'ok' ELSE 'unexpected' END FROM pg_roles r WHERE rolname = '$FUNCTION_OWNER'), 'absent')")"
[[ "$OWNER_ROLE" == "absent" || "$OWNER_ROLE" == "ok" ]] \
    || fail "role $FUNCTION_OWNER exists with attributes or memberships 0014 does not accept; resolve before installing"
log "role $FUNCTION_OWNER: $OWNER_ROLE"
[[ "$OWNER_ROLE" == "ok" || "$DEFINER_OWNER" != "$FUNCTION_OWNER" ]] || fail "functions owned by a missing role"

echo "--- disk ---"
DOCKER_ROOT="$(docker info --format '{{.DockerRootDir}}')"
BACKUP_PARENT="$BACKUP_ROOT"
while [[ ! -d "$BACKUP_PARENT" ]]; do BACKUP_PARENT="$(dirname "$BACKUP_PARENT")"; done
for path in "$BACKUP_PARENT" "$DOCKER_ROOT"; do
    free_kb="$(df -Pk "$path" | awk 'NR==2 {print $4}')"
    (( free_kb > MIN_FREE_KB )) || fail "less than 10 GiB free on $path (docker builder prune only with permission)"
done
log "disk space: OK, >= 10 GiB ($BACKUP_PARENT, $DOCKER_ROOT)"

echo "--- SELinux ---"
HOST_SELINUX=0
DOCKER_SELINUX=0
if command -v selinuxenabled >/dev/null && selinuxenabled; then HOST_SELINUX=1; fi
DOCKER_SECURITY_OPTIONS="$(docker info --format '{{json .SecurityOptions}}')"
if [[ "$DOCKER_SECURITY_OPTIONS" == *name=selinux* ]]; then DOCKER_SELINUX=1; fi
if [[ "$HOST_SELINUX" == "1" && "$DOCKER_SELINUX" == "1" ]]; then
    log "SELinux: host enabled, Docker daemon enforces container labels (:z/:Z apply)"
elif [[ "$HOST_SELINUX" == "1" ]]; then
    log "WARNING: SELinux is enabled on the host, but the Docker daemon runs without SELinux support."
    log "WARNING: the hotfix does not depend on C2; the worker must NOT be activated before C2 (D2)."
else
    log "SELinux: not enabled on the host"
fi
API_RUNTIME_USER="$(docker inspect aegis-api --format '{{.Config.User}}')"
[[ "$API_RUNTIME_USER" =~ ^[0-9]+:[0-9]+$ ]] || fail "running API user must be numeric uid:gid, got '$API_RUNTIME_USER'"

if [[ "$PREFLIGHT" == "1" ]]; then
    trap - ERR INT TERM
    section "PREFLIGHT PASSED (no changes made)"
    exit 0
fi

if [[ "$DRY_RUN" == "1" ]]; then
    trap - ERR INT TERM
    section "DRY RUN (preflight passed; nothing below is executed)"
    plan "backup: approved-version and approved-mapping snapshots -> $BACKUP_ROOT/releases/pre_v14_6b2_${STAMP}_*.txt"
    plan "backup: scripts/aegis_backup.sh (PostgreSQL dump + Git bundle + manifest) under $BACKUP_ROOT"
    plan "backup: pg_dump with owners and privileges -> $BACKUP_ROOT/postgres/aegis_nexus_${STAMP}_pre_v14_6b2_owner_acl.dump"
    plan "backup: git archive $BASELINE -> $BACKUP_ROOT/releases/pre_v14_6b2_${STAMP}_${BASELINE:0:12}.tar.gz"
    plan "backup: docker tag $API_BASELINE_IMAGE_ID aegis-nexus-api:rollback-pre-v14-6b2-${STAMP}"
    plan "checkout: git checkout --force --detach $RELEASE"
    plan "build: docker compose ${COMPOSE_FILES[*]} build --pull api -> $EXPECTED_API_IMAGE (frontend $EXPECTED_FRONTEND_IMAGE kept)"
    plan "tests: scripts/run_v14_server_tests.sh $EXPECTED_API_IMAGE <git archive $RELEASE>"
    if (( ${#PENDING[@]} == 0 )); then
        plan "migrations: none pending (0014 already registered)"
    fi
    for entry in "${PENDING[@]}"; do
        plan "migration: ${entry#*:} sha256=$(git show "${RELEASE}:migrations/${entry#*:}" | sha256sum | awk '{print $1}') (one transaction, forward-only)"
    done
    plan "data checks: snapshots unchanged ($APPROVED_COUNT versions, $MAPPING_COUNT mappings); v14_6a_release_checks.sql; v14_6b_release_checks.sql (worker NOLOGIN, 0 table privileges, 6 functions, prepare jobs = $PREP_JOBS_BEFORE, ml_training_run = 0); v14_6b1_security_checks.sql (search_path with pg_temp last, no TEMP/CREATE); v14_6b2_security_checks.sql (owner $FUNCTION_OWNER: not superuser, NOLOGIN, no attribute or membership; EXECUTE matrix; minimal privileges)"
    plan "0.16.1 on the 0014 schema: running $BASELINE_API_VERSION API healthy and ready; SECURITY DEFINER probe as aegis_app/aegis_worker (one transaction, rolled back)"
    plan "deploy: docker compose ${COMPOSE_FILES[*]} up -d --no-build --force-recreate --no-deps api (frontend container not recreated)"
    plan "deploy: AEGIS_ML_WORKER_ENABLED=false; compose.worker.yaml is not used; no $WORKER_CONTAINER container is created"
    plan "runtime checks: API $EXPECTED_API_VERSION, OpenAPI identical to $OPENAPI_BEFORE, approved_external.worker=false, enqueue -> 403 ml.worker.disabled, no split key in the API, frontend unchanged, container hardening"
    plan "restore verification: scripts/aegis_restore_verify.sh <pre-install dump>; pg_dump with owners and privileges after 0014 + scripts/v14_6b2_restore_verify.sh (roles first, owners/ACLs identical, security checks on the copy)"
    plan "rollback on failure: baseline checkout, API image tag, API container; 0014 is NOT reverted; $MIGRATION_USER is NOT changed"
    section "DRY RUN COMPLETE (no changes made)"
    exit 0
fi

# ------------------------------------------------------------------- backups
section "BACKUPS"
install -d -m 0700 "$BACKUP_ROOT/releases"
SNAPSHOT_FILE="$BACKUP_ROOT/releases/pre_v14_6b2_${STAMP}_approved_versions.txt"
MAPPING_SNAPSHOT_FILE="$BACKUP_ROOT/releases/pre_v14_6b2_${STAMP}_approved_mappings.txt"
(umask 077 && printf '%s\n' "$APPROVED_BEFORE" > "$SNAPSHOT_FILE" && printf '%s\n' "$MAPPINGS_BEFORE" > "$MAPPING_SNAPSHOT_FILE")
log "snapshots: $SNAPSHOT_FILE ($APPROVED_COUNT versions), $MAPPING_SNAPSHOT_FILE ($MAPPING_COUNT mappings)"
BACKUP_OUTPUT="$(AEGIS_PROJECT_DIR="$PROJECT_DIR" AEGIS_BACKUP_ROOT="$BACKUP_ROOT" \
    bash "$PROJECT_DIR/scripts/aegis_backup.sh")"
printf '%s\n' "$BACKUP_OUTPUT"
DB_BACKUP="$(awk -F= '/^DB_BACKUP=/{print $2}' <<<"$BACKUP_OUTPUT")"
[[ -n "$DB_BACKUP" && -s "$DB_BACKUP" ]] || fail "database backup path was not returned"
# aegis_backup.sh makes --no-owner --no-acl dumps: they restore data, not the function
# owners and grants. This second dump keeps owners and privileges (README_RELEASE_V14_6B2.md).
pg_dump_owner_acl() {
    local target="$1"
    (umask 077 && docker exec aegis-postgres sh -c \
        'pg_dump --format=custom --username="$POSTGRES_USER" --dbname="$POSTGRES_DB"' > "$target")
    chmod 0600 "$target"
    docker exec -i aegis-postgres pg_restore --list < "$target" | grep -qE ' ACL ' \
        || fail "$target lists no privileges"
    log "owner/ACL dump: $target sha256=$(sha256sum "$target" | awk '{print $1}')"
}
ACL_BACKUP_PRE="$BACKUP_ROOT/postgres/aegis_nexus_${STAMP}_pre_v14_6b2_owner_acl.dump"
pg_dump_owner_acl "$ACL_BACKUP_PRE"

SOURCE_BACKUP="$BACKUP_ROOT/releases/pre_v14_6b2_${STAMP}_${BASELINE:0:12}.tar.gz"
git archive --format=tar.gz --output="$SOURCE_BACKUP" "$BASELINE"
chmod 0600 "$SOURCE_BACKUP"
log "source backup: $SOURCE_BACKUP sha256=$(sha256sum "$SOURCE_BACKUP" | awk '{print $1}')"

API_ROLLBACK_REF="aegis-nexus-api:rollback-pre-v14-6b2-${STAMP}"
docker tag "$API_BASELINE_IMAGE_ID" "$API_ROLLBACK_REF"
log "runtime rollback image: $API_ROLLBACK_REF"

# ------------------------------------------------------------------ checkout
section "CHECKOUT RELEASE"
# -f is safe here: the precheck proved that only line endings differ.
git checkout --quiet --force --detach "$RELEASE"
CHECKED_OUT=1
log "HEAD: $(git rev-parse HEAD)"
compose config --quiet || fail "release compose configuration is invalid"
# The rendered API configuration keeps the worker off and holds no split key.
compose config --format json | python3 -c '
import json, sys
services = json.load(sys.stdin)["services"]
assert "ml-worker" not in services, "the worker service is part of the API configuration"
api = services["api"]
env = api.get("environment") or {}
assert env.get("AEGIS_ML_WORKER_ENABLED") == "false", "rendered AEGIS_ML_WORKER_ENABLED is not false"
assert "AEGIS_ML_SPLIT_KEY_FILE" not in env, "the API must not receive the split key"
assert not any(s.get("source") == "ml_split_key" for s in api.get("secrets") or []), "split key secret on the API"
print("PASS: rendered api: AEGIS_ML_WORKER_ENABLED=false, no split key, no worker service")
'

# --------------------------------------------------------------------- build
section "BUILD"
BUILD_STARTED=1
compose build --pull api
[[ "$(compose config --images | grep -c -e "^${EXPECTED_API_IMAGE}$" -e "^${EXPECTED_FRONTEND_IMAGE}$")" == "2" ]] \
    || fail "compose image tags do not match the release"
API_USER="$(docker image inspect "$EXPECTED_API_IMAGE" --format '{{.Config.User}}')"
log "api image user: $API_USER"
[[ -n "$API_USER" && "$API_USER" != "0" && "${API_USER%%:*}" != "root" ]] || fail "API image runs as root"

# ----------------------------------------------------------------- quarantine
section "QUARANTINE STORAGE"
API_UID="${API_USER%%:*}"
API_GID="${API_USER##*:}"
[[ "$API_UID" =~ ^[0-9]+$ && "$API_GID" =~ ^[0-9]+$ ]] || fail "API image user must be numeric uid:gid"
install -d -m 0755 -o root -g root /var/lib/aegis-nexus
install -d -m 0700 -o "$API_UID" -g "$API_GID" "$QUARANTINE_DIR"
chown "$API_UID:$API_GID" "$QUARANTINE_DIR"
chmod 0700 "$QUARANTINE_DIR"
if [[ "$DOCKER_SELINUX" == "1" ]]; then
    log "SELinux: the shared :z mount option labels $QUARANTINE_DIR container_file_t (no MCS) on start (C0.6)"
else
    log "SELinux labels are not managed by Docker on this host (C2 pending; see SELinux warning above)"
fi
log "quarantine: $(stat -c '%U:%G %a' "$QUARANTINE_DIR") $QUARANTINE_DIR"

# --------------------------------------------------------------------- tests
section "SERVER TESTS"
# Tests run on an exact export of the release tree (no secrets, no .env), mounted
# read-only with a private SELinux label; the project directory is not relabelled.
TEST_TREE="$(mktemp -d /var/tmp/aegis-v14-6b2-tests.XXXXXX)"
git archive "$RELEASE" | tar -x -C "$TEST_TREE"
chmod -R a+rX "$TEST_TREE"
bash "$TEST_TREE/scripts/run_v14_server_tests.sh" "$EXPECTED_API_IMAGE" "$TEST_TREE"
rm -rf "$TEST_TREE"

# ---------------------------------------------------------------- migrations
section "MIGRATIONS 0014"
# Sequential and idempotent: the registry is re-read before every file, a
# registered version is skipped, and each file must register itself before the
# next one starts. Each file is one transaction (BEGIN ... COMMIT). 0014 changes no
# table, row or function body: it creates aegis_function_owner, grants it the minimal
# column/table privileges and moves the owner of the 10 SECURITY DEFINER functions.
for entry in "${V14_6B_MIGRATIONS[@]}"; do
    version="${entry%%:*}"
    file="${entry#*:}"
    if registered "$version"; then
        log "migration $version already registered: skipped"
        continue
    fi
    [[ -f "$PROJECT_DIR/migrations/$file" ]] || fail "migration file missing: $file"
    MIGRATIONS_STARTED=1
    log "applying $file sha256=$(sha256sum "$PROJECT_DIR/migrations/$file" | awk '{print $1}')"
    docker exec -i aegis-postgres sh -c \
        'psql -q -X -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
        < "$PROJECT_DIR/migrations/$file" >/dev/null
    APPLIED_MIGRATIONS+=("$version")
    registered "$version" || fail "migration $version is not registered after apply"
    log "migration $version registered"
done
REGISTERED="$(psql_scalar "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")"
log "registered migrations: $REGISTERED"

section "DATA CHECKS"
APPROVED_AFTER="$(psql_scalar "$APPROVED_SNAPSHOT_SQL")"
if [[ "$APPROVED_AFTER" != "$APPROVED_BEFORE" ]]; then
    diff <(printf '%s\n' "$APPROVED_BEFORE" | cut -d'|' -f1-3) \
         <(printf '%s\n' "$APPROVED_AFTER" | cut -d'|' -f1-3) >&2 || true
    fail "approved external dataset versions changed during the migration"
fi
MAPPINGS_AFTER="$(psql_scalar "$MAPPING_SNAPSHOT_SQL")"
if [[ "$MAPPINGS_AFTER" != "$MAPPINGS_BEFORE" ]]; then
    diff <(printf '%s\n' "$MAPPINGS_BEFORE" | cut -d'|' -f1-3) \
         <(printf '%s\n' "$MAPPINGS_AFTER" | cut -d'|' -f1-3) >&2 || true
    fail "approved feature mappings changed during the migration"
fi
log "PASS: $APPROVED_COUNT approved versions and $MAPPING_COUNT approved mappings unchanged"
docker exec -i aegis-postgres sh -c \
    'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v min_approved="$1" -v score_target="$2"' \
    sh "$APPROVED_COUNT" "$SCORE_TARGET" < "$PROJECT_DIR/scripts/v14_6a_release_checks.sql"
docker exec -i aegis-postgres sh -c \
    'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v min_approved="$1" -v worker_login=0 -v expect_prep_jobs="$2"' \
    sh "$APPROVED_COUNT" "$PREP_JOBS_BEFORE" < "$PROJECT_DIR/scripts/v14_6b_release_checks.sql"
docker exec -i aegis-postgres sh -c \
    'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v worker_login=0' \
    < "$PROJECT_DIR/scripts/v14_6b1_security_checks.sql"
docker exec -i aegis-postgres sh -c \
    'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -v worker_login=0 -v expect_prep_jobs="$1"' \
    sh "$PREP_JOBS_BEFORE" < "$PROJECT_DIR/scripts/v14_6b2_security_checks.sql"

section "0.16.1 ON THE 0014 SCHEMA"
# The baseline API (0.16.1, not yet replaced) now runs on the 0014 schema: it must stay
# healthy and ready, and the SECURITY DEFINER functions must execute under the new owner.
# The probe calls them as aegis_app and aegis_worker inside one transaction that is rolled
# back; with 0 prepare jobs nothing is claimed, changed or audited.
[[ "$(health_of aegis-api)" == "healthy" ]] || fail "the 0.16.1 API is not healthy on the 0014 schema"
curl -fsS --max-time 10 -o /dev/null "http://${API_BIND}/api/v1/health/ready" || fail "the 0.16.1 API is not ready on the 0014 schema"
RUNNING_VERSION="$(curl -fsS --max-time 5 "http://${API_BIND}/api/v1/version" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
[[ "$RUNNING_VERSION" == "$BASELINE_API_VERSION" || "$RUNNING_VERSION" == "$EXPECTED_API_VERSION" ]] \
    || fail "unexpected running API version $RUNNING_VERSION"
docker exec -i aegis-postgres sh -c \
    'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
/* q:definer_probe */
BEGIN;
SET LOCAL ROLE aegis_app;
DO $$
BEGIN
    IF ml_prep_job_reap() <> 0 THEN RAISE EXCEPTION 'probe: reap changed a job'; END IF;
    BEGIN
        PERFORM ml_prep_job_cancel(gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), 'install-v14-6b2-probe');
        RAISE EXCEPTION 'probe: cancel accepted an unknown actor';
    EXCEPTION WHEN insufficient_privilege THEN
        -- Refused by the body after reading app_user/user_role as the owner; a missing
        -- EXECUTE or table privilege raises the same SQLSTATE with another message.
        IF SQLERRM NOT LIKE 'cancelling requires an active administrator%' THEN RAISE; END IF;
    END;
END $$;
RESET ROLE;
SET LOCAL ROLE aegis_worker;
DO $$
BEGIN
    IF ml_prep_job_input(gen_random_uuid(), gen_random_uuid()) IS NOT NULL THEN RAISE EXCEPTION 'probe: input'; END IF;
    IF ml_prep_job_heartbeat(gen_random_uuid(), gen_random_uuid(), 60) THEN RAISE EXCEPTION 'probe: heartbeat'; END IF;
END $$;
ROLLBACK;
SQL
log "PASS: 0.16.1 API healthy and ready on 0014; SECURITY DEFINER probe as aegis_app/aegis_worker (rolled back)"

# -------------------------------------------------------------------- deploy
section "DEPLOY API"
DEPLOY_STARTED=1
compose up -d --no-build --force-recreate --no-deps api
wait_healthy aegis-api 40 || fail "V14.6b.2 API did not become healthy"
DEPLOYED_VERSION="$(curl -fsS --max-time 5 "http://${API_BIND}/api/v1/version" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
[[ "$DEPLOYED_VERSION" == "$EXPECTED_API_VERSION" ]] || fail "unexpected API version $DEPLOYED_VERSION"
log "API version: $DEPLOYED_VERSION"

echo "--- published OpenAPI unchanged ---"
OPENAPI_AFTER="$(curl -fsS --max-time 10 "http://${API_BIND}/api/openapi.json" | python3 -c 'import json,sys,hashlib; print(hashlib.sha256(json.dumps(json.load(sys.stdin), sort_keys=True).encode()).hexdigest())')"
[[ "$OPENAPI_AFTER" == "$OPENAPI_BEFORE" ]] || fail "published OpenAPI changed ($OPENAPI_BEFORE -> $OPENAPI_AFTER)"
log "PASS: OpenAPI identical to the 0.16.1 one ($OPENAPI_AFTER)"
[[ "$(docker inspect aegis-frontend --format '{{.Id}}')" == "$FRONTEND_CONTAINER_ID" ]] \
    || fail "the frontend container was recreated"
wait_healthy aegis-frontend 10 || fail "frontend is not healthy"
log "PASS: frontend container unchanged and healthy"

# ------------------------------------------------------------ runtime checks
section "RUNTIME CHECKS"
docker exec -i aegis-api python - <<'PY'
import json
import os
from pathlib import Path
import urllib.request
from uuid import uuid4

from aegis_nexus.main import app
from aegis_nexus.ml_prep_jobs import enqueue_prep_job
from aegis_nexus.problem import ProblemException
from aegis_nexus.routers.ml import ml_capabilities
from aegis_nexus.settings import get_settings

with urllib.request.urlopen("http://127.0.0.1:8000/api/v1/version", timeout=5) as response:
    headers = response.headers
    version = json.load(response)["version"]
assert version == "0.16.2-working", version
for name in ("Content-Security-Policy", "Permissions-Policy", "X-Content-Type-Options",
             "X-Frame-Options", "Referrer-Policy", "X-Correlation-ID", "Cache-Control"):
    assert headers.get(name), name
paths = app.openapi()["paths"]
external = sorted(p for p in paths if p.startswith("/api/v1/ml/external-training/"))
assert external == sorted((
    "/api/v1/ml/external-training/dataset-versions/{version_id}/training-eligibility",
    "/api/v1/ml/external-training/dataset-versions/{version_id}/mappings",
    "/api/v1/ml/external-training/mappings/{mapping_id}",
    "/api/v1/ml/external-training/mappings/{mapping_id}/submission",
    "/api/v1/ml/external-training/mappings/{mapping_id}/decisions",
    "/api/v1/ml/external-training/dataset-versions/{version_id}/preparations",
    "/api/v1/ml/external-training/preparations/{job_id}",
    "/api/v1/ml/external-training/preparations/{job_id}/cancel",
)), "unexpected external-training endpoints (training must not be exposed)"
for path in ("/api/v1/ml/external-datasets/versions/{version_id}/reprofiling-jobs", "/api/v1/ml/models/train",
             "/api/v1/risks"):
    assert path in paths, path
capabilities = ml_capabilities(None)
assert capabilities["synthetic_only"] is True and capabilities["cloud_services"] is False, "ML guard"
assert capabilities["approved_external"] == {
    "eligibility": True, "mapping": True, "worker": False, "training": False, "inference": False,
    "publication": False,
}, "approved_external capabilities"
settings = get_settings()
assert settings.ml_worker_enabled is False and settings.ml_worker_ready is False, "worker flag must be off (before C4)"
assert settings.ml_split_key_file is None, "the API must not be configured with the split key"
assert not Path("/run/secrets/ml_split_key").exists(), "the split key secret is mounted into the API"
try:
    enqueue_prep_job(None, None, settings, version_id=uuid4(), mapping_id=uuid4(), correlation_id="install-v14-6b2")
except ProblemException as refused:
    assert refused.status == 403 and refused.code == "ml.worker.disabled", (refused.status, refused.code)
else:
    raise AssertionError("enqueue was not refused with the worker flag off")
key = settings.ml_fingerprint_key()
assert key is not None and len(key) >= 32, "fingerprint key unavailable"
root = settings.ml_dataset_quarantine_root
probe = root / f".install-probe-{os.getpid()}"
probe.write_bytes(b"probe")
probe.unlink()
assert (root.stat().st_mode & 0o077) == 0, "quarantine directory is group/world accessible"
print({"version": version, "external_training_paths": len(external), "worker": "disabled",
       "enqueue": "403 ml.worker.disabled", "split_key_in_api": False, "fingerprint_key": "present",
       "quarantine_writable": True, "status": "PASS"})
PY

echo "--- worker stays absent ---"
[[ -z "$(docker ps -a --filter "name=^${WORKER_CONTAINER}\$" --format '{{.Names}}')" ]] \
    || fail "a $WORKER_CONTAINER container exists after the hotfix"
[[ "$(psql_scalar "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'aegis_worker'")" == "f" ]] \
    || fail "aegis_worker must be NOLOGIN after the hotfix"
log "PASS: no $WORKER_CONTAINER container, aegis_worker NOLOGIN"

echo "--- frontend headers ---"
FRONT_HEADERS="$(curl -fsS -o /dev/null -D - --max-time 5 "http://${FRONTEND_BIND}/")"
PROXY_HEADERS="$(curl -fsS -o /dev/null -D - --max-time 5 "http://${FRONTEND_BIND}/api/v1/version")"
for name in Content-Security-Policy X-Content-Type-Options X-Frame-Options Referrer-Policy Permissions-Policy; do
    [[ "$(grep -ci "^${name}:" <<<"$FRONT_HEADERS")" == "1" ]] || fail "frontend: $name missing or duplicated"
    [[ "$(grep -ci "^${name}:" <<<"$PROXY_HEADERS")" == "1" ]] || fail "API via proxy: $name missing or duplicated"
done
grep -qi '^Cache-Control: no-store' <<<"$PROXY_HEADERS" || fail "API via proxy lost Cache-Control: no-store"
PROXIED_VERSION="$(curl -fsS --max-time 5 "http://${FRONTEND_BIND}/api/v1/version" | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
[[ "$PROXIED_VERSION" == "$EXPECTED_API_VERSION" ]] || fail "frontend proxies API $PROXIED_VERSION"
if grep -qiE '^Server: .*[0-9]' <<<"$FRONT_HEADERS"; then fail "frontend discloses the server version"; fi
log "PASS: frontend and proxied API security headers"

echo "--- frontend bundle ---"
INDEX_HTML="$(curl -fsS --max-time 10 "http://${FRONTEND_BIND}/")"
BUNDLE_FOUND=0
for asset in $(grep -oE 'src="/assets/[^"]+\.js"' <<<"$INDEX_HTML" | cut -d'"' -f2 || true); do
    BUNDLE="$(curl -fsS --max-time 60 "http://${FRONTEND_BIND}${asset}")"
    [[ "$BUNDLE" == *"/training-eligibility"* && "$BUNDLE" == *"/preparations"* ]] && BUNDLE_FOUND=1
done
[[ "$BUNDLE_FOUND" == "1" ]] || fail "frontend bundle lacks the V14.6b client (Feature Mapping, preparations)"
log "PASS: frontend bundle contains the Feature Mapping and preparation client"

echo "--- container hardening ---"
for container in aegis-api aegis-frontend; do
    [[ "$(docker inspect "$container" --format '{{.HostConfig.ReadonlyRootfs}}')" == "true" ]] \
        || fail "$container root filesystem is writable"
    docker inspect "$container" --format '{{json .HostConfig.SecurityOpt}}' | grep -q 'no-new-privileges' \
        || fail "$container lacks no-new-privileges"
    docker inspect "$container" --format '{{json .HostConfig.CapDrop}}' | grep -q 'ALL' \
        || fail "$container does not drop all capabilities"
    [[ "$(docker inspect "$container" --format '{{.HostConfig.Privileged}}')" == "false" ]] \
        || fail "$container is privileged"
    (( $(docker inspect "$container" --format '{{.HostConfig.Memory}}') > 0 )) \
        || fail "$container has no memory limit"
    user_value="$(docker inspect "$container" --format '{{.Config.User}}')"
    [[ -n "$user_value" && "$user_value" != "0" && "${user_value%%:*}" != "root" ]] \
        || fail "$container runs as root"
done
if [[ "$DOCKER_SELINUX" == "1" ]]; then
    QUARANTINE_LABEL="$(ls -Zd "$QUARANTINE_DIR" | awk '{print $1}')"
    API_PROCESS_LABEL="$(docker inspect aegis-api --format '{{.ProcessLabel}}')"
    [[ "$QUARANTINE_LABEL" == *:container_file_t:* ]] \
        || fail "quarantine directory is not labelled container_file_t ($QUARANTINE_LABEL)"
    [[ "$API_PROCESS_LABEL" == *:container_t:* ]] \
        || fail "aegis-api does not run with the container_t SELinux type ($API_PROCESS_LABEL)"
    log "SELinux label: $QUARANTINE_LABEL, API process: $API_PROCESS_LABEL"
elif [[ "$HOST_SELINUX" == "1" ]]; then
    log "WARNING: SELinux label check skipped: Docker does not apply SELinux labels on this host (C2 pending)"
fi
log "PASS: container hardening"

# ---------------------------------------------------------- restore verify
section "RESTORE VERIFICATION"
bash "$PROJECT_DIR/scripts/aegis_restore_verify.sh" "$DB_BACKUP"
ACL_BACKUP_POST="$BACKUP_ROOT/postgres/aegis_nexus_${STAMP}_post_v14_6b2_owner_acl.dump"
pg_dump_owner_acl "$ACL_BACKUP_POST"
bash "$PROJECT_DIR/scripts/v14_6b2_restore_verify.sh" "$ACL_BACKUP_POST" "$PREP_JOBS_BEFORE"

trap - ERR INT TERM
section "INSTALLATION COMPLETE"
compose ps api frontend postgres
log "Release commit:   $(git rev-parse HEAD) (detached, clean)"
log "Baseline commit:  $BASELINE"
log "Migrations applied in this run: ${APPLIED_MIGRATIONS[*]:-none}"
log "Security: 10 SECURITY DEFINER functions owned by $FUNCTION_OWNER (NOLOGIN, not superuser); search_path pg_catalog, public, pg_temp; no TEMP/CREATE"
log "Unchanged: $MIGRATION_USER (superuser, migration/backup account)"
log "OpenAPI: unchanged ($OPENAPI_AFTER); frontend: $EXPECTED_FRONTEND_IMAGE, container not recreated"
log "Approved versions (unchanged): $APPROVED_COUNT, snapshot $SNAPSHOT_FILE"
log "Approved mappings (unchanged): $MAPPING_COUNT, snapshot $MAPPING_SNAPSHOT_FILE"
log "Prepare worker: disabled (flag false, aegis_worker NOLOGIN, no $WORKER_CONTAINER)"
log "Database backup (verified): $DB_BACKUP"
log "Owner/ACL dumps:  $ACL_BACKUP_PRE (before 0014), $ACL_BACKUP_POST (after 0014, restore-verified)"
log "Source backup:    $SOURCE_BACKUP"
log "Rollback image:   $API_ROLLBACK_REF"
log "Next (README_RELEASE_V14_6B2.md): AEGIS_SMOKE_USER=<user> AEGIS_SMOKE_EXPECT_APPROVED=$APPROVED_COUNT \\"
log "  AEGIS_SMOKE_EXPECT_VERSION_IDS=${APPROVED_IDS:-<none>} bash $PROJECT_DIR/scripts/run_v14_6a_release_smoke.sh"
log "Then: bash $PROJECT_DIR/scripts/v14_6b_worker_activate.sh --check   (read-only; expects state 'disabled')"
