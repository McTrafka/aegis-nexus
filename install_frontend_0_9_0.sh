#!/usr/bin/env bash
set -Eeuo pipefail

# AEGIS NEXUS frontend 0.9.0-working installer: frontend 0.8.0-working -> 0.9.0-working
# (Workspace Infrastructure, PR #59: the digital infrastructure model as the main Рабочая панель
# screen; asset names instead of UUIDs in simulation results, PR #58). Frontend only: the API
# (0.16.2-working), the database, the migrations and the worker are not changed. The OpenAPI
# contract is unchanged (0.16.0-working).
# Installed baseline at the time of writing: 0bb4bc9f9e51a506084f7061fb83ab67ad3dae29
# (frontend 0.8.0-working, tag frontend-v0.8.0-workspace-stage3). Safety is decided by checks, not by that constant: the server HEAD
# must equal AEGIS_BASELINE_COMMIT, the baseline must be on the reviewed line (origin/main) and
# the release must be merged into origin/main and descend from the baseline.
# A re-run on 0.9.0-working is safe. Based on install_frontend_0_9_0.sh (left unchanged).
# See README_RELEASE_FRONTEND_0_9_0.md.
#
#   cd /opt/aegis-nexus && git fetch --prune origin
#   git show <RELEASE_SHA>:install_frontend_0_9_0.sh > /root/install_frontend_0_9_0.sh
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       bash /root/install_frontend_0_9_0.sh --preflight     # read-only checks
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       bash /root/install_frontend_0_9_0.sh --dry-run       # read-only checks + the exact plan
#   AEGIS_RELEASE_COMMIT=<RELEASE_SHA> AEGIS_BASELINE_COMMIT=<CURRENT_SHA> \
#       nohup setsid bash /root/install_frontend_0_9_0.sh > /root/install_frontend_0_9_0.log 2>&1 &
#
# Order: prechecks (read-only) -> backups (frontend rollback image tag, source archive of the
# baseline) -> checkout -> build the frontend image (the Dockerfile runs the frontend unit
# tests and the production build) -> deploy the frontend container only -> runtime checks
# (API container, version and OpenAPI unchanged; SPA routes, security headers, bundle,
# container hardening; worker still absent; the 0.8.0-working tag not moved). Any failure
# restores the baseline checkout, the frontend image tag and the frontend container. Nothing
# in the database is read beyond the migration registry and the worker role, and nothing is
# written.
#
# The script never prints passwords, keys, cookies or dataset content.

PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
BACKUP_ROOT="${AEGIS_BACKUP_ROOT:-/var/backups/aegis-nexus}"
LOCK_FILE="${AEGIS_INSTALL_LOCK:-/run/aegis-nexus-install.lock}"
API_BIND="${AEGIS_API_BIND:-192.168.1.192:8000}"
FRONTEND_BIND="${AEGIS_FRONTEND_BIND:-192.168.1.192:8080}"
RELEASE="${AEGIS_RELEASE_COMMIT:-}"
BASELINE="${AEGIS_BASELINE_COMMIT:-}"
EXPECTED_API_VERSION="0.16.2-working"
EXPECTED_API_IMAGE="aegis-nexus-api:0.16.2-working"
BASELINE_FRONTEND_IMAGE="aegis-nexus-frontend:0.8.0-working"
EXPECTED_FRONTEND_IMAGE="aegis-nexus-frontend:0.9.0-working"
# The OpenAPI document the frontend is built against; the API must publish exactly this one.
CONTRACT_FILE="frontend/contract/openapi-0.16.0-working.json"
EXPECTED_CONTRACT_VERSION="0.16.0-working"
WORKER_CONTAINER="aegis-ml-worker"
REQUIRED_MIGRATIONS=(0001 0002 0002-ml-foundation 0003-risk-response 0004 0005 0006 0007 0008 0009 0010 0011 0012 0013 0014)
BASELINE_BRANCHES=(origin/main)
# Files the release commit must contain (Workspace Stage 2, Stage 3 and Infrastructure included).
RELEASE_TREE=(frontend/Dockerfile frontend/nginx.conf frontend/package.json frontend/package-lock.json
    "$CONTRACT_FILE" frontend/src/pages/NewSimulationPage.tsx frontend/src/pages/SimulationRunPage.tsx
    frontend/src/pages/WorkspaceRisksPage.tsx frontend/src/pages/WorkspaceRiskPage.tsx frontend/src/lib/riskCard.ts
    frontend/src/pages/WorkspaceInfrastructurePage.tsx frontend/src/lib/infrastructureView.ts frontend/src/lib/runOutcome.ts
    compose.yaml compose.backend.yaml README_RELEASE_FRONTEND_0_9_0.md)
