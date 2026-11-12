#!/usr/bin/env bash
set -Eeuo pipefail

# AEGIS NEXUS V14 installer (API 0.14.1-working, frontend 0.4.0-working).
#
# Git-based: no release archive. The server checkout at $AEGIS_PROJECT_DIR is
# moved from a verified baseline commit to a verified release commit that is
# merged into origin/main or, for V14 maintenance hotfixes (0.14.x), into
# origin/release/v14.x through a reviewed pull request. See README_RELEASE_V14.md.
#
#   cd /opt/aegis-nexus && git fetch --prune origin
#   git show <RELEASE_SHA>:install_v14.sh > /root/install_v14.sh
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       bash /root/install_v14.sh --preflight     # read-only checks
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       bash /root/install_v14.sh                 # install
#
# The script never prints passwords, keys, cookies or dataset content.

PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis-nexus}"
QUARANTINE_DIR="/var/lib/aegis-nexus/ml-quarantine"
API_BIND="${AEGIS_API_BIND:-192.168.1.192:8000}"
FRONTEND_BIND="${AEGIS_FRONTEND_BIND:-192.168.1.192:8080}"
RELEASE="${AEGIS_RELEASE_COMMIT:-}"
BASELINE="${AEGIS_BASELINE_COMMIT:-}"
EXPECTED_API_VERSION="0.14.1-working"
EXPECTED_API_IMAGE="aegis-nexus-api:0.14.1-working"
EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.4.0-working"
V14_MIGRATIONS=(
    "0005:0005_external_ml_dataset_foundation.sql"
    "0006:0006_external_dataset_validation_jobs.sql"
    "0007:0007_dataset_privacy_quality_provenance.sql"
    "0008:0008_external_dataset_approval.sql"
)
REQUIRED_EARLIER_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004)
COMPOSE_FILES=(-f compose.yaml -f compose.backend.yaml)
STAMP="$(date +%Y%m%d_%H%M%S)"
PREFLIGHT=0

CHECKED_OUT=0
MIGRATIONS_STARTED=0
DEPLOY_STARTED=0
DB_BACKUP=""
SOURCE_BACKUP=""
API_ROLLBACK_REF=""
FRONTEND_ROLLBACK_REF=""
API_BASELINE_IMAGE_REF=""
FRONTEND_BASELINE_IMAGE_REF=""
APPLIED_MIGRATIONS=()
TEST_TREE=""

log() { printf '%s\n' "$*"; }
section() { printf '\n=== %s ===\n' "$*"; }

compose() { (cd "$PROJECT_DIR" && docker compose "${COMPOSE_FILES[@]}" "$@"); }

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
    trap - ERR INT TERM
    set +e
    echo "ERROR: V14 installation failed (exit code ${exit_code})." >&2
    [[ -n "$TEST_TREE" && -d "$TEST_TREE" ]] && rm -rf "$TEST_TREE"
    if [[ "$CHECKED_OUT" == "1" ]]; then
        echo "Rolling back source checkout to baseline ${BASELINE}" >&2
        (cd "$PROJECT_DIR" && git checkout --quiet --force --detach "$BASELINE")
    fi
    if [[ "$DEPLOY_STARTED" == "1" ]]; then
        echo "Restoring baseline runtime images and containers" >&2
        [[ -n "$API_ROLLBACK_REF" ]] && docker tag "$API_ROLLBACK_REF" "$API_BASELINE_IMAGE_REF"
        [[ -n "$FRONTEND_ROLLBACK_REF" ]] && docker tag "$FRONTEND_ROLLBACK_REF" "$FRONTEND_BASELINE_IMAGE_REF"
        compose up -d --no-build --force-recreate --no-deps api
        wait_healthy aegis-api 40 || echo "WARNING: baseline API is not healthy after rollback" >&2
        compose up -d --no-build --force-recreate --no-deps frontend
        wait_healthy aegis-frontend 20 || echo "WARNING: baseline frontend is not healthy after rollback" >&2
    else
        echo "Running containers were not replaced." >&2
    fi
    if [[ "$MIGRATIONS_STARTED" == "1" ]]; then
        echo "Database migrations applied in this run: ${APPLIED_MIGRATIONS[*]:-none}" >&2
        echo "Migrations are forward-only and were NOT reverted. V13 runtime is compatible with" >&2
        echo "the additive 0005-0008 schema. Restore the database only if required, from:" >&2
        echo "  ${DB_BACKUP}" >&2
        echo "following README_RELEASE_V14.md (Rollback, database restore)." >&2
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
        *) fail "unknown argument: $argument" ;;
    esac
