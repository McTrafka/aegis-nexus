#!/usr/bin/env bash
# AEGIS NEXUS cloud demo — runtime check of the edge proxy (CI; needs root/sudo and Docker).
# Runs the edge service exactly as compose.cloud.yaml defines it (image, user, read-only FS,
# capabilities, limits, published ports) against a stub frontend, with throw-away certificates
# installed by the real certbot deploy hook.
#   sudo deploy/cloud/ci/edge-check.sh
#
# Isolation: every file this check creates lives in one mktemp directory ($WORK). The overlay
# and the deploy hook get those paths through AEGIS_EDGE_ACME_DIR / AEGIS_EDGE_TLS_DIR, so the
# production directories are never read, changed or removed, and cleanup removes only $WORK
# after checking that it is the directory mktemp created. The check refuses to run next to an
# existing AEGIS NEXUS deployment (containers with the same names).
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
HOST="demo.aegis.test"
PROJECT="aegis-edge-ci"
FAILED=0

[[ "$(id -u)" == 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
for name in aegis-edge aegis-frontend aegis-api aegis-postgres; do
    owner="$(docker container inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' "$name" 2>/dev/null || true)"
    if [[ -n "$owner" && "$owner" != "$PROJECT" ]] || { docker container inspect "$name" >/dev/null 2>&1 && [[ -z "$owner" ]]; }; then
        echo "refusing to run: container $name belongs to another deployment (${owner:-unknown})" >&2
        exit 1
    fi
done

WORK="$(mktemp -d "${TMPDIR:-/tmp}/aegis-edge-ci.XXXXXXXX")"
WORK_ID="$(stat -c '%d:%i' "$WORK")"
ACME_DIR="$WORK/acme-webroot"
TLS_DIR="$WORK/edge-tls"
export AEGIS_EDGE_TLS_DIR="$TLS_DIR"        # the deploy hook writes here, never to its default
COMPOSE=(docker compose --project-name "$PROJECT" --project-directory "$ROOT" --env-file "$WORK/env"
         -f "$ROOT/compose.yaml" -f "$ROOT/compose.backend.yaml" -f "$ROOT/compose.cloud.yaml"
         -f "$ROOT/deploy/cloud/ci/compose.edge-test.yaml")

cleanup() {
    "${COMPOSE[@]}" down --remove-orphans --timeout 5 >/dev/null 2>&1 || true
    # Remove only the directory mktemp created: same path pattern, same inode, not a symlink.
    if [[ "$WORK" == "${TMPDIR:-/tmp}"/aegis-edge-ci.* && -d "$WORK" && ! -L "$WORK" \
          && "$(stat -c '%d:%i' "$WORK")" == "$WORK_ID" ]]; then
        rm -rf -- "$WORK"
    fi
}
trap cleanup EXIT

ok() { echo "PASS: $*"; }
bad() { echo "FAIL: $*"; FAILED=1; }
check() {
    local name="$1" want="$2" got="$3"
    if [[ "$got" == "$want" ]]; then ok "$name ($got)"; else bad "$name: expected '$want', got '$got'"; fi
}
# verify NAME COMMAND...: PASS when the command succeeds.
verify() {
    local name="$1"; shift
    if "$@"; then ok "$name"; else bad "$name"; fi
}
# refute NAME COMMAND...: PASS when the command fails.
refute() {
    local name="$1"; shift
    if "$@" >/dev/null 2>&1; then bad "$name"; else ok "$name"; fi
}

"$ROOT/deploy/cloud/require-compose.sh"

write_env() {
    cat > "$WORK/env" <<ENV
POSTGRES_DB=aegis_ci
POSTGRES_USER=aegis_ci
AEGIS_PUBLIC_HOSTNAME=$HOST
AEGIS_EDGE_MODE=$1
AEGIS_EDGE_HSTS_MAX_AGE=$2
AEGIS_EDGE_BIND_IPV4=127.0.0.1
AEGIS_EDGE_ACME_DIR=$ACME_DIR
AEGIS_EDGE_TLS_DIR=$TLS_DIR
ENV
}

# The edge (uid 101) must traverse $WORK to reach its two mounts; test keys stay in ca/ (0700).
chmod 0711 "$WORK"
install -d -m 0700 "$WORK/ca"
install -d -m 0755 "$ACME_DIR/.well-known/acme-challenge"
echo "ci-token-content" > "$ACME_DIR/.well-known/acme-challenge/ci-token"
chmod -R a+rX "$ACME_DIR"

# Throw-away CA and leaf certificates for $HOST (never a real key).
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=AEGIS CI test CA" \
    -keyout "$WORK/ca/ca.key" -out "$WORK/ca/ca.pem" 2>/dev/null
printf 'subjectAltName=DNS:%s\n' "$HOST" > "$WORK/ca/san.ext"
# lineage NAME: a certbot-like directory with fullchain.pem and privkey.pem for $HOST.
lineage() {
    local dir="$WORK/ca/$1"
    mkdir -p "$dir"
    openssl req -newkey rsa:2048 -nodes -subj "/CN=$HOST" -keyout "$dir/privkey.pem" -out "$dir/req.csr" 2>/dev/null
    openssl x509 -req -in "$dir/req.csr" -CA "$WORK/ca/ca.pem" -CAkey "$WORK/ca/ca.key" -CAcreateserial \
        -days 1 -extfile "$WORK/ca/san.ext" -out "$dir/leaf.pem" 2>/dev/null
    cat "$dir/leaf.pem" "$WORK/ca/ca.pem" > "$dir/fullchain.pem"
}
lineage a
lineage b
hook() { RENEWED_LINEAGE="$1" "$ROOT/deploy/cloud/certbot/deploy-hook.sh"; }
active() { sha256sum "$TLS_DIR/current/fullchain.pem" "$TLS_DIR/current/privkey.pem" | awk '{print $1}' | xargs; }
pair_of() { sha256sum "$WORK/ca/$1/fullchain.pem" "$WORK/ca/$1/privkey.pem" | awk '{print $1}' | xargs; }
served() {
    echo | openssl s_client -connect 127.0.0.1:443 -servername "$HOST" 2>/dev/null \
        | openssl x509 -noout -fingerprint -sha256 2>/dev/null | sed 's/.*=//'
}
fp_of() { openssl x509 -noout -fingerprint -sha256 -in "$WORK/ca/$1/leaf.pem" | sed 's/.*=//'; }
# served_after_reload WANT: what the edge serves once old workers have exited (up to 10 s).
served_after_reload() {
    local got=""
    for _ in $(seq 1 20); do
        got="$(served)"
        [[ "$got" == "$1" ]] && break
        sleep 0.5
    done
    echo "$got"
}

# ---------------------------------------------------------------- overlay config
write_env https 300
config="$("${COMPOSE[@]}" config --format json)"
cat > "$WORK/config_check.py" <<'PY'
import json, sys
c = json.loads(sys.argv[1])["services"]
work = sys.argv[2]
published = {name: s.get("ports", []) for name, s in c.items() if s.get("ports")}
assert set(published) == {"edge"}, published
assert sorted((p["published"], p["target"]) for p in published["edge"]) == [("443", 8443), ("80", 8080)], published
assert c["api"]["environment"]["AEGIS_COOKIE_SECURE"] == "true"
assert c["api"]["environment"]["AEGIS_ML_WORKER_ENABLED"] == "false"
assert c["api"]["environment"]["AEGIS_LLM_DRAFT_ENABLED"] == "false"
assert "ollama" not in c and "ml-worker" not in c
binds = {v["target"]: v["source"] for v in c["edge"]["volumes"]}
assert binds["/var/www/acme"] == work + "/acme-webroot", binds
assert binds["/etc/aegis-edge/tls"] == work + "/edge-tls", binds
PY
verify "compose config: only edge publishes ports (80->8080, 443->8443); edge mounts point into \$WORK" \
    python3 "$WORK/config_check.py" "$config" "$WORK"

# ---------------------------------------------------------------- bootstrap mode
write_env bootstrap 0
"${COMPOSE[@]}" up -d --no-deps --wait frontend edge >/dev/null
check "bootstrap: ACME challenge" "200 ci-token-content" \
    "$(curl --noproxy "*" -s -o "$WORK/body" -w '%{http_code}' --resolve "$HOST:80:127.0.0.1" "http://$HOST/.well-known/acme-challenge/ci-token") $(cat "$WORK/body")"
check "bootstrap: application not served over HTTP" "503" \
    "$(curl --noproxy "*" -s -o /dev/null -w '%{http_code}' --resolve "$HOST:80:127.0.0.1" "http://$HOST/")"
check "bootstrap: nothing on :443" "000" \
    "$(curl --noproxy "*" -s -o /dev/null -w '%{http_code}' --max-time 5 --resolve "$HOST:443:127.0.0.1" "https://$HOST/" || true)"

# ---------------------------------------------------------------- first pair via the deploy hook
hook "$WORK/ca/a" >/dev/null
check "edge-tls dir" "700 101:101" "$(stat -c '%a %u:%g' "$TLS_DIR")"
check "current is a symlink into versions/" "yes" "$([[ -L "$TLS_DIR/current" && "$(readlink "$TLS_DIR/current")" == versions/* ]] && echo yes || echo no)"
check "version dir" "700 101:101" "$(stat -c '%a %u:%g' "$TLS_DIR/current/")"
check "privkey.pem" "400 101:101" "$(stat -c '%a %u:%g' "$TLS_DIR/current/privkey.pem")"
check "fullchain.pem" "444 101:101" "$(stat -c '%a %u:%g' "$TLS_DIR/current/fullchain.pem")"
check "active pair = lineage a" "$(pair_of a)" "$(active)"

# ---------------------------------------------------------------- https mode
write_env https 0
"${COMPOSE[@]}" up -d --no-deps --wait --force-recreate edge >/dev/null
verify "nginx -t on the substituted HTTPS config with the test certificate" docker exec aegis-edge nginx -t -q
verify "envsubst: hostname substituted" docker exec aegis-edge grep -q "server_name $HOST;" /etc/nginx/conf.d/edge.conf
# shellcheck disable=SC2016 # the literal nginx variable $host must survive envsubst
verify "envsubst: nginx variables untouched" docker exec aegis-edge grep -qF 'proxy_set_header Host $host;' /etc/nginx/conf.d/edge.conf

C=(curl --noproxy "*" -s --cacert "$WORK/ca/ca.pem" --resolve "$HOST:443:127.0.0.1" --resolve "$HOST:80:127.0.0.1")
hsts() { "${C[@]}" -D - -o /dev/null "https://$HOST/" | tr -d '\r' | grep -i '^strict-transport-security' | tr '[:upper:]' '[:lower:]' || true; }
check "HSTS phase 0: no Strict-Transport-Security header" "" "$(hsts)"
check "served certificate = lineage a" "$(fp_of a)" "$(served)"

# ---------------------------------------------------------------- rotation and rollback
hook "$WORK/ca/b" >/dev/null
check "rotation: active pair = lineage b" "$(pair_of b)" "$(active)"
check "rotation: served certificate = lineage b" "$(fp_of b)" "$(served_after_reload "$(fp_of b)")"
check "rotation: previous = lineage a, kept byte for byte" "$(pair_of a)" \
    "$(sha256sum "$TLS_DIR/previous/fullchain.pem" "$TLS_DIR/previous/privkey.pem" | awk '{print $1}' | xargs)"
check "rotation: both files of current come from one version dir" "1" \
    "$(dirname "$(readlink -f "$TLS_DIR/current/fullchain.pem")" "$(readlink -f "$TLS_DIR/current/privkey.pem")" | sort -u | wc -l)"

# Negative cases: each must fail and leave lineage b active byte for byte and still served.
mkdir -p "$WORK/ca/mismatch" && cp "$WORK/ca/a/fullchain.pem" "$WORK/ca/mismatch/" && cp "$WORK/ca/b/privkey.pem" "$WORK/ca/mismatch/"
refute "negative: mismatched key refused" hook "$WORK/ca/mismatch"
check "negative: after mismatched key, active pair unchanged" "$(pair_of b)" "$(active)"
# A docker wrapper that fails one nginx command and passes everything else to the real docker.
cat > "$WORK/docker-failing" <<'SH'
#!/usr/bin/env bash
if [[ "$1" == exec && "$*" == *"nginx $FAIL_NGINX"* ]]; then echo "simulated failure" >&2; exit 1; fi
exec docker "$@"
SH
chmod 0755 "$WORK/docker-failing"
lineage c
for failing in "-t" "-s reload"; do
    refute "negative: nginx $failing failure refused" env AEGIS_DOCKER="$WORK/docker-failing" FAIL_NGINX="$failing" \
        RENEWED_LINEAGE="$WORK/ca/c" "$ROOT/deploy/cloud/certbot/deploy-hook.sh"
    check "negative: after nginx $failing failure, active pair unchanged" "$(pair_of b)" "$(active)"
    check "negative: after nginx $failing failure, served certificate = lineage b" "$(fp_of b)" "$(served)"
done
check "negative: failed versions removed (current + previous only)" "2" "$(find "$TLS_DIR/versions" -mindepth 1 -maxdepth 1 -type d | wc -l)"

# ---------------------------------------------------------------- https behaviour
write_env https 300
"${COMPOSE[@]}" up -d --no-deps --wait --force-recreate edge >/dev/null
check "http -> https redirect" "301 https://$HOST/workspace?x=1" \
    "$("${C[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "http://$HOST/workspace?x=1")"
check "ACME still served on :80 in https mode" "200" "$("${C[@]}" -o /dev/null -w '%{http_code}' "http://$HOST/.well-known/acme-challenge/ci-token")"
check "https: SPA proxied with X-Forwarded-Proto https" "200 stub proto=https host=$HOST uri=/workspace" \
    "$("${C[@]}" -o "$WORK/body" -w '%{http_code}' "https://$HOST/workspace") $(cat "$WORK/body")"
check "https: API path proxied" "200" "$("${C[@]}" -o /dev/null -w '%{http_code}' "https://$HOST/api/v1/health/ready")"
check "HSTS phase 300: max-age from .env" "strict-transport-security: max-age=300" "$(hsts)"
for path in /api/docs /api/docs/ /api/docs/oauth2-redirect /api/openapi.json '/api/openapi.json?x=1' \
            /api/%64ocs '/api/openapi%2Ejson' //api/docs /api/./docs /api/v1/../docs; do
    check "not public: $path" "404" "$("${C[@]}" --path-as-is -o /dev/null -w '%{http_code}' "https://$HOST$path")"
done
codes=""
for _ in $(seq 1 10); do codes+="$("${C[@]}" -o /dev/null -w '%{http_code}' -X POST "https://$HOST/api/v1/auth/login") "; done
if [[ "$codes" == *429* ]]; then ok "login rate limit returns 429 ($codes)"; else bad "login rate limit: $codes"; fi
check "unknown SNI refused" "000" "$(curl --noproxy "*" -s -k -o /dev/null -w '%{http_code}' --resolve "other.test:443:127.0.0.1" "https://other.test/" || true)"
check "unknown Host on :80 closed" "000" "$(curl --noproxy "*" -s -o /dev/null -w '%{http_code}' -H 'Host: 203.0.113.9' "http://127.0.0.1/" || true)"
check "TLS 1.1 refused" "000" "$("${C[@]}" -o /dev/null -w '%{http_code}' --tlsv1.1 --tls-max 1.1 "https://$HOST/" || true)"
write_env https not-a-number
"${COMPOSE[@]}" up -d --no-deps --wait --force-recreate edge >/dev/null
check "HSTS invalid value: no header" "" "$(hsts)"

# ---------------------------------------------------------------- container hardening
inspect="$(docker inspect aegis-edge)"
cat > "$WORK/hardening_check.py" <<'PY'
import json, sys
c = json.loads(sys.argv[1])[0]
work, templates = sys.argv[2] + "/", sys.argv[3] + "/edge/"
h, cfg = c["HostConfig"], c["Config"]
assert cfg["User"] == "101:101", cfg["User"]
assert h["ReadonlyRootfs"] is True
assert h["CapDrop"] == ["ALL"], h["CapDrop"]
assert "no-new-privileges:true" in h["SecurityOpt"]
assert h["Memory"] > 0 and h["NanoCpus"] > 0 and h["PidsLimit"] > 0
assert h["Privileged"] is False
ports = sorted(h["PortBindings"])
assert ports == ["8080/tcp", "8443/tcp"], ports
mounts = {m["Destination"]: m for m in c["Mounts"]}
assert all(not m["RW"] for d, m in mounts.items()), mounts
assert not any(d.startswith("/etc/letsencrypt") for d in mounts)
assert all(m["Source"].startswith((work, templates)) for m in mounts.values()), mounts
PY
verify "edge: uid 101, read-only, cap_drop ALL, no-new-privileges, limits, mounts only from \$WORK and the templates" \
    python3 "$WORK/hardening_check.py" "$inspect" "$WORK" "$ROOT/deploy/cloud"
check "frontend has no published ports" "" "$(docker inspect aegis-frontend -f '{{range $p, $b := .HostConfig.PortBindings}}{{$p}} {{end}}')"
check "edge processes run as uid 101" "101" "$(docker top aegis-edge -o pid,uid | awk "NR>1{print \$2}" | sort -u | xargs)"

if [[ "$FAILED" == 0 ]]; then echo "EDGE CHECK: ALL PASSED"; else echo "EDGE CHECK: FAILED"; "${COMPOSE[@]}" logs edge | tail -30; exit 1; fi