# Client routes served by the SPA (nginx try_files -> index.html); legacy addresses are
# redirected by the application itself, so the server must answer them with index.html too.
# /workspace/simulations/test-run-id and /workspace/risks/test-risk-id check only that the SPA
# is served for a dynamic address, not that such a run or risk exists in the API.
SPA_ROUTES=(/ /workspace /workspace/infrastructure /workspace/simulations/new /workspace/simulations/test-run-id /workspace/risks
    /workspace/risks/test-risk-id /console /console/infrastructure/models /console/simulation
    /console/simulation/runs /console/risks /console/settings /infrastructure /simulation/compare /risks /settings)
# ASCII markers of the 0.6.x bundle (string literals survive minification).
BUNDLE_MARKERS=("/workspace" "/console/simulation" "/console/risks/datasets" "/training-eligibility" "/preparations")
# 0.6.1 hotfix markers: the /health/ready contract (database "available"), the sidebar label
# "Сервер: доступен" (SERVER_TEXT ok -> "доступен") and the Settings version labels. The same
# lists are checked against the real production bundle in CI (frontend/e2e/release-bundle.spec.ts).
HOTFIX_MARKERS=('"available"' 'Сервер: ' 'ok:"доступен"' 'Контракт API backend' 'OpenAPI сборки frontend')
# 0.7.0 Workspace Stage 2 markers: the wizard and run routes and stable labels of the wizard
# and the run result page (checked against the real production bundle in CI as well).
STAGE2_MARKERS=('/workspace/simulations/new' '/workspace/simulations/' 'Новый запуск моделирования' 'Краткий вывод'
    'Сопоставимый запуск' 'Технические детали')
# 0.8.0 Workspace Stage 3 markers: the risk routes and stable labels of the risk list and the
# risk card. The next step is a template ("…: уровень риска ${level}."), so the prefix and the
# level label are checked separately; the hard-coded pre-fix text must be gone.
STAGE3_MARKERS=('/workspace/risks' '/workspace/risks/' 'Риски' 'Оценки и меры реагирования' 'Следующее действие'
    'До мер' 'После мер' 'Меры реагирования' 'Затронутые активы' 'Технические детали'
    'Открыть в Технической консоли' 'Назначить меры реагирования: уровень риска ' 'critical:"критический"')
# 0.9.0 markers: Workspace Infrastructure (route, navigation, the Overview action, the asset
# passport and the impact text, the link to the console import) and the readable asset names
# and states of simulation results (PR #58).
STAGE4_MARKERS=('/workspace/infrastructure' 'Цифровая модель и связи' 'Открыть цифровую модель' 'Паспорт актива'
    'Потенциально затрагиваемых активов' 'Загрузить инфраструктуру' 'Название актива недоступно'
    'recovering:"восстанавливается"' 'degraded:"работает с ограничениями"')
# Strings that must be absent: the false 0.6.0 warning, the Stage 3 next step before the wording fix and the pre-audit impact wording.
STALE_MARKERS=('Обновите frontend' 'уровень риска высокий.' 'При отказе пострадают ')
# API and frontend definitions only. No compose.worker.yaml.
COMPOSE_FILES=(-f compose.yaml -f compose.backend.yaml)
MIN_FREE_KB=$((5 * 1024 * 1024))
STAMP="$(date +%Y%m%d_%H%M%S)"
PREFLIGHT=0
DRY_RUN=0

CHECKED_OUT=0
BUILD_STARTED=0
DEPLOY_STARTED=0
SOURCE_BACKUP=""
FRONTEND_ROLLBACK_REF=""
FRONTEND_BASELINE_IMAGE_REF=""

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