done

# ----------------------------------------------------------------- prechecks
section "PRECHECKS"
[[ "$(id -u)" == "0" ]] || fail "run the installer as root"
for tool in git docker curl sha256sum awk flock stat; do
    command -v "$tool" >/dev/null || fail "required tool is missing: $tool"
done
docker compose version >/dev/null || fail "docker compose plugin is required"
[[ -d "$PROJECT_DIR/.git" ]] || fail "Git repository not found at $PROJECT_DIR"
exec 9>/run/aegis-nexus-install.lock
flock -n 9 || fail "another AEGIS installation is running"

[[ "$RELEASE" =~ ^[0-9a-f]{40}$ ]] || fail "AEGIS_RELEASE_COMMIT must be a full 40-character commit SHA"
[[ "$BASELINE" =~ ^[0-9a-f]{40}$ ]] || fail "AEGIS_BASELINE_COMMIT must be a full 40-character commit SHA"

cd "$PROJECT_DIR"
git cat-file -e "${RELEASE}^{commit}" 2>/dev/null || fail "release commit is not present; run git fetch origin"
git rev-parse --verify --quiet origin/main >/dev/null || fail "origin/main is unknown; run git fetch origin"
RELEASE_BRANCH=""
for candidate in origin/main origin/release/v14.x; do
    if git rev-parse --verify --quiet "$candidate" >/dev/null \
        && git merge-base --is-ancestor "$RELEASE" "$candidate"; then
        RELEASE_BRANCH="$candidate"
        break
    fi
done
[[ -n "$RELEASE_BRANCH" ]] \
    || fail "release commit is not merged into origin/main or origin/release/v14.x (unreviewed code is not deployed)"

echo "--- release integrity ---"
SELF_PATH="$(readlink -f "${BASH_SOURCE[0]}")"
git show "${RELEASE}:install_v14.sh" | cmp -s - "$SELF_PATH" \
    || fail "this installer differs from install_v14.sh in the release commit"
log "installer sha256: $(sha256sum "$SELF_PATH" | awk '{print $1}') (matches release commit)"
log "release commit:   $RELEASE (reviewed on $RELEASE_BRANCH)"
log "release tree:     $(git rev-parse "${RELEASE}^{tree}")"
if [[ "${AEGIS_REQUIRE_SIGNED_COMMIT:-0}" == "1" ]]; then
    git verify-commit "$RELEASE" >/dev/null 2>&1 || fail "release commit signature is not valid"
    log "release signature: valid"
fi

echo "--- baseline ---"
HEAD_COMMIT="$(git rev-parse HEAD)"
[[ "$HEAD_COMMIT" == "$BASELINE" ]] \
    || fail "server HEAD ${HEAD_COMMIT} differs from AEGIS_BASELINE_COMMIT ${BASELINE}"
git merge-base --is-ancestor "$BASELINE" "$RELEASE" || fail "baseline is not an ancestor of the release"
# Clean means: nothing staged, no untracked files and no content changes. Some
# baseline blobs were committed with CRLF although .gitattributes requires LF;
# git status reports them as modified right after a fresh checkout. Differences
# that consist only of line endings are therefore tolerated (and listed).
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
for secret in postgres_admin_password app_db_password; do
    [[ -s "$PROJECT_DIR/secrets/$secret" ]] || fail "secret file secrets/$secret is missing"
