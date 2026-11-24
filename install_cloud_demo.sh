#!/usr/bin/env bash
# AEGIS NEXUS — fresh install of the cloud demo on Rocky Linux 9 x86_64 (README_DEPLOY_CLOUD_DEMO.md).
#
#   AEGIS_RELEASE_COMMIT=<40-hex> AEGIS_PUBLIC_HOSTNAME=<fqdn> AEGIS_EXPECTED_PUBLIC_IP=<ipv4> \
#       bash install_cloud_demo.sh --preflight            # read-only checks
#   ... bash install_cloud_demo.sh --dry-run              # read-only checks + the exact plan
#   ... bash install_cloud_demo.sh                        # install / safe re-run (edge stays in bootstrap)
#   ... AEGIS_ACME_EMAIL=<email> bash install_cloud_demo.sh --issue-certificate [--acme-staging]
#   ... bash install_cloud_demo.sh --verify               # read-only post-install checks
#   optional: --harden-ssh (sshd drop-in: keys only; reload, never restart)
#
# Stack: PostgreSQL 17, API 0.16.2-working, frontend 0.9.0-working, migrations 0001-0014, the
# cloud overlay (compose.cloud.yaml) with the edge proxy as the only published service (80/443).
# The prepare worker and the LLM draft stay off; compose.worker.yaml and compose.llm.yaml are
# never used. Secrets are generated once into files (0600), never passed as arguments, never
# printed. A re-run converges to the same state and STOPS on any drift (commit, migrations,
# configuration, units, firewall rich rules) instead of silently "fixing" it.
set -Eeuo pipefail
umask 077

# ------------------------------------------------------------------------------ constants
readonly SCRIPT_VERSION="cloud-demo-install-1"
readonly API_VERSION="0.16.2-working"
readonly API_IMAGE="aegis-nexus-api:0.16.2-working"
readonly FRONTEND_IMAGE="aegis-nexus-frontend:0.9.0-working"
readonly POSTGRES_IMAGE="postgres:17-alpine"
readonly EDGE_IMAGE="nginxinc/nginx-unprivileged:1.27.5-alpine@sha256:65e3e85dbaed8ba248841d9d58a899b6197106c23cb0ff1a132b7bfe0547e4c0"
readonly CONTRACT_FILE="frontend/contract/openapi-0.17.0-working.json"
readonly MIN_COMPOSE="2.24.0"
readonly MIN_FREE_GIB=20
readonly CERT_MIN_DAYS=30
readonly CERT_NAME="aegis-cloud-demo"
readonly DB_NAME="aegis_nexus"
readonly DB_OWNER="aegis_db_owner"
readonly TIMER_UNIT="aegis-certbot-renew.timer"
readonly SERVICE_UNIT="aegis-certbot-renew.service"
readonly SSH_DROPIN="01-aegis-cloud-demo.conf"
readonly CONTAINERS=(aegis-postgres aegis-api aegis-frontend aegis-edge)
readonly FORBIDDEN_CONTAINERS=(aegis-ml-worker aegis-ollama)
readonly SECRETS=(postgres_admin_password app_db_password ml_fingerprint_key)

# Migrations, strictly in this order: file | marker | sha256 of the file at the release.
# marker "v:<version>" = row in schema_migrations; "t:<table>" = the file registers nothing
# itself (0004 registers it later), so the table it creates proves it ran.
readonly MIGRATIONS=(
  "0001_foundation/0001_foundation.up.sql|v:0001|3ef96ca8d51975145df3db6641c217dab5d3ab25cab5717a3487d868c5136a12"
  "0002_simulation/0002_simulation.up.sql|v:0002|e2abe9a61474de8ef5adcba7c9dd8bce8003483bf38cefea8364160cecdab276"
  "0002_ml_foundation.sql|t:ml_dataset|8b03ad1566c8ca84de96463788bd55c63e8acbe1861a4e31f500833a3b04d40e"
  "0003_risk_response.sql|t:risk_register_entry|26376e7422cedaff29769053d2f6d0b3bdd74273643feee0b303ef47ecb10bb0"
  "0004_migration_registry_repair.sql|v:0004|0dc0fe91b05d235e7ba0b9b43eea08d8b171ed1a9fdac80c92450f9b7e7b3dab"
  "0005_external_ml_dataset_foundation.sql|v:0005|9c90e59952ef9ed269b69caf89f308f0c83f003874f53a00ddd6140e0d15cec1"
  "0006_external_dataset_validation_jobs.sql|v:0006|3adbf5c3eea61047159e0d5d51cadd8492804f79175983ea244468538f535865"
  "0007_dataset_privacy_quality_provenance.sql|v:0007|ad3b33fc3c632cc8b7db8f51f8417dceb947871fde595798e750dbc5a3bfde6c"
  "0008_external_dataset_approval.sql|v:0008|29c4896d0726a9ffe89c314d7da0ce3c4d84c5d8a97d3dba38bab8576877a004"
  "0009_external_training_mapping.sql|v:0009|873168fe093c120bfce6d74e9bd61734e1a221cfb61ad89dd27db2e0e6c8b277"
  "0010_external_mapping_continuous_target.sql|v:0010|93cc8c97c7162611c8576e8a6fbde65c004b903bef8211a2f15122c4de7f0a74"
  "0011_external_dataset_reprofiling.sql|v:0011|80acbfc4546040551ef674ba3619f9b66a9f357fa005d54780874bf0f92796bc"
  "0012_external_training_prep_worker.sql|v:0012|3c3e07c8a2da4f7a54511f383cddf3cd459b078d431eb9a371df063a7e28ecde"
  "0013_security_definer_hardening.sql|v:0013|3c65d282887b808259df4bd1707a6631382a9cc45eee76ee3160f88ae75afc9e"
  "0014_security_definer_owner_hardening.sql|v:0014|0e5d45aedeca4c901a7e94b4c70e97c8939e6709f4bcf43a204470dee767a905"
)
readonly EXPECTED_REGISTRY="0001,0002,0002-ml-foundation,0003-risk-response,0004,0005,0006,0007,0008,0009,0010,0011,0012,0013,0014"

# ------------------------------------------------------------------------------ parameters
RELEASE="${AEGIS_RELEASE_COMMIT:-}"
HOST="${AEGIS_PUBLIC_HOSTNAME:-}"
EXPECTED_IP="${AEGIS_EXPECTED_PUBLIC_IP:-}"
ACME_EMAIL="${AEGIS_ACME_EMAIL:-}"
REPO_URL="${AEGIS_REPO_URL:-https://github.com/McTrafka/aegis-nexus.git}"

# Paths. The production values are fixed by the base compose files (absolute bind mounts under
# /opt/aegis-nexus and /var/lib/aegis-nexus); other values are accepted only in test mode.
TEST_MODE="${AEGIS_INSTALL_TEST_MODE:-0}"
PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
STATE_DIR="${AEGIS_STATE_DIR:-/var/lib/aegis-nexus}"
LOG_ROOT="${AEGIS_LOG_DIR:-/var/log/aegis-nexus}"
LOCK_FILE="${AEGIS_LOCK_FILE:-/run/lock/aegis-cloud-install.lock}"
SYSTEMD_DIR="${AEGIS_SYSTEMD_DIR:-/etc/systemd/system}"
SSHD_DROPIN_DIR="${AEGIS_SSHD_DROPIN_DIR:-/etc/ssh/sshd_config.d}"
OS_RELEASE="${AEGIS_OS_RELEASE:-/etc/os-release}"
LETSENCRYPT_DIR="${AEGIS_LETSENCRYPT_DIR:-/etc/letsencrypt}"
DOCKER_DATA_DIR="${AEGIS_DOCKER_DATA_DIR:-/var/lib/docker}"
CERTBOT="${AEGIS_CERTBOT:-certbot}"

MODE=install
ISSUE_CERT=0
ACME_STAGING=0
HARDEN_SSH=0

usage() { sed -n '2,16p' "$0" | sed 's/^# \{0,1\}//'; }