# Image ID behind a tag ("absent" when the tag does not exist).
tag_id() { docker image inspect "$1" --format '{{.Id}}' 2>/dev/null || echo absent; }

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

api_version() {
    curl -fsS --max-time 5 "http://$1/api/v1/version" | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])'
}

# Canonical sha256 of a JSON document (keys sorted): the published OpenAPI and the contract
# file of the release are compared with the same function.
canonical_digest() {
    python3 -c 'import json,sys,hashlib; print(hashlib.sha256(json.dumps(json.load(sys.stdin), sort_keys=True).encode()).hexdigest())'
}

openapi_digest() {
    curl -fsS --max-time 10 "http://${API_BIND}/api/openapi.json" | canonical_digest
}

openapi_version() {
    curl -fsS --max-time 10 "http://${API_BIND}/api/openapi.json" \
        | python3 -c 'import json,sys; print(json.load(sys.stdin)["info"]["version"])'
}

# Is a marker in the JS bundle? esbuild may emit non-ASCII as \uXXXX escapes and either
# quote style, so the bundle is unescaped and quotes are normalised before the lookup.
bundle_has() {
    PYTHONUTF8=1 python3 -c '
import re, sys
text = sys.stdin.buffer.read().decode("utf-8", "replace")
text = re.sub(r"\\u([0-9a-fA-F]{4})", lambda m: chr(int(m.group(1), 16)), text).replace(chr(39), chr(34))
sys.exit(0 if sys.argv[1].replace(chr(39), chr(34)) in text else 1)' "$1" <<<"$BUNDLE"
}

rollback_runtime() {
    local exit_code="${1:-1}"
    # set -E propagates the ERR trap into command substitutions: roll back only
    # once, in the main shell (the failing subshell just reports its status).
    if (( BASH_SUBSHELL > 0 )); then exit "$exit_code"; fi
    trap - ERR INT TERM
    set +e
    echo "ERROR: frontend 0.9.0 installation failed (exit code ${exit_code})." >&2
    if [[ "$CHECKED_OUT" == "1" ]]; then
        echo "Rolling back source checkout to baseline ${BASELINE}" >&2
        (cd "$PROJECT_DIR" && git checkout --quiet --force --detach "$BASELINE")
    fi
    if [[ "$BUILD_STARTED" == "1" ]]; then
        # Point the baseline tag at the image that ran before the install (the rollback tag).
        # On the first upgrade that is the ID the 0.8.0-working tag already had (checked in the
        # prechecks), so the tag is not moved; on a re-run it undoes the rebuilt 0.9.0-working.
        echo "Restoring the baseline frontend image tag" >&2
        [[ -n "$FRONTEND_ROLLBACK_REF" ]] && docker tag "$FRONTEND_ROLLBACK_REF" "$FRONTEND_BASELINE_IMAGE_REF"
    fi
    if [[ "$DEPLOY_STARTED" == "1" ]]; then
        echo "Restoring the baseline frontend container" >&2
        compose up -d --no-build --force-recreate --no-deps frontend
        wait_healthy aegis-frontend 20 || echo "WARNING: baseline frontend is not healthy after rollback" >&2
    else
        echo "Running containers were not replaced." >&2
    fi
    echo "The API, the database and the worker were not changed by this installer." >&2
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
for tool in git docker curl sha256sum awk flock python3 cmp df; do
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
git show "${RELEASE}:install_frontend_0_9_0.sh" | cmp -s - "$SELF_PATH" \
    || fail "this installer differs from install_frontend_0_9_0.sh in the release commit"
for file in "${RELEASE_TREE[@]}"; do
    git cat-file -e "${RELEASE}:${file}" 2>/dev/null || fail "release commit lacks $file"
done
git show "${RELEASE}:frontend/package.json" | grep -q '"version": "0.9.0-working"' \
    || fail "frontend/package.json in the release commit is not 0.9.0-working"
RELEASE_COMPOSE="$(git show "${RELEASE}:compose.backend.yaml")"
grep -q "image: ${EXPECTED_API_IMAGE}\$" <<<"$RELEASE_COMPOSE" \
    || fail "compose.backend.yaml in the release commit does not pin ${EXPECTED_API_IMAGE}"
grep -q "image: ${EXPECTED_FRONTEND_IMAGE}\$" <<<"$RELEASE_COMPOSE" \
    || fail "compose.backend.yaml in the release commit does not pin ${EXPECTED_FRONTEND_IMAGE}"
CONTRACT_DIGEST="$(git show "${RELEASE}:${CONTRACT_FILE}" | canonical_digest)"
log "installer sha256: $(sha256sum "$SELF_PATH" | awk '{print $1}') (matches release commit)"
log "release commit:   $RELEASE"
log "release tree:     $(git rev-parse "${RELEASE}^{tree}")"
log "release contract: ${CONTRACT_FILE} (canonical sha256 ${CONTRACT_DIGEST})"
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
if git symbolic-ref -q HEAD >/dev/null; then fail "server HEAD must be detached (found branch $(git symbolic-ref --short HEAD))"; fi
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
log "baseline: $BASELINE (detached, clean worktree)"

echo "--- configuration ---"
[[ -f "$PROJECT_DIR/.env" ]] || fail ".env with POSTGRES_DB/POSTGRES_USER is required"
# The worker stays off: the flag must be false or absent in .env. The value is read, never sourced.
ENV_FLAG="$(awk -F= '/^[[:space:]]*AEGIS_ML_WORKER_ENABLED[[:space:]]*=/{v=$2} END{gsub(/[[:space:]"'\'']/, "", v); print tolower(v)}' "$PROJECT_DIR/.env")"
[[ -z "$ENV_FLAG" || "$ENV_FLAG" == "false" ]] \
    || fail "AEGIS_ML_WORKER_ENABLED in .env must be false or absent (found '$ENV_FLAG'); the frontend release does not change the worker"