done
compose config --quiet || fail "baseline compose configuration is invalid"

echo "--- runtime ---"
for container in aegis-postgres aegis-api aegis-frontend; do
    [[ "$(health_of "$container")" == "healthy" ]] || fail "$container is not healthy"
done
CURRENT_VERSION="$(curl -fsS --max-time 5 "http://${API_BIND}/api/v1/version" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
log "running API version: $CURRENT_VERSION"
API_BASELINE_IMAGE_REF="$(docker inspect aegis-api --format '{{.Config.Image}}')"
FRONTEND_BASELINE_IMAGE_REF="$(docker inspect aegis-frontend --format '{{.Config.Image}}')"
API_BASELINE_IMAGE_ID="$(docker inspect aegis-api --format '{{.Image}}')"
FRONTEND_BASELINE_IMAGE_ID="$(docker inspect aegis-frontend --format '{{.Image}}')"
log "running images: $API_BASELINE_IMAGE_REF / $FRONTEND_BASELINE_IMAGE_REF"

echo "--- migration registry ---"
psql_scalar() {
    docker exec aegis-postgres sh -c \
        'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$1"' sh "$1"
}
REGISTERED="$(psql_scalar "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")"
log "registered migrations: $REGISTERED"
for version in "${REQUIRED_EARLIER_MIGRATIONS[@]}"; do
    [[ ",$REGISTERED," == *",$version,"* ]] || fail "required earlier migration $version is not registered"
done
PENDING=()
for entry in "${V14_MIGRATIONS[@]}"; do
    version="${entry%%:*}"
    [[ ",$REGISTERED," == *",$version,"* ]] || PENDING+=("$entry")
done
log "pending V14 migrations: ${PENDING[*]:-none}"

echo "--- disk ---"
DOCKER_ROOT="$(docker info --format '{{.DockerRootDir}}')"
BACKUP_PARENT="$BACKUP_ROOT"
while [[ ! -d "$BACKUP_PARENT" ]]; do BACKUP_PARENT="$(dirname "$BACKUP_PARENT")"; done
for path in "$BACKUP_PARENT" "$DOCKER_ROOT"; do
    free_kb="$(df -Pk "$path" | awk 'NR==2 {print $4}')"
    (( free_kb > 2 * 1024 * 1024 )) || fail "less than 2 GiB free on $path"
done
log "disk space: OK ($BACKUP_PARENT, $DOCKER_ROOT)"

echo "--- SELinux ---"
HOST_SELINUX=0
DOCKER_SELINUX=0
if command -v selinuxenabled >/dev/null && selinuxenabled; then HOST_SELINUX=1; fi
DOCKER_SECURITY_OPTIONS="$(docker info --format '{{json .SecurityOptions}}')"
if [[ "$DOCKER_SECURITY_OPTIONS" == *name=selinux* ]]; then DOCKER_SELINUX=1; fi
if [[ "$HOST_SELINUX" == "1" && "$DOCKER_SELINUX" == "1" ]]; then
    log "SELinux: host enabled, Docker daemon enforces container labels (:Z applies)"
elif [[ "$HOST_SELINUX" == "1" ]]; then
    log "WARNING: SELinux is enabled on the host, but the Docker daemon runs without SELinux support"
    log "WARNING: (no \"selinux-enabled\": true in /etc/docker/daemon.json). :Z/:z mount labels are not applied"
    log "WARNING: and containers are not confined by SELinux. See README_RELEASE_V14.md, SELinux."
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

# ------------------------------------------------------------------- backups
section "BACKUPS"
BACKUP_OUTPUT="$(AEGIS_PROJECT_DIR="$PROJECT_DIR" AEGIS_BACKUP_ROOT="$BACKUP_ROOT" \
    bash "$PROJECT_DIR/scripts/aegis_backup.sh")"
