#!/usr/bin/env bash
set -Eeuo pipefail

PACKAGE_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
COMPOSE_FILES=(-f compose.yaml -f compose.backend.yaml)
OVERLAY_APPLIED=0
DEPLOY_STARTED=0
SOURCE_BACKUP=""
DB_BACKUP=""

rollback() {
    local exit_code="${1:-$?}"
    trap - ERR
    set +e
    echo "ERROR: V13 installation failed (exit code ${exit_code})." >&2
    if [[ "$OVERLAY_APPLIED" == "1" && -n "$SOURCE_BACKUP" && -f "$SOURCE_BACKUP" ]]; then
        local failed_dir="/var/backups/aegis-nexus/releases/failed_v13_$(date +%Y%m%d_%H%M%S)"
        install -d -m 0700 "$failed_dir"
        for item in \
            backend frontend scripts migrations compose.backend.yaml \
            CHANGELOG_V13.md README_RELEASE_V13.md V13_IMPLEMENTATION_NOTES.md
        do
            [[ ! -e "$PROJECT_DIR/$item" ]] \
                || /usr/bin/mv -f "$PROJECT_DIR/$item" "$failed_dir/"
        done
        tar -xzf "$SOURCE_BACKUP" -C "$PROJECT_DIR"
        if [[ "$DEPLOY_STARTED" == "1" ]]; then
            (cd "$PROJECT_DIR" && docker compose "${COMPOSE_FILES[@]}" \
                up -d --force-recreate --no-deps api frontend)
        fi
        echo "Runtime rollback attempted from $SOURCE_BACKUP" >&2
        echo "Failed V13 overlay saved at $failed_dir" >&2
    else
        echo "The running V12/frontend 0.3.0 containers were not replaced." >&2
    fi
    exit "$exit_code"
}

fail() {
    echo "ERROR: $*" >&2
    rollback 1
}

trap 'rollback $?' ERR

[[ "$(id -u)" == "0" ]] || fail "run installer as root"
[[ -d "$PROJECT_DIR/.git" ]] || fail "Git repository not found at $PROJECT_DIR"
[[ -f "$PROJECT_DIR/compose.yaml" ]] || fail "compose.yaml not found"
[[ -f "$PACKAGE_DIR/SHA256SUMS" ]] || fail "SHA256SUMS not found"

echo "=== PACKAGE VERIFICATION ==="
(cd "$PACKAGE_DIR" && sha256sum -c SHA256SUMS)

echo "=== BASELINE VERIFICATION ==="
cd "$PROJECT_DIR"
CURRENT_COMMIT="$(git rev-parse HEAD)"
BASE_COMMIT="$(git rev-parse 'frontend-v0.3.0-tz2-openapi-0.12.0^{commit}')"
[[ "$CURRENT_COMMIT" == "$BASE_COMMIT" ]] \
    || fail "HEAD must be frontend-v0.3.0-tz2-openapi-0.12.0"
[[ -z "$(git status --porcelain)" ]] || fail "Git worktree must be clean"
docker inspect aegis-api --format '{{.State.Health.Status}}' | grep -qx healthy \
    || fail "API is not healthy"
docker inspect aegis-frontend --format '{{.State.Health.Status}}' | grep -qx healthy \
    || fail "frontend is not healthy"
docker inspect aegis-postgres --format '{{.State.Health.Status}}' | grep -qx healthy \
    || fail "PostgreSQL is not healthy"

echo "=== PRE-INSTALL BACKUPS ==="
BACKUP_OUTPUT="$(AEGIS_PROJECT_DIR="$PROJECT_DIR" bash "$PACKAGE_DIR/scripts/aegis_backup.sh")"
echo "$BACKUP_OUTPUT"
DB_BACKUP="$(awk -F= '/^DB_BACKUP=/{print $2}' <<<"$BACKUP_OUTPUT")"
[[ -n "$DB_BACKUP" && -f "$DB_BACKUP" ]] || fail "database backup path was not returned"