log "worker flag in .env: ${ENV_FLAG:-absent} (worker stays disabled)"
compose config --quiet || fail "baseline compose configuration is invalid"

echo "--- runtime ---"
for container in aegis-postgres aegis-api aegis-frontend; do
    [[ "$(health_of "$container")" == "healthy" ]] || fail "$container is not healthy"
done
if [[ -n "$(docker ps -a --filter "name=^${WORKER_CONTAINER}\$" --format '{{.Names}}')" ]]; then
    fail "container $WORKER_CONTAINER exists; the frontend release is installed without a worker"
fi
log "no $WORKER_CONTAINER container"
CURRENT_VERSION="$(api_version "$API_BIND")"
[[ "$CURRENT_VERSION" == "$EXPECTED_API_VERSION" ]] \
    || fail "running API is $CURRENT_VERSION; frontend 0.9.0 is installed on API $EXPECTED_API_VERSION"
log "running API version: $CURRENT_VERSION"
OPENAPI_VERSION="$(openapi_version)"
[[ "$OPENAPI_VERSION" == "$EXPECTED_CONTRACT_VERSION" ]] \
    || fail "published OpenAPI is $OPENAPI_VERSION; frontend 0.9.0 is built against $EXPECTED_CONTRACT_VERSION"
OPENAPI_BEFORE="$(openapi_digest)"
[[ "$OPENAPI_BEFORE" == "$CONTRACT_DIGEST" ]] \
    || fail "published OpenAPI ($OPENAPI_BEFORE) differs from ${CONTRACT_FILE} of the release ($CONTRACT_DIGEST)"
log "published OpenAPI (canonical sha256): $OPENAPI_BEFORE (= ${CONTRACT_FILE}, ${EXPECTED_CONTRACT_VERSION})"
API_IMAGE_REF="$(docker inspect aegis-api --format '{{.Config.Image}}')"
[[ "$API_IMAGE_REF" == "$EXPECTED_API_IMAGE" ]] || fail "running API image is $API_IMAGE_REF, expected $EXPECTED_API_IMAGE"
API_CONTAINER_ID="$(docker inspect aegis-api --format '{{.Id}}')"
POSTGRES_CONTAINER_ID="$(docker inspect aegis-postgres --format '{{.Id}}')"
FRONTEND_BASELINE_IMAGE_REF="$(docker inspect aegis-frontend --format '{{.Config.Image}}')"
[[ "$FRONTEND_BASELINE_IMAGE_REF" == "$BASELINE_FRONTEND_IMAGE" || "$FRONTEND_BASELINE_IMAGE_REF" == "$EXPECTED_FRONTEND_IMAGE" ]] \
    || fail "running frontend is $FRONTEND_BASELINE_IMAGE_REF; this upgrade starts from $BASELINE_FRONTEND_IMAGE (or re-runs on $EXPECTED_FRONTEND_IMAGE)"