printf '%s\n' "$BACKUP_OUTPUT"
DB_BACKUP="$(awk -F= '/^DB_BACKUP=/{print $2}' <<<"$BACKUP_OUTPUT")"
[[ -n "$DB_BACKUP" && -s "$DB_BACKUP" ]] || fail "database backup path was not returned"

install -d -m 0700 "$BACKUP_ROOT/releases"
SOURCE_BACKUP="$BACKUP_ROOT/releases/pre_v14_${STAMP}_${BASELINE:0:12}.tar.gz"
git archive --format=tar.gz --output="$SOURCE_BACKUP" "$BASELINE"
chmod 0600 "$SOURCE_BACKUP"
log "source backup: $SOURCE_BACKUP sha256=$(sha256sum "$SOURCE_BACKUP" | awk '{print $1}')"

API_ROLLBACK_REF="aegis-nexus-api:rollback-pre-v14-${STAMP}"
FRONTEND_ROLLBACK_REF="aegis-nexus-frontend:rollback-pre-v14-${STAMP}"
docker tag "$API_BASELINE_IMAGE_ID" "$API_ROLLBACK_REF"
docker tag "$FRONTEND_BASELINE_IMAGE_ID" "$FRONTEND_ROLLBACK_REF"
log "runtime rollback images: $API_ROLLBACK_REF, $FRONTEND_ROLLBACK_REF"

# ------------------------------------------------------------------ checkout
section "CHECKOUT RELEASE"
# -f is safe here: the precheck proved that only line endings differ.
git checkout --quiet --force --detach "$RELEASE"
CHECKED_OUT=1
log "HEAD: $(git rev-parse HEAD)"

# ------------------------------------------------------------------- secrets
section "SECRETS"
KEY_FILE="$PROJECT_DIR/secrets/ml_fingerprint_key"
REFERENCE_SECRET="$PROJECT_DIR/secrets/app_db_password"
if [[ ! -e "$KEY_FILE" ]]; then
    # 48 random bytes, base64 (64 characters). Never printed.
    (umask 077 && head -c 48 /dev/urandom | base64 | tr -d '\n' > "$KEY_FILE")
    chown "$API_RUNTIME_USER" "$KEY_FILE"
    chmod 0400 "$KEY_FILE"
    if command -v selinuxenabled >/dev/null && selinuxenabled; then
        chcon --reference="$REFERENCE_SECRET" "$KEY_FILE"
    fi
    log "created secrets/ml_fingerprint_key (owner $API_RUNTIME_USER, mode 0400)"
else
    log "secrets/ml_fingerprint_key already exists (kept)"