while (( $# )); do
    case "$1" in
        --preflight) MODE=preflight ;;
        --dry-run) MODE=dry-run ;;
        --verify) MODE=verify ;;
        --issue-certificate) ISSUE_CERT=1 ;;
        --acme-staging) ACME_STAGING=1 ;;
        --harden-ssh) HARDEN_SSH=1 ;;
        -h|--help) usage; exit 0 ;;
        *) echo "ERROR: unknown argument: $1 (see --help)" >&2; exit 2 ;;
    esac
    shift
done

# ------------------------------------------------------------------------------ output
LOG_FILE=""
STEP="start"
FAILURES=0
STARTED_BY_RUN=()

say() { echo "$*"; }
section() { STEP="$1"; echo; echo "=== $1 ==="; }
ok() { echo "  ok: $*"; }
warn() { echo "  WARNING: $*"; }
plan() { echo "  plan: $*"; }
fail() { echo "STOP [$STEP]: $*" >&2; exit 1; }
# check NAME CONDITION...: used by read-only modes to collect every failure instead of stopping.
check() {
    local name="$1"; shift
    if "$@"; then ok "$name"; else echo "  FAIL: $name" >&2; FAILURES=$((FAILURES + 1)); fi
}

# ------------------------------------------------------------------------------ validation
valid_commit() { [[ "$1" =~ ^[0-9a-f]{40}$ ]]; }
valid_hostname() {
    local h="$1" label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
    (( ${#h} >= 4 && ${#h} <= 253 )) && [[ "$h" =~ ^(${label}\.)+[a-z]{2,63}$ ]]
}
valid_ipv4() {
    local o='(25[0-5]|2[0-4][0-9]|1[0-9]{2}|[1-9]?[0-9])'
    [[ "$1" =~ ^${o}\.${o}\.${o}\.${o}$ ]]
}
valid_email() {
    local label='[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?'
    (( ${#1} <= 254 )) && [[ "$1" =~ ^[A-Za-z0-9._%+-]{1,64}@(${label}\.)+[a-z]{2,63}$ ]]
}
valid_repo_url() {
    [[ "$1" =~ ^https://[A-Za-z0-9.-]+(:[0-9]{1,5})?/[A-Za-z0-9._/-]+$ || "$1" =~ ^file:///[A-Za-z0-9._/-]+$ ]] \
        && [[ "$1" != *..* ]]
}
valid_path() { [[ "$1" =~ ^/[A-Za-z0-9._/-]+$ && "$1" != *..* && "$1" != */ ]]; }

validate_parameters() {
    valid_commit "$RELEASE" || fail "AEGIS_RELEASE_COMMIT must be a full 40-character lowercase commit SHA"
    valid_hostname "$HOST" || fail "AEGIS_PUBLIC_HOSTNAME must be a lowercase fully qualified DNS name"
    valid_ipv4 "$EXPECTED_IP" || fail "AEGIS_EXPECTED_PUBLIC_IP must be an IPv4 address"
    valid_repo_url "$REPO_URL" || fail "AEGIS_REPO_URL must be an https:// URL without special characters"
    if (( ISSUE_CERT )); then
        valid_email "$ACME_EMAIL" || fail "--issue-certificate needs AEGIS_ACME_EMAIL (a plain e-mail address)"
    elif [[ -n "$ACME_EMAIL" ]]; then
        valid_email "$ACME_EMAIL" || fail "AEGIS_ACME_EMAIL is not a plain e-mail address"
    fi
    (( ACME_STAGING == 0 || ISSUE_CERT == 1 )) || fail "--acme-staging is only meaningful with --issue-certificate"
    local name
    for name in PROJECT_DIR STATE_DIR LOG_ROOT LOCK_FILE SYSTEMD_DIR SSHD_DROPIN_DIR OS_RELEASE LETSENCRYPT_DIR DOCKER_DATA_DIR; do
        valid_path "${!name}" || fail "$name is not a plain absolute path"
    done
    if [[ "$TEST_MODE" != 1 ]]; then
        [[ "$PROJECT_DIR" == /opt/aegis-nexus && "$STATE_DIR" == /var/lib/aegis-nexus ]] \
            || fail "PROJECT_DIR and STATE_DIR are fixed by the compose files (/opt/aegis-nexus, /var/lib/aegis-nexus)"
    fi
    # CI must never reach the production ACME service.
    if (( ISSUE_CERT && ! ACME_STAGING )) && [[ "${GITHUB_ACTIONS:-}" == true || "${CI:-}" == true ]] \
       && [[ "$(command -v "$CERTBOT" || true)" == /usr/* ]]; then
        fail "refusing to request a production certificate from CI"
    fi
}

# ------------------------------------------------------------------------------ helpers
TLS_DIR() { echo "$STATE_DIR/edge-tls"; }
ACME_DIR() { echo "$STATE_DIR/acme-webroot"; }
INSTALL_STATE() { echo "$STATE_DIR/cloud-install/state"; }

compose() {
    docker compose --project-directory "$PROJECT_DIR" --env-file "$PROJECT_DIR/.env" \
        -f "$PROJECT_DIR/compose.yaml" -f "$PROJECT_DIR/compose.backend.yaml" -f "$PROJECT_DIR/compose.cloud.yaml" "$@"
}

version_ge() { [[ "$(printf '%s\n%s\n' "$2" "$1" | sort -V | head -1)" == "$2" ]]; }

container_running() { [[ "$(docker container inspect -f '{{.State.Running}}' "$1" 2>/dev/null || true)" == true ]]; }
container_exists() { docker container inspect "$1" >/dev/null 2>&1; }
container_health() { docker container inspect -f '{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}' "$1" 2>/dev/null || echo missing; }

wait_healthy() {
    local name="$1" timeout="${2:-180}" waited=0 status
    while (( waited < timeout )); do
        status="$(container_health "$name")"
        [[ "$status" == healthy ]] && { ok "$name healthy"; return 0; }
        [[ "$status" == unhealthy || "$status" == missing ]] && break
        sleep 2; waited=$((waited + 2))
    done
    fail "$name is not healthy (status: $(container_health "$name"))"
}

# psql inside the postgres container as the database owner; SQL on stdin, never in arguments.
psql_in() {
    docker exec -i aegis-postgres sh -c 'exec psql -X -q -v ON_ERROR_STOP=1 -At -U "$POSTGRES_USER" -d "$POSTGRES_DB" "$@"' psql "$@"
}
sql_scalar() { printf '%s\n' "$1" | psql_in; }

# Two statements on purpose: PostgreSQL resolves every table named in a statement, even in a
# branch that never runs, so a single CASE over a missing schema_migrations fails on a new database.
registry_versions() {
    [[ "$(sql_scalar "SELECT to_regclass('public.schema_migrations') IS NOT NULL")" == t ]] || { echo ""; return 0; }
    sql_scalar "SELECT coalesce(string_agg(version, ',' ORDER BY version), '') FROM schema_migrations"
}

env_value() { sed -n "s/^$1=//p" "$PROJECT_DIR/.env" 2>/dev/null | tail -1; }

# Replace one KEY=value line of .env atomically (same directory, mode 0600).
set_env_value() {
    local key="$1" value="$2" tmp
    tmp="$(mktemp "$PROJECT_DIR/.env.XXXXXX")"
    awk -v k="$key" -v v="$value" 'BEGIN { FS = OFS = "=" } $1 == k { print k "=" v; next } { print }' \
        "$PROJECT_DIR/.env" > "$tmp"
    chmod 0600 "$tmp"
    mv -f "$tmp" "$PROJECT_DIR/.env"
}

record_state() {
    local key="$1" value="$2" file tmp
    file="$(INSTALL_STATE)"
    install -d -m 0700 "$(dirname "$file")"
    touch "$file"; chmod 0600 "$file"
    tmp="$(mktemp "$file.XXXXXX")"
    grep -v "^$key=" "$file" > "$tmp" || true
    echo "$key=$value" >> "$tmp"
    chmod 0600 "$tmp"
    mv -f "$tmp" "$file"
}
state_value() { sed -n "s/^$1=//p" "$(INSTALL_STATE)" 2>/dev/null | tail -1; }

firewall_zone() { firewall-cmd --get-default-zone; }

# ------------------------------------------------------------------------------ installation state
dir_empty() { [[ ! -e "$1" ]] || { [[ -d "$1" && ! -L "$1" ]] && [[ -z "$(ls -A "$1")" ]]; }; }

# fresh | resume | installed | conflict: <reason>
installation_state() {
    local name
    if dir_empty "$PROJECT_DIR"; then
        dir_empty "$STATE_DIR/postgres/data" || { echo "conflict: $STATE_DIR/postgres/data has data but $PROJECT_DIR is empty"; return; }
        for name in "${CONTAINERS[@]}"; do
            container_exists "$name" && { echo "conflict: container $name exists but $PROJECT_DIR is empty"; return; }
        done
        echo fresh; return
    fi
    [[ -d "$PROJECT_DIR/.git" && ! -L "$PROJECT_DIR" ]] || { echo "conflict: $PROJECT_DIR exists and is not a Git checkout"; return; }
    local head recorded
    head="$(git -C "$PROJECT_DIR" rev-parse HEAD 2>/dev/null || true)"
    [[ "$head" == "$RELEASE" ]] || { echo "conflict: $PROJECT_DIR is at ${head:-?}, not $RELEASE (upgrades are not done by this installer)"; return; }
    git -C "$PROJECT_DIR" symbolic-ref -q HEAD >/dev/null && { echo "conflict: $PROJECT_DIR is on a branch, expected a detached checkout"; return; }
    [[ -z "$(git -C "$PROJECT_DIR" status --porcelain --untracked-files=no)" ]] \
        || { echo "conflict: $PROJECT_DIR has local changes"; return; }
    recorded="$(state_value commit)"
    [[ -z "$recorded" || "$recorded" == "$RELEASE" ]] || { echo "conflict: the install state records commit $recorded"; return; }
    if [[ "$(state_value completed)" == "$RELEASE" ]]; then echo installed; else echo resume; fi
}

# The release tree must be exactly what this installer was written for.
verify_release_tree() {
    local entry file sum want
    for file in compose.yaml compose.backend.yaml compose.cloud.yaml deploy/cloud/require-compose.sh \
                deploy/cloud/certbot/deploy-hook.sh deploy/cloud/edge/bootstrap/edge.conf.template \
                deploy/cloud/edge/https/edge.conf.template deploy/cloud/systemd/$SERVICE_UNIT \
                deploy/cloud/systemd/$TIMER_UNIT deploy/cloud/ssh/$SSH_DROPIN "$CONTRACT_FILE" \
                scripts/v14_6b1_security_checks.sql scripts/v14_6b2_security_checks.sql scripts/v14_6b_release_checks.sql; do
        [[ -f "$PROJECT_DIR/$file" && ! -L "$PROJECT_DIR/$file" ]] || fail "release file missing: $file"
    done
    [[ -x "$PROJECT_DIR/deploy/cloud/certbot/deploy-hook.sh" ]] || fail "deploy hook is not executable"
    for entry in "${MIGRATIONS[@]}"; do
        IFS='|' read -r file _ want <<<"$entry"
        sum="$(sha256sum "$PROJECT_DIR/migrations/$file" 2>/dev/null | cut -d' ' -f1)"
        [[ "$sum" == "$want" ]] || fail "migration $file differs from the verified release (sha256 ${sum:-missing})"
    done
    grep -qx "    image: $API_IMAGE" "$PROJECT_DIR/compose.backend.yaml" || fail "compose.backend.yaml does not use $API_IMAGE"
    grep -qx "    image: $FRONTEND_IMAGE" "$PROJECT_DIR/compose.backend.yaml" || fail "compose.backend.yaml does not use $FRONTEND_IMAGE"
    grep -qx "    image: $POSTGRES_IMAGE" "$PROJECT_DIR/compose.yaml" || fail "compose.yaml does not use $POSTGRES_IMAGE"
    grep -qx "    image: $EDGE_IMAGE" "$PROJECT_DIR/compose.cloud.yaml" || fail "compose.cloud.yaml does not pin the edge image"
    grep -q "\"version\": \"0.9.0-working\"" "$PROJECT_DIR/frontend/package.json" || fail "frontend/package.json is not 0.9.0-working"
    grep -q "contract/${CONTRACT_FILE##*/}" "$PROJECT_DIR/frontend/package.json" || fail "frontend types are not generated from $CONTRACT_FILE"
    ok "release tree: files, migration checksums (${#MIGRATIONS[@]}), image versions, contract"
}

# Only the edge publishes ports; exactly the four services; flags and images as expected.
check_compose_config() {
    local config
    config="$(compose config --format json)" || return 1
    python3 -c '
import json, sys
c = json.loads(sys.stdin.read())["services"]
api, edge = c["api"]["environment"], c["edge"]
assert set(c) == {"postgres", "api", "frontend", "edge"}, sorted(c)
published = {n: s["ports"] for n, s in c.items() if s.get("ports")}
assert set(published) == {"edge"}, published
assert sorted((p["published"], p["target"]) for p in published["edge"]) == [("443", 8443), ("80", 8080)], published
assert api["AEGIS_COOKIE_SECURE"] == "true" and api["AEGIS_ML_WORKER_ENABLED"] == "false" and api["AEGIS_LLM_DRAFT_ENABLED"] == "false"
images = {n: s["image"] for n, s in c.items()}
assert images == dict(zip(["postgres", "api", "frontend", "edge"], sys.argv[1:5])), images
' "$POSTGRES_IMAGE" "$API_IMAGE" "$FRONTEND_IMAGE" "$EDGE_IMAGE" <<<"$config"
}

# ------------------------------------------------------------------------------ preflight
existing_ancestor() { local p="$1"; while [[ ! -e "$p" ]]; do p="$(dirname "$p")"; done; echo "$p"; }
free_gib() { df -Pk "$(existing_ancestor "$1")" | awk 'NR == 2 { print int($4 / 1048576) }'; }

endpoint_reachable() {
    local url="$1" code
    code="$(curl -sS -o /dev/null --proto '=https' --max-time 15 -w '%{http_code}' "$url" 2>/dev/null || true)"
    [[ "$code" =~ ^(200|204|301|302|401|403)$ ]]
}

dns_matches() {
    local addresses
    addresses="$(getent ahostsv4 "$HOST" 2>/dev/null | awk '{ print $1 }' | sort -u | xargs)"
    [[ "$addresses" == "$EXPECTED_IP" ]]
}

ports_free_or_edge() {
    local listening
    listening="$(ss -Htln 2>/dev/null | awk '{ print $4 }' | grep -E '(^|:)(80|443)$' || true)"
    [[ -z "$listening" ]] || container_running aegis-edge
}

docker_selinux() { docker info --format '{{json .SecurityOptions}}' 2>/dev/null | grep -q 'name=selinux'; }
compose_version_ok() {
    local v; v="$(docker compose version --short 2>/dev/null || true)"; v="${v#v}"
    [[ "$v" =~ ^[0-9]+\.[0-9]+\.[0-9]+ ]] && version_ge "${BASH_REMATCH[0]}" "$MIN_COMPOSE"
}
os_field() { sed -n "s/^$1=//p" "$OS_RELEASE" 2>/dev/null | tr -d '"' | tail -1; }   # parsed, never sourced
os_is_rocky9() { [[ "$(os_field ID)" == rocky && "$(os_field VERSION_ID)" == 9* ]]; }
sshd_on_22() { [[ "$(sshd -T 2>/dev/null | awk '$1 == "port" { print $2 }' | xargs)" == 22 ]]; }

# Firewall: the default zone must end up with services ssh/http/https and no ports. Rich rules
# and forwards are never touched: if present, the installer stops.
firewall_plan() {
    local zone services ports
    zone="$(firewall_zone)"
    services="$(firewall-cmd --permanent --zone="$zone" --list-services | tr ' ' '\n' | sed '/^$/d' | sort | xargs)"
    ports="$(firewall-cmd --permanent --zone="$zone" --list-ports | xargs)"
    echo "zone=$zone services=[$services] ports=[$ports] target=[http https ssh] ports-target=[]"
}
firewall_rich_rules_absent() {
    local zone; zone="$(firewall_zone)"
    [[ -z "$(firewall-cmd --permanent --zone="$zone" --list-rich-rules)" ]]
}

preflight() {
    section "PREFLIGHT (read-only)"
    say "  installer $SCRIPT_VERSION, release $RELEASE, host $HOST -> $EXPECTED_IP, repo $REPO_URL"
    check "running as root" test "$(id -u)" = 0
    check "architecture x86_64" test "$(uname -m)" = x86_64
    check "Rocky Linux 9 ($OS_RELEASE)" os_is_rocky9
    check "SELinux Enforcing" test "$(getenforce 2>/dev/null || true)" = Enforcing
    check "Docker daemon reachable" docker info --format '{{.ServerVersion}}'
    check "Docker runs with SELinux support (selinux-enabled)" docker_selinux
    check "Docker Compose >= $MIN_COMPOSE (!reset support)" compose_version_ok
    check "clock synchronised (NTP)" test "$(timedatectl show -p NTPSynchronized --value 2>/dev/null || true)" = yes
    check "DNS: $HOST resolves only to $EXPECTED_IP" dns_matches
    local url
    for url in "https://registry-1.docker.io/v2/" "https://registry.npmjs.org/" "https://pypi.org/simple/" \
               "https://acme-v02.api.letsencrypt.org/directory"; do
        check "reachable: $url" endpoint_reachable "$url"
    done
    if [[ "$REPO_URL" == https://* ]]; then check "reachable: $REPO_URL" endpoint_reachable "$REPO_URL"; fi
    check "ports 80/443 free (or held by aegis-edge)" ports_free_or_edge
    check "free space >= $MIN_FREE_GIB GiB under $STATE_DIR ($(free_gib "$STATE_DIR") GiB)" \
        test "$(free_gib "$STATE_DIR")" -ge "$MIN_FREE_GIB"
    check "free space >= $MIN_FREE_GIB GiB under $DOCKER_DATA_DIR ($(free_gib "$DOCKER_DATA_DIR") GiB)" \
        test "$(free_gib "$DOCKER_DATA_DIR")" -ge "$MIN_FREE_GIB"
    check "certbot installed" command -v "$CERTBOT"
    local tool
    for tool in openssl git curl python3 flock ss getent sha256sum; do check "$tool installed" command -v "$tool"; done
    check "firewalld running" test "$(firewall-cmd --state 2>/dev/null || true)" = running
    check "firewalld: no rich rules in the default zone" firewall_rich_rules_absent
    check "sshd listens on port 22 (firewall keeps the ssh service)" sshd_on_22
    local state; state="$(installation_state)"
    check "installation state: $state" test "${state%%:*}" != conflict
    if [[ "$state" == resume || "$state" == installed ]]; then
        check "compose config: only edge publishes ports, 4 services, flags and images" check_compose_config
    else
        say "  info: compose config is checked by the install before any container starts (no checkout yet)"
    fi
    say "  firewall now: $(firewall_plan 2>/dev/null || echo unknown)"
    if (( FAILURES )); then
        echo "PREFLIGHT: $FAILURES check(s) failed" >&2
        return 1
    fi
    say "PREFLIGHT: all checks passed (nothing was changed)"
}

# ------------------------------------------------------------------------------ dry-run
dry_run_plan() {
    section "DRY-RUN PLAN (nothing is changed)"
    local state entry file marker
    state="$(installation_state)"
    say "  installation state: $state"
    say "  release: $RELEASE from $REPO_URL (detached checkout in $PROJECT_DIR; must be in origin/main)"
    say "  images: $POSTGRES_IMAGE, $API_IMAGE (build), $FRONTEND_IMAGE (build), $EDGE_IMAGE"
    say "  compose: docker compose -f compose.yaml -f compose.backend.yaml -f compose.cloud.yaml (never compose.worker.yaml / compose.llm.yaml)"
    plan "lock $LOCK_FILE; log and evidence in $LOG_ROOT/cloud-install-<utc>/ (0700, files 0600, no secrets)"
    if [[ "$state" == fresh ]]; then
        plan "git clone --no-checkout $REPO_URL $PROJECT_DIR; git checkout --detach $RELEASE"
    else
        plan "keep the checkout at $RELEASE (verified: detached, clean)"
    fi
    plan "verify release tree: migration checksums, image versions, deploy files"
    plan "directories (0700): $STATE_DIR/{postgres/data,ml-quarantine,acme-webroot,edge-tls,cloud-install}, $PROJECT_DIR/{secrets,import}"
    plan "secrets in $PROJECT_DIR/secrets (0600, generated once with openssl rand, never printed): ${SECRETS[*]}"
    plan "$PROJECT_DIR/.env (0600): POSTGRES_DB=$DB_NAME POSTGRES_USER=$DB_OWNER AEGIS_PUBLIC_HOSTNAME=$HOST AEGIS_EDGE_MODE=bootstrap AEGIS_EDGE_HSTS_MAX_AGE=0 AEGIS_ML_WORKER_ENABLED=false AEGIS_LLM_DRAFT_ENABLED=false"
    plan "check: docker compose config -> ports only on edge (80->8080, 443->8443)"
    plan "compose up -d postgres; wait healthy"
    plan "role aegis_app LOGIN (password from secrets/app_db_password via stdin) if missing"
    for entry in "${MIGRATIONS[@]}"; do
        IFS='|' read -r file marker _ <<<"$entry"
        plan "migration $file (applied unless ${marker/v:/registry has }${marker/t:/table exists: }) with ON_ERROR_STOP=1"
    done
    plan "expect schema_migrations = $EXPECTED_REGISTRY; run v14_6b1/v14_6b2 security checks and v14_6b release checks (worker_login=0)"
    plan "compose build --pull api frontend (only when an image is missing); compose up -d --no-build api frontend; wait healthy"
    plan "edge: AEGIS_EDGE_MODE=bootstrap until a certificate exists; compose up -d --no-build edge"
    if (( ISSUE_CERT )); then
        plan "$CERTBOT certonly --webroot -w $(ACME_DIR) -d $HOST --cert-name $CERT_NAME --non-interactive --agree-tos -m <AEGIS_ACME_EMAIL>$( (( ACME_STAGING )) && echo ' --staging') --deploy-hook deploy/cloud/certbot/deploy-hook.sh (only without a valid certificate)"
        plan "then AEGIS_EDGE_MODE=https (HSTS stays 0); recreate edge"
    else
        plan "no certificate request without --issue-certificate (edge stays in bootstrap)"
    fi
    plan "systemd: $SYSTEMD_DIR/$SERVICE_UNIT and $TIMER_UNIT from deploy/cloud/systemd; daemon-reload; enable --now $TIMER_UNIT"
    plan "firewalld $(firewall_plan 2>/dev/null || echo '(unknown)') -> remove extra services and ports, add missing; --reload"
    if (( HARDEN_SSH )); then
        plan "sshd drop-in $SSHD_DROPIN_DIR/$SSH_DROPIN (keys only), sshd -t, systemctl reload sshd (sessions stay open)"
    else
        plan "sshd unchanged (no --harden-ssh)"
    fi
    plan "verify: health, version, OpenAPI digest, SPA routes, closed API docs, TLS, ports, migrations, timer"
    plan "administrators: created interactively by the operator afterwards (see README_DEPLOY_CLOUD_DEMO.md)"
    say "DRY-RUN: plan complete (nothing was changed)"
}

# ------------------------------------------------------------------------------ install steps
# Owners: root for the database admin secret, the API user (uid 10001 in the image) for what the
# API reads. Test mode (unprivileged CI) maps both to AEGIS_TEST_OWNER.
OWNER_ROOT="0:0"
OWNER_API="10001:10001"
if [[ "$TEST_MODE" == 1 && -n "${AEGIS_TEST_OWNER:-}" ]]; then
    [[ "$AEGIS_TEST_OWNER" =~ ^[0-9]+:[0-9]+$ ]] || fail "AEGIS_TEST_OWNER must be uid:gid"
    OWNER_ROOT="$AEGIS_TEST_OWNER"
    OWNER_API="$AEGIS_TEST_OWNER"
fi

start_logging() {
    local stamp; stamp="$(date -u +%Y%m%dT%H%M%SZ)"
    install -d -m 0700 "$LOG_ROOT"
    LOG_DIR="$LOG_ROOT/cloud-install-$stamp"
    install -d -m 0700 "$LOG_DIR"
    LOG_FILE="$LOG_DIR/install.log"
    : > "$LOG_FILE"; chmod 0600 "$LOG_FILE"
    exec > >(tee -a "$LOG_FILE") 2>&1
    TEE_PID=$!
    say "log: $LOG_FILE"
}

# Close our side of the pipe and wait for tee, so the last lines reach the console and the log.
finish_logging() {
    [[ -n "${TEE_PID:-}" ]] || return 0
    exec >&- 2>&-
    wait "$TEE_PID" 2>/dev/null || true
}

take_lock() {
    install -d -m 0755 "$(dirname "$LOCK_FILE")"
    exec 8>"$LOCK_FILE"
    flock -n 8 || fail "another install_cloud_demo.sh run holds $LOCK_FILE"
}

# Containers that this run started (and that were not running before) are the only ones a
# failed run stops. Data, secrets, images and applied migrations are never removed.
up_tracked() {
    local service before=() name
    for name in "${CONTAINERS[@]}"; do container_running "$name" && before+=("$name"); done
    compose up -d --no-build "$@"
    for name in "${CONTAINERS[@]}"; do
        if container_running "$name" && [[ " ${before[*]} " != *" $name "* ]]; then STARTED_BY_RUN+=("$name"); fi
    done
}

on_failure() {
    local code=$?
    trap - ERR EXIT
    (( code == 0 )) && return 0
    echo "INSTALL FAILED at step [$STEP] (exit $code)" >&2
    if (( ${#STARTED_BY_RUN[@]} )); then
        echo "stopping containers started by this run: ${STARTED_BY_RUN[*]} (data, secrets and images are kept)" >&2
        docker stop "${STARTED_BY_RUN[@]}" >/dev/null 2>&1 || true
    fi
    [[ -n "$LOG_FILE" ]] && echo "diagnostic log: $LOG_FILE (no secrets). Fix the cause and run the installer again." >&2
    finish_logging
    exit "$code"
}

step_checkout() {
    section "CHECKOUT"
    if [[ "$INSTALL_KIND" == fresh ]]; then
        install -d -m 0755 "$(dirname "$PROJECT_DIR")"
        git clone --quiet --no-checkout "$REPO_URL" "$PROJECT_DIR" || fail "git clone failed"
    fi
    git -C "$PROJECT_DIR" cat-file -e "$RELEASE^{commit}" 2>/dev/null || fail "commit $RELEASE is not in $REPO_URL"
    git -C "$PROJECT_DIR" merge-base --is-ancestor "$RELEASE" refs/remotes/origin/main \
        || fail "commit $RELEASE is not in origin/main"
    if [[ "$INSTALL_KIND" == fresh ]]; then
        git -C "$PROJECT_DIR" -c advice.detachedHead=false checkout --quiet --detach "$RELEASE" || fail "git checkout failed"
    fi
    [[ "$(git -C "$PROJECT_DIR" rev-parse HEAD)" == "$RELEASE" ]] || fail "HEAD is not $RELEASE"
    record_state commit "$RELEASE"
    ok "checkout $RELEASE (detached, in origin/main)"
    verify_release_tree
}

write_secret() {
    local name="$1" owner="$2" mode="$3" file="$PROJECT_DIR/secrets/$1" tmp
    if [[ -e "$file" || -L "$file" ]]; then
        [[ -f "$file" && ! -L "$file" && -s "$file" ]] || fail "secrets/$name is not a non-empty regular file"
        grep -qxE '[0-9a-f]{64}' "$file" || fail "secrets/$name has an unexpected format (kept unchanged)"
        [[ "$(stat -c '%u:%g %a' "$file")" == "$owner $mode" ]] || fail "secrets/$name has owner/mode $(stat -c '%u:%g %a' "$file"), expected $owner $mode (kept unchanged)"
        ok "secrets/$name exists (kept)"
        return
    fi
    dir_empty "$STATE_DIR/postgres/data" \
        || fail "secrets/$name is missing but the database already exists; restore the file instead of generating a new one"
    tmp="$(mktemp "$PROJECT_DIR/secrets/.new.XXXXXX")"
    openssl rand -hex 32 > "$tmp"
    chown "$owner" "$tmp"; chmod "$mode" "$tmp"
    mv -f "$tmp" "$file"
    ok "secrets/$name generated (owner $owner, mode $mode; value not shown)"
}

step_files() {
    section "DIRECTORIES, SECRETS, .env"
    install -d -m 0755 "$STATE_DIR"
    install -d -m 0700 "$STATE_DIR/postgres" "$STATE_DIR/postgres/data" "$STATE_DIR/cloud-install"
    install -d -m 0700 -o "${OWNER_API%%:*}" -g "${OWNER_API##*:}" "$STATE_DIR/ml-quarantine" "$PROJECT_DIR/import"
    install -d -m 0755 "$(ACME_DIR)"
    install -d -m 0700 "$PROJECT_DIR/secrets"
    write_secret postgres_admin_password "$OWNER_ROOT" 600
    write_secret app_db_password "$OWNER_API" 400
    write_secret ml_fingerprint_key "$OWNER_API" 400

    local env="$PROJECT_DIR/.env" key want got
    declare -A expected=(
        [POSTGRES_DB]="$DB_NAME" [POSTGRES_USER]="$DB_OWNER" [AEGIS_PUBLIC_HOSTNAME]="$HOST"
        [AEGIS_EDGE_BIND_IPV4]=0.0.0.0 [AEGIS_ML_WORKER_ENABLED]=false [AEGIS_LLM_DRAFT_ENABLED]=false
        [AEGIS_ML_SPLIT_KEY_ID]=""
    )
    if [[ ! -e "$env" ]]; then
        local tmp; tmp="$(mktemp "$PROJECT_DIR/.env.XXXXXX")"
        {
            echo "# AEGIS NEXUS cloud demo — written by install_cloud_demo.sh ($SCRIPT_VERSION). Non-secret."
            for key in POSTGRES_DB POSTGRES_USER AEGIS_PUBLIC_HOSTNAME AEGIS_EDGE_BIND_IPV4 AEGIS_ML_WORKER_ENABLED \
                       AEGIS_LLM_DRAFT_ENABLED AEGIS_ML_SPLIT_KEY_ID; do
                echo "$key=${expected[$key]}"
            done
            echo "AEGIS_EDGE_MODE=bootstrap"
            echo "AEGIS_EDGE_HSTS_MAX_AGE=0"
        } > "$tmp"
        chmod 0600 "$tmp"; mv -f "$tmp" "$env"
        ok ".env written (0600)"
    else
        [[ -f "$env" && ! -L "$env" ]] || fail ".env is not a regular file"
        for key in "${!expected[@]}"; do
            got="$(env_value "$key")"; want="${expected[$key]}"
            [[ "$got" == "$want" ]] || fail ".env: $key is '$got', expected '$want' (not changed; fix or remove it deliberately)"
        done
        [[ "$(env_value AEGIS_EDGE_MODE)" =~ ^(bootstrap|https)$ ]] || fail ".env: AEGIS_EDGE_MODE must be bootstrap or https"
        [[ "$(env_value AEGIS_EDGE_HSTS_MAX_AGE)" =~ ^[0-9]{1,9}$ ]] || fail ".env: AEGIS_EDGE_HSTS_MAX_AGE must be a number"
        [[ "$(stat -c '%a' "$env")" == 600 ]] || fail ".env must have mode 0600"
        ok ".env matches the expected settings (kept)"
    fi
    record_state started "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
}

step_compose_config() {
    section "COMPOSE CONFIG"
    check_compose_config || fail "compose config: only edge may publish ports; services, images and flags must match"
    ok "only edge publishes ports (80->8080, 443->8443); postgres, api, frontend, edge; worker and LLM off"
}

step_postgres() {
    section "POSTGRESQL"
    up_tracked postgres
    wait_healthy aegis-postgres 180
}

step_role() {
    section "ROLE aegis_app"
    local exists
    exists="$(sql_scalar "SELECT count(*) FROM pg_roles WHERE rolname = 'aegis_app'")"
    if [[ "$exists" == 1 ]]; then
        ok "aegis_app exists (password unchanged)"
        return
    fi
    local password
    password="$(cat "$PROJECT_DIR/secrets/app_db_password")"
    [[ "$password" =~ ^[0-9a-f]{64}$ ]] || fail "secrets/app_db_password has an unexpected format"
    # The password travels on stdin only; psql runs quietly and does not echo statements.
    printf "CREATE ROLE aegis_app LOGIN PASSWORD '%s';\n" "$password" | psql_in >/dev/null
    unset password
    [[ "$(sql_scalar "SELECT count(*) FROM pg_roles WHERE rolname = 'aegis_app' AND rolcanlogin")" == 1 ]] \
        || fail "aegis_app was not created"
    ok "aegis_app created (LOGIN; password from secrets/app_db_password)"
}

migration_applied() {
    local marker="$1" registry="$2"
    case "$marker" in
        v:*) [[ ",$registry," == *",${marker#v:},"* ]] ;;
        t:*) [[ "$(sql_scalar "SELECT to_regclass('public.${marker#t:}') IS NOT NULL")" == t ]] ;;
        *) return 1 ;;
    esac
}

step_migrations() {
    section "MIGRATIONS 0001-0014"
    local registry entry file marker version seen_pending=0 applied=0 skipped=0
    registry="$(registry_versions)"
    for version in ${registry//,/ }; do
        [[ ",$EXPECTED_REGISTRY," == *",$version,"* ]] || fail "unknown migration in the registry: $version"
    done
    for entry in "${MIGRATIONS[@]}"; do
        IFS='|' read -r file marker _ <<<"$entry"
        if migration_applied "$marker" "$registry"; then
            (( seen_pending )) && fail "migration $file is applied but an earlier one is not; the database is inconsistent"
            skipped=$((skipped + 1))
            continue
        fi
        seen_pending=1
        say "  applying $file"
        psql_in < "$PROJECT_DIR/migrations/$file" >/dev/null || fail "migration $file failed (ON_ERROR_STOP); later migrations were not run"
        registry="$(registry_versions)"
        migration_applied "$marker" "$registry" || fail "migration $file ran but its marker $marker is missing"
        applied=$((applied + 1))
    done
    registry="$(registry_versions)"
    [[ "$registry" == "$EXPECTED_REGISTRY" ]] || fail "schema_migrations is '$registry', expected '$EXPECTED_REGISTRY'"
    ok "registry: $registry (applied now: $applied, already applied: $skipped)"
    psql_in -v worker_login=0 < "$PROJECT_DIR/scripts/v14_6b1_security_checks.sql" >/dev/null || fail "v14_6b1 security checks failed"
    psql_in -v worker_login=0 -v expect_prep_jobs=0 < "$PROJECT_DIR/scripts/v14_6b2_security_checks.sql" >/dev/null || fail "v14_6b2 security checks failed"
    psql_in -v worker_login=0 -v expect_prep_jobs=0 < "$PROJECT_DIR/scripts/v14_6b_release_checks.sql" >/dev/null || fail "v14_6b release checks failed"
    ok "security checks v14_6b1, v14_6b2 and release checks v14_6b passed (worker NOLOGIN)"
}

step_application() {
    section "API AND FRONTEND"
    local missing=()
    docker image inspect "$API_IMAGE" >/dev/null 2>&1 || missing+=(api)
    docker image inspect "$FRONTEND_IMAGE" >/dev/null 2>&1 || missing+=(frontend)
    if (( ${#missing[@]} )); then
        compose build --pull "${missing[@]}" || fail "image build failed: ${missing[*]}"
        ok "built: ${missing[*]}"
    else
        ok "images present: $API_IMAGE, $FRONTEND_IMAGE (not rebuilt)"
    fi
    up_tracked api frontend
    wait_healthy aegis-api 180
    wait_healthy aegis-frontend 120
}

cert_file() { echo "$(TLS_DIR)/current/fullchain.pem"; }
cert_valid_for() { [[ -f "$(cert_file)" ]] && openssl x509 -noout -checkend "$(( $1 * 86400 ))" -in "$(cert_file)" >/dev/null 2>&1; }

step_edge() {
    section "EDGE"
    local mode want
    mode="$(env_value AEGIS_EDGE_MODE)"
    if [[ -f "$(cert_file)" ]]; then want=https; else want=bootstrap; fi
    [[ "$mode" == https && "$want" == bootstrap ]] && fail ".env says AEGIS_EDGE_MODE=https but there is no certificate in $(TLS_DIR)/current"
    if [[ "$mode" != "$want" ]]; then
        set_env_value AEGIS_EDGE_MODE "$want"
        up_tracked --force-recreate edge
        ok "edge switched to $want"
    else
        up_tracked edge
    fi
    wait_healthy aegis-edge 60
    ok "edge mode: $want (HSTS max-age $(env_value AEGIS_EDGE_HSTS_MAX_AGE))"
}

cert_is_staging() { [[ -f "$1" ]] && openssl x509 -noout -issuer -in "$1" 2>/dev/null | grep -q 'STAGING'; }

step_certificate() {
    section "CERTIFICATE"
    local replace_staging=0
    if (( ISSUE_CERT && ! ACME_STAGING )) && cert_is_staging "$(cert_file)"; then
        replace_staging=1
        say "  the active certificate comes from the Let's Encrypt STAGING service: requesting a production one"
    elif cert_valid_for "$CERT_MIN_DAYS"; then
        ok "the active certificate is valid for more than $CERT_MIN_DAYS days (not requested again)"
        return
    fi
    local live="$LETSENCRYPT_DIR/live/$CERT_NAME"
    if (( ! replace_staging )) && [[ -f "$live/fullchain.pem" ]] && ! cert_is_staging "$live/fullchain.pem" \
       && openssl x509 -noout -checkend "$(( CERT_MIN_DAYS * 86400 ))" -in "$live/fullchain.pem" >/dev/null 2>&1; then
        say "  certbot already holds a valid certificate; installing it with the deploy hook"
        RENEWED_LINEAGE="$live" AEGIS_EDGE_TLS_DIR="$(TLS_DIR)" "$PROJECT_DIR/deploy/cloud/certbot/deploy-hook.sh" \
            || fail "deploy hook failed; the previous pair (if any) stays active"
    elif (( ISSUE_CERT )); then
        local args=(certonly --webroot -w "$(ACME_DIR)" -d "$HOST" --cert-name "$CERT_NAME" --non-interactive
                    --agree-tos -m "$ACME_EMAIL" --deploy-hook "$PROJECT_DIR/deploy/cloud/certbot/deploy-hook.sh")
        (( ACME_STAGING )) && args+=(--staging)
        (( replace_staging )) && args+=(--force-renewal)
        say "  requesting a certificate for $HOST$( (( ACME_STAGING )) && echo ' (Let'"'"'s Encrypt STAGING)')"
        AEGIS_EDGE_TLS_DIR="$(TLS_DIR)" "$CERTBOT" "${args[@]}" || fail "certbot failed; the edge stays in bootstrap mode"
    else
        AWAITING_CERTIFICATE=1
        say "  no certificate yet: run the installer again with --issue-certificate (AEGIS_ACME_EMAIL) once DNS and ports are verified"
        return
    fi
    [[ -f "$(cert_file)" ]] || fail "no certificate in $(TLS_DIR)/current after certbot"
    ok "certificate installed: $(openssl x509 -noout -subject -enddate -in "$(cert_file)" | tr '\n' ' ')"
    step_edge
}

install_unit() {
    local name="$1" src="$PROJECT_DIR/deploy/cloud/systemd/$1" dest="$SYSTEMD_DIR/$1"
    if [[ -e "$dest" ]]; then
        cmp -s "$src" "$dest" || fail "$dest differs from the release unit (not overwritten)"
        return 1
    fi
    install -m 0644 "$src" "$dest"
    return 0
}

step_systemd() {
    section "CERTBOT RENEWAL TIMER"
    local changed=0
    install -d -m 0755 "$SYSTEMD_DIR"
    install_unit "$SERVICE_UNIT" && changed=1
    install_unit "$TIMER_UNIT" && changed=1
    if (( changed )); then systemctl daemon-reload || fail "systemctl daemon-reload failed"; fi
    if [[ "$(systemctl is-enabled "$TIMER_UNIT" 2>/dev/null || true)" != enabled \
          || "$(systemctl is-active "$TIMER_UNIT" 2>/dev/null || true)" != active ]]; then
        systemctl enable --now "$TIMER_UNIT" || fail "systemctl enable --now $TIMER_UNIT failed"
    fi
    ok "$TIMER_UNIT enabled and active (units $( (( changed )) && echo installed || echo unchanged))"
}

step_firewall() {
    section "FIREWALL"
    local zone services ports service port changed=0
    zone="$(firewall_zone)" || fail "firewall-cmd is not available"
    firewall_rich_rules_absent || fail "the $zone zone has rich rules; review them manually (not changed)"
    services=" $(firewall-cmd --permanent --zone="$zone" --list-services) "
    ports="$(firewall-cmd --permanent --zone="$zone" --list-ports)"
    local extra=() missing=()
    for service in $services; do [[ " ssh http https " == *" $service "* ]] || extra+=("$service"); done
    for service in ssh http https; do [[ "$services" == *" $service "* ]] || missing+=("$service"); done
    if [[ "$INSTALL_KIND" == installed ]] && { (( ${#extra[@]} + ${#missing[@]} )) || [[ -n "$ports" ]]; }; then
        fail "firewall drift in zone $zone (extra: ${extra[*]:-none}; missing: ${missing[*]:-none}; ports: ${ports:-none}); not changed"
    fi
    for service in "${missing[@]}"; do firewall-cmd --permanent --zone="$zone" --add-service="$service" >/dev/null || fail "firewall-cmd --add-service=$service failed"; changed=1; done
    for service in "${extra[@]}"; do firewall-cmd --permanent --zone="$zone" --remove-service="$service" >/dev/null || fail "firewall-cmd --remove-service=$service failed"; changed=1; done
    for port in $ports; do firewall-cmd --permanent --zone="$zone" --remove-port="$port" >/dev/null || fail "firewall-cmd --remove-port=$port failed"; changed=1; done
    if (( changed )); then firewall-cmd --reload >/dev/null || fail "firewall-cmd --reload failed"; fi
    ok "zone $zone: services ssh http https, no extra ports ($( (( changed )) && echo "added: ${missing[*]:-none}; removed: ${extra[*]:-none} ${ports}" || echo unchanged))"
}

step_ssh() {
    section "SSH HARDENING"
    local user home keys dest="$SSHD_DROPIN_DIR/$SSH_DROPIN" src="$PROJECT_DIR/deploy/cloud/ssh/$SSH_DROPIN"
    user="${SUDO_USER:-root}"
    home="$(getent passwd "$user" | cut -d: -f6)"
    keys="$home/.ssh/authorized_keys"
    [[ -n "$home" && -s "$keys" ]] || fail "$user has no ~/.ssh/authorized_keys; key login must work before passwords are disabled"
    if [[ -e "$dest" ]]; then
        cmp -s "$src" "$dest" || fail "$dest differs from the release drop-in (not overwritten)"
        ok "$dest already installed"
        return
    fi
    install -d -m 0755 "$SSHD_DROPIN_DIR"
    install -m 0600 "$src" "$dest"
    if ! sshd -t; then
        rm -f -- "$dest"
        fail "sshd -t rejected the drop-in; it was removed again, sshd is unchanged"
    fi
    systemctl reload sshd || fail "systemctl reload sshd failed (drop-in left in place: $dest)"
    [[ "$(sshd -T | awk '$1 == "passwordauthentication" { print $2 }')" == no ]] \
        || fail "sshd still allows password authentication (another drop-in wins?)"
    ok "sshd: keys only (drop-in $dest); existing sessions stay open (reload, not restart)"
}

# ------------------------------------------------------------------------------ verification (read-only)
container_ok() {
    [[ "$(docker container inspect -f '{{.State.Health.Status}} {{.RestartCount}}' "$1" 2>/dev/null || true)" == "healthy 0" ]]
}
container_absent() { ! container_exists "$1"; }

only_edge_publishes() {
    local name bindings
    for name in "${CONTAINERS[@]}"; do
        bindings="$(docker container inspect -f '{{range $p, $b := .HostConfig.PortBindings}}{{$p}} {{end}}' "$name" 2>/dev/null | xargs)"
        if [[ "$name" == aegis-edge ]]; then
            [[ "$bindings" == "8080/tcp 8443/tcp" ]] || return 1
        else
            [[ -z "$bindings" ]] || return 1
        fi
    done
}

api_inside() {
    docker exec aegis-api python -c "$1"
}
api_ready() {
    [[ "$(api_inside 'import urllib.request as u; print(u.urlopen("http://127.0.0.1:8000/api/v1/health/ready", timeout=5).status)' 2>/dev/null)" == 200 ]]
}
api_version_is() {
    [[ "$(api_inside 'import json, urllib.request as u; print(json.load(u.urlopen("http://127.0.0.1:8000/api/v1/version", timeout=5))["version"])' 2>/dev/null)" == "$API_VERSION" ]]
}
openapi_matches_contract() {
    local runtime expected
    runtime="$(api_inside 'import hashlib, json, urllib.request as u; print(hashlib.sha256(json.dumps(json.load(u.urlopen("http://127.0.0.1:8000/api/openapi.json", timeout=5)), sort_keys=True).encode()).hexdigest())' 2>/dev/null)"
    expected="$(python3 -c 'import hashlib, json, sys; print(hashlib.sha256(json.dumps(json.load(open(sys.argv[1])), sort_keys=True).encode()).hexdigest())' "$PROJECT_DIR/$CONTRACT_FILE")"
    [[ -n "$runtime" && "$runtime" == "$expected" ]]
}
api_env_is() { docker container inspect -f '{{range .Config.Env}}{{println .}}{{end}}' aegis-api 2>/dev/null | grep -qx "$1"; }

edge_curl() { curl -sS --noproxy '*' -k --max-time 10 --resolve "$HOST:443:127.0.0.1" --resolve "$HOST:80:127.0.0.1" "$@"; }
http_code() { edge_curl -o /dev/null -w '%{http_code}' "$@" 2>/dev/null || true; }
redirects_to_https() { [[ "$(edge_curl -o /dev/null -w '%{http_code} %{redirect_url}' "http://$HOST/workspace" 2>/dev/null)" == "301 https://$HOST/workspace" ]]; }
hsts_header() { edge_curl -D - -o /dev/null "https://$HOST/" 2>/dev/null | tr -d '\r' | sed -n 's/^[Ss]trict-[Tt]ransport-[Ss]ecurity: //p'; }
hsts_as_configured() {
    local age; age="$(env_value AEGIS_EDGE_HSTS_MAX_AGE)"
    if [[ "$age" == 0 ]]; then [[ -z "$(hsts_header)" ]]; else [[ "$(hsts_header)" == "max-age=$age" ]]; fi
}
tls12_ok() { [[ "$(http_code --tlsv1.2 --tls-max 1.2 "https://$HOST/")" == 200 ]]; }
tls11_refused() { [[ "$(http_code --tlsv1.1 --tls-max 1.1 "https://$HOST/")" == 000 ]]; }
served_fingerprint() {
    openssl s_client -connect 127.0.0.1:443 -servername "$HOST" </dev/null 2>/dev/null \
        | openssl x509 -noout -fingerprint -sha256 2>/dev/null | sed 's/.*=//'
}
served_matches_active() {
    local want got
    want="$(openssl x509 -noout -fingerprint -sha256 -in "$(cert_file)" 2>/dev/null | sed 's/.*=//')"
    got="$(served_fingerprint)"
    [[ -n "$want" && "$got" == "$want" ]]
}
public_tcp_ports_only() {
    local port
    for port in $(ss -Htln 2>/dev/null | awk '{ print $4 }' | grep -vE '^(127\.|\[::1\]|::1)' | sed 's/.*://' | sort -un); do
        [[ "$port" == 22 || "$port" == 80 || "$port" == 443 ]] || return 1
    done
}
timer_active() {
    [[ "$(systemctl is-enabled "$TIMER_UNIT" 2>/dev/null || true)" == enabled && "$(systemctl is-active "$TIMER_UNIT" 2>/dev/null || true)" == active ]]
}
firewall_exact() {
    local zone; zone="$(firewall_zone)"
    [[ "$(firewall-cmd --permanent --zone="$zone" --list-services | tr ' ' '\n' | sed '/^$/d' | sort | xargs)" == "http https ssh" \
       && -z "$(firewall-cmd --permanent --zone="$zone" --list-ports | xargs)" ]]
}

verify_all() {
    section "VERIFY (read-only)"
    FAILURES=0
    local name path mode
    for name in "${CONTAINERS[@]}"; do check "$name healthy, restarts 0" container_ok "$name"; done
    for name in "${FORBIDDEN_CONTAINERS[@]}"; do check "$name absent" container_absent "$name"; done
    check "published ports: only aegis-edge (8080/tcp, 8443/tcp)" only_edge_publishes
    check "migrations exactly $EXPECTED_REGISTRY" test "$(registry_versions 2>/dev/null)" = "$EXPECTED_REGISTRY"
    check "API /api/v1/health/ready = 200 (inside the container)" api_ready
    check "API version $API_VERSION" api_version_is
    check "OpenAPI digest = ${CONTRACT_FILE##*/} (inside the container)" openapi_matches_contract
    check "API cookies Secure (AEGIS_COOKIE_SECURE=true; HttpOnly and SameSite=Strict are fixed in code)" api_env_is AEGIS_COOKIE_SECURE=true
    check "worker off (AEGIS_ML_WORKER_ENABLED=false)" api_env_is AEGIS_ML_WORKER_ENABLED=false
    check "LLM draft off (AEGIS_LLM_DRAFT_ENABLED=false)" api_env_is AEGIS_LLM_DRAFT_ENABLED=false
    mode="$(env_value AEGIS_EDGE_MODE)"
    if [[ "$mode" == https ]]; then
        for path in / /workspace /workspace/infrastructure /console; do
            check "edge https $path = 200" test "$(http_code "https://$HOST$path")" = 200
        done
        check "edge https /api/v1/health/ready = 200" test "$(http_code "https://$HOST/api/v1/health/ready")" = 200
        check "edge /api/docs = 404" test "$(http_code "https://$HOST/api/docs")" = 404
        check "edge /api/openapi.json = 404" test "$(http_code "https://$HOST/api/openapi.json")" = 404
        check "http -> https redirect" redirects_to_https
        check "HSTS as configured (max-age $(env_value AEGIS_EDGE_HSTS_MAX_AGE); 0 = no header)" hsts_as_configured
        check "TLS 1.2 accepted" tls12_ok
        check "TLS 1.1 refused" tls11_refused
        check "served certificate = edge-tls/current/fullchain.pem" served_matches_active
    else
        check "edge bootstrap: application not served over HTTP (503)" test "$(http_code "http://$HOST/")" = 503
        check "edge bootstrap: nothing on 443" test "$(http_code "https://$HOST/")" = 000
    fi
    check "public TCP listeners only on 22, 80, 443" public_tcp_ports_only
    check "$TIMER_UNIT enabled and active" timer_active
    check "firewall: services ssh http https, no ports" firewall_exact
    if (( FAILURES )); then echo "VERIFY: $FAILURES check(s) failed" >&2; return 1; fi
    say "VERIFY: all checks passed"
}

# ------------------------------------------------------------------------------ evidence
write_evidence() {
    section "EVIDENCE"
    local summary="$LOG_DIR/summary.txt" name value leaked=0
    {
        echo "installer: $SCRIPT_VERSION"
        echo "release: $RELEASE"
        echo "install kind: $INSTALL_KIND"
        echo "host: $HOST ($EXPECTED_IP)"
        for name in "$POSTGRES_IMAGE" "$API_IMAGE" "$FRONTEND_IMAGE" "$EDGE_IMAGE"; do
            echo "image: $name $(docker image inspect -f '{{.Id}}' "$name" 2>/dev/null || echo '?')"
        done
        echo "migrations: $(registry_versions 2>/dev/null)"
        echo "edge mode: $(env_value AEGIS_EDGE_MODE), HSTS max-age $(env_value AEGIS_EDGE_HSTS_MAX_AGE)"
        if [[ -f "$(cert_file)" ]]; then
            echo "certificate: $(openssl x509 -noout -subject -enddate -fingerprint -sha256 -in "$(cert_file)" | tr '\n' ' ')"
        else
            echo "certificate: none (bootstrap)"
        fi
        echo "firewall: $(firewall_plan 2>/dev/null || echo unknown)"
        echo "timer: $(systemctl is-enabled "$TIMER_UNIT" 2>/dev/null || true)/$(systemctl is-active "$TIMER_UNIT" 2>/dev/null || true)"
    } > "$summary"
    chmod 0600 "$summary"
    # No secret value and no private key may appear in the log or the evidence.
    for name in "${SECRETS[@]}"; do
        value="$(cat "$PROJECT_DIR/secrets/$name")"
        if grep -rqF -- "$value" "$LOG_DIR"; then leaked=1; echo "  LEAK: the value of secrets/$name appears in $LOG_DIR" >&2; fi
    done
    unset value
    if grep -rqE -- '-----BEGIN [A-Z ]*PRIVATE KEY-----' "$LOG_DIR"; then leaked=1; echo "  LEAK: a private key appears in $LOG_DIR" >&2; fi
    (( leaked == 0 )) || fail "secret material found in the log directory"
    ok "summary $summary; no secret values or private keys in $LOG_DIR"
}

admin_instructions() {
    say
    say "Administrators are created interactively (passwords are typed, never logged):"
    say "  docker exec -it aegis-api python -m aegis_nexus.cli.bootstrap_admin"
    say "  docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor <first-admin> --username <second-admin>"
    say "  docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor <first-admin> --username <third-admin>"
}

# ------------------------------------------------------------------------------ main
main() {
    validate_parameters
    case "$MODE" in
        preflight) preflight; return ;;
        dry-run)
            local rc=0
            preflight || rc=1
            dry_run_plan
            return "$rc" ;;
        verify) verify_all; return ;;
    esac

    take_lock
    start_logging
    trap on_failure EXIT
    preflight || fail "preflight failed; nothing was changed"
    INSTALL_KIND="$(installation_state)"
    [[ "$INSTALL_KIND" != conflict* ]] || fail "$INSTALL_KIND"
    say "install kind: $INSTALL_KIND"
    AWAITING_CERTIFICATE=0
    step_checkout
    step_files
    step_compose_config
    step_postgres
    step_role
    step_migrations
    step_application
    step_edge
    step_certificate
    step_systemd
    step_firewall
    if (( HARDEN_SSH )); then step_ssh; fi
    verify_all || fail "post-install verification failed"
    record_state edge_mode "$(env_value AEGIS_EDGE_MODE)"
    record_state completed "$RELEASE"
    write_evidence
    admin_instructions
    trap - EXIT
    if (( AWAITING_CERTIFICATE )); then
        say "INSTALL COMPLETE (edge in bootstrap mode; certificate pending: re-run with --issue-certificate)"
    else
        say "INSTALL COMPLETE"
    fi
    finish_logging
}

main