FRONTEND_BASELINE_IMAGE_ID="$(docker inspect aegis-frontend --format '{{.Image}}')"
# The rollback tag must name the frontend that really runs: its tag must still point at the
# running image (a tag rebuilt or moved after the deploy would roll back to something else).
[[ "$(tag_id "$FRONTEND_BASELINE_IMAGE_REF")" == "$FRONTEND_BASELINE_IMAGE_ID" ]] \
    || fail "$FRONTEND_BASELINE_IMAGE_REF does not point at the running frontend image $FRONTEND_BASELINE_IMAGE_ID"
BASELINE_TAG_ID="$(tag_id "$BASELINE_FRONTEND_IMAGE")"
log "running images: $API_IMAGE_REF (kept) / $FRONTEND_BASELINE_IMAGE_REF (replaced)"
log "running frontend image: $FRONTEND_BASELINE_IMAGE_ID; $BASELINE_FRONTEND_IMAGE -> $BASELINE_TAG_ID (kept)"

echo "--- migration registry and worker role (read-only) ---"
psql_scalar() {
    docker exec aegis-postgres sh -c \
        'psql -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" -tAc "$1"' sh "$1"
}
REGISTERED="$(psql_scalar "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")"
for version in "${REQUIRED_MIGRATIONS[@]}"; do
    [[ ",$REGISTERED," == *",$version,"* ]] || fail "required migration $version is not registered"
done
log "migrations 0001-0014 registered (no migration in this release)"
WORKER_ROLE="$(psql_scalar "SELECT rolcanlogin::text || '|' || (SELECT count(*) FROM pg_stat_activity WHERE usename = 'aegis_worker') FROM pg_roles WHERE rolname = 'aegis_worker'")"
[[ "$WORKER_ROLE" == "false|0" ]] || fail "aegis_worker must exist, be NOLOGIN and have no session (found '$WORKER_ROLE')"
log "aegis_worker: NOLOGIN, no sessions"

echo "--- disk ---"
DOCKER_ROOT="$(docker info --format '{{.DockerRootDir}}')"
BACKUP_PARENT="$BACKUP_ROOT"
while [[ ! -d "$BACKUP_PARENT" ]]; do BACKUP_PARENT="$(dirname "$BACKUP_PARENT")"; done
for path in "$BACKUP_PARENT" "$DOCKER_ROOT"; do
    free_kb="$(df -Pk "$path" | awk 'NR==2 {print $4}')"
    (( free_kb > MIN_FREE_KB )) || fail "less than 5 GiB free on $path (docker builder prune only with permission)"
done
log "disk space: OK, >= 5 GiB ($BACKUP_PARENT, $DOCKER_ROOT)"

if [[ "$PREFLIGHT" == "1" ]]; then
    trap - ERR INT TERM
    section "PREFLIGHT PASSED (no changes made)"
    exit 0
fi