install -d -m 0700 /var/backups/aegis-nexus/releases
SOURCE_BACKUP="/var/backups/aegis-nexus/releases/pre_v13_$(date +%Y%m%d_%H%M%S).tar.gz"
tar -czf "$SOURCE_BACKUP" -C "$PROJECT_DIR" \
    backend frontend scripts migrations compose.backend.yaml \
    CHANGELOG_V11_1.md README_INTEGRATION_V11_1.md V11_1_IMPLEMENTATION_NOTES.md
chmod 0600 "$SOURCE_BACKUP"
sha256sum "$SOURCE_BACKUP"

echo "=== APPLY V13 OVERLAY ==="
/usr/bin/cp -a --force "$PACKAGE_DIR/backend/." "$PROJECT_DIR/backend/"
/usr/bin/rm -rf "$PROJECT_DIR/frontend"
/usr/bin/cp -a --force "$PACKAGE_DIR/frontend/." "$PROJECT_DIR/frontend/"
/usr/bin/cp -a --force "$PACKAGE_DIR/scripts/." "$PROJECT_DIR/scripts/"
/usr/bin/cp -a --force "$PACKAGE_DIR/migrations/." "$PROJECT_DIR/migrations/"
/usr/bin/cp -a --force "$PACKAGE_DIR/compose.backend.yaml" "$PROJECT_DIR/compose.backend.yaml"
/usr/bin/cp -a --force "$PACKAGE_DIR/CHANGELOG_V13.md" "$PROJECT_DIR/CHANGELOG_V13.md"
/usr/bin/cp -a --force "$PACKAGE_DIR/README_RELEASE_V13.md" "$PROJECT_DIR/README_RELEASE_V13.md"
/usr/bin/cp -a --force "$PACKAGE_DIR/V13_IMPLEMENTATION_NOTES.md" "$PROJECT_DIR/V13_IMPLEMENTATION_NOTES.md"
chmod 0755 \
    "$PROJECT_DIR/scripts/aegis_backup.sh" \
    "$PROJECT_DIR/scripts/aegis_restore_verify.sh" \
    "$PROJECT_DIR/scripts/run_v13_risk_response_smoke.sh"
OVERLAY_APPLIED=1

docker compose "${COMPOSE_FILES[@]}" config --quiet

echo "=== BUILD AND TEST V13 ==="
docker compose "${COMPOSE_FILES[@]}" build api frontend
docker image inspect aegis-nexus-api:0.13.0-working \
    --format 'API={{.Id}} Size={{.Size}} User={{.Config.User}}'
docker image inspect aegis-nexus-frontend:0.3.1-risk \
    --format 'Frontend={{.Id}} Size={{.Size}} User={{.Config.User}}'

docker run --rm \
    --network bridge \
    --read-only \
    --tmpfs /tmp:size=128m,mode=1777 \
    --cap-drop ALL \
    --security-opt no-new-privileges:true \
    --volume "$PROJECT_DIR/backend/tests:/tests:ro,Z" \
    --entrypoint sh \
    aegis-nexus-api:0.13.0-working \
    -c '
      python -m pip install --disable-pip-version-check --no-cache-dir \
        --target /tmp/testdeps httpx2==2.16.0 pytest==9.2.0 \
        >/tmp/test-install.log &&
      PYTHONPATH=/tmp/testdeps:/app/src \
        python -m pytest -q -p no:cacheprovider /tests
    '

echo "=== APPLY RISK AND RESPONSE MIGRATIONS ==="
for migration in \
    0003_risk_response.sql \
    0004_migration_registry_repair.sql
do
    docker exec -i aegis-postgres sh -c \
        'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB"' \
        < "$PROJECT_DIR/migrations/$migration"
done

echo "=== DEPLOY V13 ==="
DEPLOY_STARTED=1
docker compose "${COMPOSE_FILES[@]}" up -d --force-recreate --no-deps api