fi
(( $(stat -c '%s' "$KEY_FILE") >= 32 )) || fail "secrets/ml_fingerprint_key must contain at least 32 bytes"
(( (8#$(stat -c '%a' "$KEY_FILE") & 8#022) == 0 )) || fail "secrets/ml_fingerprint_key must not be group/world-writable"
(( (8#$(stat -c '%a' "$KEY_FILE") & 8#004) == 0 )) || log "WARNING: secrets/ml_fingerprint_key is world-readable; prefer 0400"
compose config --quiet || fail "release compose configuration is invalid"

# --------------------------------------------------------------------- build
section "BUILD"
compose build --pull api frontend
[[ "$(compose config --images | grep -c -e "^${EXPECTED_API_IMAGE}$" -e "^${EXPECTED_FRONTEND_IMAGE}$")" == "2" ]] \
    || fail "compose image tags do not match the release"
API_USER="$(docker image inspect "$EXPECTED_API_IMAGE" --format '{{.Config.User}}')"
FRONTEND_USER="$(docker image inspect "$EXPECTED_FRONTEND_IMAGE" --format '{{.Config.User}}')"
log "api image user: $API_USER, frontend image user: $FRONTEND_USER"
[[ -n "$API_USER" && "$API_USER" != "0" && "${API_USER%%:*}" != "root" ]] || fail "API image runs as root"
[[ -n "$FRONTEND_USER" && "$FRONTEND_USER" != "0" && "${FRONTEND_USER%%:*}" != "root" ]] || fail "frontend image runs as root"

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
    log "SELinux: the :Z mount option relabels $QUARANTINE_DIR to a private container context on start"
else
    log "SELinux labels are not managed by Docker on this host (see SELinux warning above)"
fi
log "quarantine: $(stat -c '%U:%G %a' "$QUARANTINE_DIR") $QUARANTINE_DIR"

# --------------------------------------------------------------------- tests
section "SERVER TESTS"
# Tests run on an exact export of the release tree (no secrets, no .env), mounted
# read-only with a private SELinux label; the project directory is not relabelled.
TEST_TREE="$(mktemp -d /var/tmp/aegis-v14-tests.XXXXXX)"
git archive "$RELEASE" | tar -x -C "$TEST_TREE"
chmod -R a+rX "$TEST_TREE"
bash "$TEST_TREE/scripts/run_v14_server_tests.sh" "$EXPECTED_API_IMAGE" "$TEST_TREE"
rm -rf "$TEST_TREE"
log "frontend unit tests ran during the image build (npm run test)"

# ---------------------------------------------------------------- migrations
section "MIGRATIONS 0005-0008"
MIGRATIONS_STARTED=1
for entry in "${PENDING[@]}"; do
    version="${entry%%:*}"
    file="${entry#*:}"
    [[ -f "$PROJECT_DIR/migrations/$file" ]] || fail "migration file missing: $file"
    log "applying $file sha256=$(sha256sum "$PROJECT_DIR/migrations/$file" | awk '{print $1}')"
    docker exec -i aegis-postgres sh -c \
        'psql -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
        < "$PROJECT_DIR/migrations/$file" >/dev/null
    APPLIED_MIGRATIONS+=("$version")
done
REGISTERED="$(psql_scalar "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")"
for entry in "${V14_MIGRATIONS[@]}"; do
    version="${entry%%:*}"
    [[ ",$REGISTERED," == *",$version,"* ]] || fail "migration $version is not registered after apply"
done
log "registered migrations: $REGISTERED"

# -------------------------------------------------------------------- deploy
section "DEPLOY API"
DEPLOY_STARTED=1
compose up -d --no-build --force-recreate --no-deps api
wait_healthy aegis-api 40 || fail "V14 API did not become healthy"
DEPLOYED_VERSION="$(curl -fsS --max-time 5 "http://${API_BIND}/api/v1/version" \
    | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
[[ "$DEPLOYED_VERSION" == "$EXPECTED_API_VERSION" ]] || fail "unexpected API version $DEPLOYED_VERSION"
log "API version: $DEPLOYED_VERSION"

section "DEPLOY FRONTEND"
compose up -d --no-build --force-recreate --no-deps frontend
wait_healthy aegis-frontend 30 || fail "V14 frontend did not become healthy"

# ------------------------------------------------------------ runtime checks
section "RUNTIME CHECKS"
docker exec -i aegis-api python - <<'PY'
import json
import os
from pathlib import Path
import urllib.request

from aegis_nexus.main import app
from aegis_nexus.settings import get_settings

with urllib.request.urlopen("http://127.0.0.1:8000/api/v1/version", timeout=5) as response:
    headers = response.headers
    version = json.load(response)["version"]
assert version == "0.14.1-working", version
for name in ("Content-Security-Policy", "Permissions-Policy", "X-Content-Type-Options",
             "X-Frame-Options", "Referrer-Policy", "X-Correlation-ID", "Cache-Control"):
    assert headers.get(name), name
paths = app.openapi()["paths"]
for path in (
    "/api/v1/ml/external-datasets/uploads",
    "/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs",
    "/api/v1/ml/external-datasets/versions/{version_id}/provenance",
    "/api/v1/ml/external-datasets/versions/{version_id}/review-submission",
    "/api/v1/ml/external-datasets/versions/{version_id}/review-decisions",
    "/api/v1/risks",
):
    assert path in paths, path
settings = get_settings()
key = settings.ml_fingerprint_key()
assert key is not None and len(key) >= 32, "fingerprint key unavailable"
root = settings.ml_dataset_quarantine_root
probe = root / f".install-probe-{os.getpid()}"
probe.write_bytes(b"probe")
probe.unlink()
assert (root.stat().st_mode & 0o077) == 0, "quarantine directory is group/world accessible"
print({"version": version, "paths": len(paths), "security_headers": True,
       "fingerprint_key": "present", "quarantine_writable": True, "status": "PASS"})
PY

echo "--- frontend headers ---"
FRONT_HEADERS="$(curl -fsS -o /dev/null -D - --max-time 5 "http://${FRONTEND_BIND}/")"
PROXY_HEADERS="$(curl -fsS -o /dev/null -D - --max-time 5 "http://${FRONTEND_BIND}/api/v1/version")"
for name in Content-Security-Policy X-Content-Type-Options X-Frame-Options Referrer-Policy Permissions-Policy; do
    [[ "$(grep -ci "^${name}:" <<<"$FRONT_HEADERS")" == "1" ]] || fail "frontend: $name missing or duplicated"
    [[ "$(grep -ci "^${name}:" <<<"$PROXY_HEADERS")" == "1" ]] || fail "API via proxy: $name missing or duplicated"
done
grep -qi '^Cache-Control: no-store' <<<"$PROXY_HEADERS" || fail "API via proxy lost Cache-Control: no-store"
if grep -qiE '^Server: .*[0-9]' <<<"$FRONT_HEADERS"; then fail "frontend discloses the server version"; fi
log "PASS: frontend and proxied API security headers"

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
    # Docker enforces SELinux: the private :Z label and a confined process are required.
    QUARANTINE_LABEL="$(ls -Zd "$QUARANTINE_DIR" | awk '{print $1}')"
    API_PROCESS_LABEL="$(docker inspect aegis-api --format '{{.ProcessLabel}}')"
    [[ "$QUARANTINE_LABEL" == *:container_file_t:* ]] \
        || fail "quarantine directory is not labelled container_file_t ($QUARANTINE_LABEL)"
    [[ "$API_PROCESS_LABEL" == *:container_t:* ]] \
        || fail "aegis-api does not run with the container_t SELinux type ($API_PROCESS_LABEL)"
    log "SELinux label: $QUARANTINE_LABEL, API process: $API_PROCESS_LABEL"
elif [[ "$HOST_SELINUX" == "1" ]]; then
    log "WARNING: SELinux label check skipped: Docker does not apply SELinux labels on this host"
    log "WARNING: current label: $(ls -Zd "$QUARANTINE_DIR" | awk '{print $1}')"
fi
log "PASS: container hardening"

# ---------------------------------------------------------- restore verify
section "RESTORE VERIFICATION"
bash "$PROJECT_DIR/scripts/aegis_restore_verify.sh" "$DB_BACKUP"

trap - ERR INT TERM
section "INSTALLATION COMPLETE"
compose ps api frontend postgres
log "Release commit:   $(git rev-parse HEAD) (detached, clean)"
log "Baseline commit:  $BASELINE"
log "Migrations applied in this run: ${APPLIED_MIGRATIONS[*]:-none}"
log "Database backup (verified): $DB_BACKUP"
log "Source backup:    $SOURCE_BACKUP"
log "Rollback images:  $API_ROLLBACK_REF, $FRONTEND_ROLLBACK_REF"
log "Next: run $PROJECT_DIR/scripts/run_v14_external_dataset_smoke.sh"