if [[ "$DRY_RUN" == "1" ]]; then
    trap - ERR INT TERM
    section "DRY RUN (preflight passed; nothing below is executed)"
    plan "backup: docker tag $FRONTEND_BASELINE_IMAGE_ID aegis-nexus-frontend:rollback-pre-0-9-0-${STAMP}"
    plan "backup: git archive $BASELINE -> $BACKUP_ROOT/releases/pre_frontend_0_9_0_${STAMP}_${BASELINE:0:12}.tar.gz (mode 0600, sha256 printed)"
    plan "backup: no database backup (the database is not written by this release; only SELECT statements are sent)"
    plan "checkout: git checkout --force --detach $RELEASE"
    plan "build: docker compose ${COMPOSE_FILES[*]} build --pull frontend -> $EXPECTED_FRONTEND_IMAGE (unit tests + production build inside the image; API $EXPECTED_API_IMAGE kept)"
    plan "deploy: docker compose ${COMPOSE_FILES[*]} up -d --no-build --force-recreate --no-deps frontend (API and postgres containers not recreated)"
    plan "runtime checks: API container, version $EXPECTED_API_VERSION and OpenAPI $OPENAPI_BEFORE unchanged; postgres not recreated; SPA routes ${SPA_ROUTES[*]} -> index.html with security headers; bundle markers ${BUNDLE_MARKERS[*]}; 0.6.1 markers ${HOTFIX_MARKERS[*]}; 0.7.0 markers ${STAGE2_MARKERS[*]}; 0.8.0 markers ${STAGE3_MARKERS[*]}; 0.9.0 markers ${STAGE4_MARKERS[*]}; absent: ${STALE_MARKERS[*]}; API via proxy; container hardening; no $WORKER_CONTAINER, aegis_worker NOLOGIN; migration registry unchanged"
    plan "keep: $BASELINE_FRONTEND_IMAGE is not rebuilt or retagged (the build writes $EXPECTED_FRONTEND_IMAGE only; $BASELINE_FRONTEND_IMAGE -> $BASELINE_TAG_ID)"
    plan "rollback on failure: baseline checkout, frontend image tag $FRONTEND_BASELINE_IMAGE_REF, frontend container; API, postgres and worker untouched"
    section "DRY RUN COMPLETE (no changes made)"
    exit 0
fi

# ------------------------------------------------------------------- backups
section "BACKUPS"
install -d -m 0700 "$BACKUP_ROOT/releases"
SOURCE_BACKUP="$BACKUP_ROOT/releases/pre_frontend_0_9_0_${STAMP}_${BASELINE:0:12}.tar.gz"
git archive --format=tar.gz --output="$SOURCE_BACKUP" "$BASELINE"
chmod 0600 "$SOURCE_BACKUP"
log "source backup: $SOURCE_BACKUP sha256=$(sha256sum "$SOURCE_BACKUP" | awk '{print $1}')"
FRONTEND_ROLLBACK_REF="aegis-nexus-frontend:rollback-pre-0-9-0-${STAMP}"
docker tag "$FRONTEND_BASELINE_IMAGE_ID" "$FRONTEND_ROLLBACK_REF"
log "frontend rollback image: $FRONTEND_ROLLBACK_REF -> $FRONTEND_BASELINE_IMAGE_ID (the running $FRONTEND_BASELINE_IMAGE_REF)"

# ------------------------------------------------------------------ checkout
section "CHECKOUT RELEASE"
# -f is safe here: the precheck proved that only line endings differ.
git checkout --quiet --force --detach "$RELEASE"
CHECKED_OUT=1
log "HEAD: $(git rev-parse HEAD)"
compose config --quiet || fail "release compose configuration is invalid"
[[ "$(compose config --images | grep -c -e "^${EXPECTED_API_IMAGE}$" -e "^${EXPECTED_FRONTEND_IMAGE}$")" == "2" ]] \
    || fail "compose image tags do not match the release ($EXPECTED_API_IMAGE, $EXPECTED_FRONTEND_IMAGE)"

# --------------------------------------------------------------------- build
section "BUILD FRONTEND"
# The Dockerfile runs `npm run test && npm run build`: a failing unit test fails the build.
BUILD_STARTED=1
compose build --pull frontend
FRONTEND_USER="$(docker image inspect "$EXPECTED_FRONTEND_IMAGE" --format '{{.Config.User}}')"
log "frontend image user: $FRONTEND_USER"
[[ -n "$FRONTEND_USER" && "$FRONTEND_USER" != "0" && "${FRONTEND_USER%%:*}" != "root" ]] || fail "frontend image runs as root"
[[ "$(tag_id "$BASELINE_FRONTEND_IMAGE")" == "$BASELINE_TAG_ID" ]] \
    || fail "the build moved $BASELINE_FRONTEND_IMAGE (only $EXPECTED_FRONTEND_IMAGE may be written)"