API_HEALTH="starting"
for attempt in {1..30}; do
    API_HEALTH="$(docker inspect aegis-api --format '{{.State.Health.Status}}')"
    echo "API health ${attempt}: ${API_HEALTH}"
    [[ "$API_HEALTH" == "healthy" ]] && break
    [[ "$API_HEALTH" == "unhealthy" ]] && break
    sleep 2
done
[[ "$API_HEALTH" == "healthy" ]] || fail "V13 API did not become healthy"

docker compose "${COMPOSE_FILES[@]}" up -d --force-recreate --no-deps frontend
FRONTEND_HEALTH="starting"
for attempt in {1..20}; do
    FRONTEND_HEALTH="$(docker inspect aegis-frontend --format '{{.State.Health.Status}}')"
    echo "Frontend health ${attempt}: ${FRONTEND_HEALTH}"
    [[ "$FRONTEND_HEALTH" == "healthy" ]] && break
    [[ "$FRONTEND_HEALTH" == "unhealthy" ]] && break
    sleep 2
done
[[ "$FRONTEND_HEALTH" == "healthy" ]] || fail "V13 frontend did not become healthy"

echo "=== RUNTIME AND HARDENING CHECK ==="
docker exec -i aegis-api python <<'PY'
import json
import urllib.request

from aegis_nexus.main import app

base = "http://127.0.0.1:8000"
with urllib.request.urlopen(base + "/api/v1/version", timeout=5) as response:
    version = json.load(response)
    headers = response.headers
assert version["version"] == "0.13.0-working", version
for name in (
    "Content-Security-Policy",
    "Permissions-Policy",
    "X-Content-Type-Options",
    "X-Frame-Options",
    "Referrer-Policy",
    "X-Correlation-ID",
):
    assert headers.get(name), name
paths = app.openapi()["paths"]
for path in (
    "/api/v1/models",
    "/api/v1/scenarios",
    "/api/v1/parameter-sets",
    "/api/v1/control-sets",
    "/api/v1/simulation-runs",
    "/api/v1/ml/models/{model_id}/predictions",
    "/api/v1/risks",
    "/api/v1/risks/{risk_id}/assessments",
    "/api/v1/risks/{risk_id}/actions",
    "/api/v1/risk-dashboard",
):
    assert path in paths, path
print({"version": version["version"], "paths": len(paths), "security_headers": True, "status": "PASS"})
PY

for container in aegis-api aegis-frontend; do
    [[ "$(docker inspect "$container" --format '{{.HostConfig.ReadonlyRootfs}}')" == "true" ]] \
        || fail "$container root filesystem is writable"
    docker inspect "$container" --format '{{json .HostConfig.SecurityOpt}}' \
        | grep -q 'no-new-privileges' || fail "$container lacks no-new-privileges"
    docker inspect "$container" --format '{{json .HostConfig.CapDrop}}' \
        | grep -q 'ALL' || fail "$container does not drop all capabilities"
    USER_VALUE="$(docker inspect "$container" --format '{{.Config.User}}')"
    [[ -n "$USER_VALUE" && "$USER_VALUE" != "0" && "$USER_VALUE" != "root" ]] \
        || fail "$container runs as root"
done
echo "PASS: container hardening"

echo "=== RESTORE VERIFICATION ==="
bash "$PROJECT_DIR/scripts/aegis_restore_verify.sh" "$DB_BACKUP"

echo "=== INSTALLATION COMPLETE ==="
docker compose "${COMPOSE_FILES[@]}" ps api frontend postgres
git status --short
echo "Source backup: $SOURCE_BACKUP"
echo "Database backup verified: $DB_BACKUP"
echo "Run /opt/aegis-nexus/scripts/run_v13_risk_response_smoke.sh before commit."
echo "V13 is deployed but remains uncommitted and IN REVIEW."