# -------------------------------------------------------------------- deploy
section "DEPLOY FRONTEND"
DEPLOY_STARTED=1
compose up -d --no-build --force-recreate --no-deps frontend
wait_healthy aegis-frontend 20 || fail "frontend 0.9.0 did not become healthy"
[[ "$(docker inspect aegis-frontend --format '{{.Config.Image}}')" == "$EXPECTED_FRONTEND_IMAGE" ]] \
    || fail "aegis-frontend does not run $EXPECTED_FRONTEND_IMAGE"
log "frontend: $EXPECTED_FRONTEND_IMAGE healthy"

# ------------------------------------------------------------ runtime checks
section "RUNTIME CHECKS"
echo "--- release checkout ---"
[[ "$(git rev-parse HEAD)" == "$RELEASE" ]] || fail "HEAD is not the release commit"
if git symbolic-ref -q HEAD >/dev/null; then fail "HEAD is not detached"; fi
[[ -z "$(git status --porcelain --untracked-files=all)" ]] || fail "worktree is not clean after the checkout"
log "PASS: HEAD $RELEASE (detached, clean)"

echo "--- API and postgres unchanged ---"
[[ "$(docker inspect aegis-api --format '{{.Id}}')" == "$API_CONTAINER_ID" ]] || fail "the API container was recreated"
[[ "$(health_of aegis-api)" == "healthy" ]] || fail "the API is not healthy"
[[ "$(api_version "$API_BIND")" == "$EXPECTED_API_VERSION" ]] || fail "API version changed"
OPENAPI_AFTER="$(openapi_digest)"
[[ "$OPENAPI_AFTER" == "$OPENAPI_BEFORE" ]] || fail "published OpenAPI changed ($OPENAPI_BEFORE -> $OPENAPI_AFTER)"
[[ "$(docker inspect aegis-postgres --format '{{.Id}}')" == "$POSTGRES_CONTAINER_ID" ]] || fail "the postgres container was recreated"
[[ "$(health_of aegis-postgres)" == "healthy" ]] || fail "postgres is not healthy"
log "PASS: API container, version $EXPECTED_API_VERSION and OpenAPI unchanged; postgres not recreated"

echo "--- baseline frontend tag ---"
[[ "$(tag_id "$BASELINE_FRONTEND_IMAGE")" == "$BASELINE_TAG_ID" ]] \
    || fail "$BASELINE_FRONTEND_IMAGE was moved by the installation"
log "PASS: $BASELINE_FRONTEND_IMAGE not rebuilt or moved ($BASELINE_TAG_ID)"

echo "--- SPA routes and security headers ---"
INDEX_HTML="$(curl -fsS --max-time 10 "http://${FRONTEND_BIND}/")"
[[ "$INDEX_HTML" == *'<div id="root"></div>'* ]] || fail "index.html is not the application page"
for route in "${SPA_ROUTES[@]}"; do
    HEADERS="$(curl -fsS -o /dev/null -D - --max-time 5 "http://${FRONTEND_BIND}${route}")" \
        || fail "frontend route $route does not answer 200"
    grep -qE '^HTTP/[0-9.]+ 200' <<<"$HEADERS" || fail "frontend route $route does not answer 200"
    BODY="$(curl -fsS --max-time 5 "http://${FRONTEND_BIND}${route}")"
    [[ "$BODY" == "$INDEX_HTML" ]] || fail "frontend route $route does not serve index.html"
    for name in Content-Security-Policy X-Content-Type-Options X-Frame-Options Referrer-Policy Permissions-Policy; do
        [[ "$(grep -ci "^${name}:" <<<"$HEADERS")" == "1" ]] || fail "frontend route $route: $name missing or duplicated"
    done
    if grep -qiE '^Server: .*[0-9]' <<<"$HEADERS"; then fail "frontend discloses the server version"; fi
done
log "PASS: ${#SPA_ROUTES[@]} routes serve index.html with one set of security headers"

echo "--- API via the frontend proxy ---"
PROXY_HEADERS="$(curl -fsS -o /dev/null -D - --max-time 5 "http://${FRONTEND_BIND}/api/v1/version")"
for name in Content-Security-Policy X-Content-Type-Options X-Frame-Options Referrer-Policy Permissions-Policy; do
    [[ "$(grep -ci "^${name}:" <<<"$PROXY_HEADERS")" == "1" ]] || fail "API via proxy: $name missing or duplicated"
done
grep -qi '^Cache-Control: no-store' <<<"$PROXY_HEADERS" || fail "API via proxy lost Cache-Control: no-store"
[[ "$(api_version "$FRONTEND_BIND")" == "$EXPECTED_API_VERSION" ]] || fail "frontend does not proxy API $EXPECTED_API_VERSION"
log "PASS: API $EXPECTED_API_VERSION via the frontend proxy with security headers"

echo "--- frontend bundle ---"
BUNDLE=""
for asset in $(grep -oE 'src="/assets/[^"]+\.js"' <<<"$INDEX_HTML" | cut -d'"' -f2 || true); do
    BUNDLE+="$(curl -fsS --max-time 60 "http://${FRONTEND_BIND}${asset}")"
done
[[ -n "$BUNDLE" ]] || fail "index.html references no /assets/*.js bundle"
for marker in "${BUNDLE_MARKERS[@]}"; do
    [[ "$BUNDLE" == *"$marker"* ]] || fail "frontend bundle lacks $marker (not the 0.6.x client)"
done
for marker in "${HOTFIX_MARKERS[@]}"; do
    bundle_has "$marker" || fail "frontend bundle lacks $marker (not the 0.6.1 client)"
done
for marker in "${STAGE2_MARKERS[@]}"; do
    bundle_has "$marker" || fail "frontend bundle lacks $marker (not the 0.7.0 Workspace Stage 2 client)"
done
for marker in "${STAGE3_MARKERS[@]}"; do
    bundle_has "$marker" || fail "frontend bundle lacks $marker (not the 0.8.0 Workspace Stage 3 client)"
done
for marker in "${STAGE4_MARKERS[@]}"; do
    bundle_has "$marker" || fail "frontend bundle lacks $marker (not the 0.9.0 Workspace Infrastructure client)"
done
for marker in "${STALE_MARKERS[@]}"; do
    if bundle_has "$marker"; then fail "frontend bundle still contains the stale string $marker"; fi
done
log "PASS: bundle contains the Workspace/Console routes, the V14.6b client, the 0.6.1 health/version labels, the 0.7.0 Workspace Stage 2 screens, the 0.8.0 Workspace Stage 3 risk screens and the 0.9.0 Workspace Infrastructure screen; no stale strings"

echo "--- container hardening ---"
container=aegis-frontend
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
log "PASS: container hardening"

echo "--- worker stays absent ---"
[[ -z "$(docker ps -a --filter "name=^${WORKER_CONTAINER}\$" --format '{{.Names}}')" ]] \
    || fail "a $WORKER_CONTAINER container exists"
[[ "$(psql_scalar "SELECT rolcanlogin FROM pg_roles WHERE rolname = 'aegis_worker'")" == "f" ]] \
    || fail "aegis_worker must stay NOLOGIN"
log "PASS: no $WORKER_CONTAINER container, aegis_worker NOLOGIN"

echo "--- database untouched ---"
[[ "$(psql_scalar "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")" == "$REGISTERED" ]] \
    || fail "the migration registry changed"
log "PASS: migration registry unchanged (only SELECT statements were sent to the database)"

trap - ERR INT TERM
section "INSTALLATION COMPLETE"
compose ps api frontend postgres
log "Release commit:   $(git rev-parse HEAD) (detached, clean)"
log "Baseline commit:  $BASELINE"
log "Frontend:         $EXPECTED_FRONTEND_IMAGE (was $FRONTEND_BASELINE_IMAGE_REF)"
log "API:              $EXPECTED_API_IMAGE, container not recreated; OpenAPI unchanged ($OPENAPI_AFTER)"
log "Database:         not written; postgres not recreated; migrations unchanged (0001-0014)"
log "Prepare worker:   disabled (flag false, aegis_worker NOLOGIN, no $WORKER_CONTAINER)"
log "Source backup:    $SOURCE_BACKUP"
log "Rollback image:   $FRONTEND_ROLLBACK_REF (README_RELEASE_FRONTEND_0_9_0.md, Rollback)"
log "Next: open http://${FRONTEND_BIND}/ and run the manual checks in README_RELEASE_FRONTEND_0_9_0.md"
