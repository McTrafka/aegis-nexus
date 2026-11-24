#!/usr/bin/env bash
# AEGIS NEXUS cloud demo — runtime check of the edge proxy (CI; needs root/sudo and Docker).
# Runs the edge service exactly as compose.cloud.yaml defines it (image, user, read-only FS,
# capabilities, limits, published ports, mounts under /var/lib/aegis-nexus) against a stub
# frontend, with a throw-away self-signed certificate installed by the real certbot deploy hook.
#   sudo deploy/cloud/ci/edge-check.sh
# It never uses real secrets and removes its containers and directories at the end.
set -Eeuo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"
HOST="demo.aegis.test"
WORK="$(mktemp -d)"
STATE=/var/lib/aegis-nexus
PROJECT="aegis-edge-ci"
FAILED=0
COMPOSE=(docker compose --project-name "$PROJECT" --project-directory "$ROOT" --env-file "$WORK/env"
         -f "$ROOT/compose.yaml" -f "$ROOT/compose.backend.yaml" -f "$ROOT/compose.cloud.yaml"
         -f "$ROOT/deploy/cloud/ci/compose.edge-test.yaml")

[[ "$(id -u)" == 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
cleanup() {
    "${COMPOSE[@]}" down --remove-orphans --timeout 5 >/dev/null 2>&1 || true
    rm -rf "$WORK" "$STATE/acme-webroot" "$STATE/edge-tls"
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

"$ROOT/deploy/cloud/require-compose.sh"

write_env() {
    cat > "$WORK/env" <<ENV
POSTGRES_DB=aegis_ci
POSTGRES_USER=aegis_ci
AEGIS_PUBLIC_HOSTNAME=$HOST
AEGIS_EDGE_MODE=$1
AEGIS_EDGE_HSTS_MAX_AGE=$2
AEGIS_EDGE_BIND_IPV4=127.0.0.1
ENV
}

# Throw-away CA + server certificate for $HOST (never a real key).
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj "/CN=AEGIS CI test CA" \
    -keyout "$WORK/ca.key" -out "$WORK/ca.pem" 2>/dev/null
openssl req -newkey rsa:2048 -nodes -subj "/CN=$HOST" -keyout "$WORK/lineage-key.pem" \
    -out "$WORK/req.csr" 2>/dev/null
printf 'subjectAltName=DNS:%s\n' "$HOST" > "$WORK/san.ext"
openssl x509 -req -in "$WORK/req.csr" -CA "$WORK/ca.pem" -CAkey "$WORK/ca.key" -CAcreateserial \
    -days 1 -extfile "$WORK/san.ext" -out "$WORK/leaf.pem" 2>/dev/null
mkdir -p "$WORK/lineage"
cat "$WORK/leaf.pem" "$WORK/ca.pem" > "$WORK/lineage/fullchain.pem"
cp "$WORK/lineage-key.pem" "$WORK/lineage/privkey.pem"

install -d -m 0755 "$STATE" "$STATE/acme-webroot/.well-known/acme-challenge"
echo "ci-token-content" > "$STATE/acme-webroot/.well-known/acme-challenge/ci-token"
chmod -R a+rX "$STATE/acme-webroot"

# ---------------------------------------------------------------- overlay config
write_env https 300
config="$("${COMPOSE[@]}" config --format json)"
cat > "$WORK/config_check.py" <<'PY'
import json, sys
c = json.loads(sys.argv[1])["services"]
published = {name: s.get("ports", []) for name, s in c.items() if s.get("ports")}
assert set(published) == {"edge"}, published
assert sorted((p["published"], p["target"]) for p in published["edge"]) == [("443", 8443), ("80", 8080)], published
assert c["api"]["environment"]["AEGIS_COOKIE_SECURE"] == "true"
assert c["api"]["environment"]["AEGIS_ML_WORKER_ENABLED"] == "false"
assert c["api"]["environment"]["AEGIS_LLM_DRAFT_ENABLED"] == "false"
assert "ollama" not in c and "ml-worker" not in c
PY
verify "compose config: only edge publishes ports (80->8080, 443->8443)" python3 "$WORK/config_check.py" "$config"

# ---------------------------------------------------------------- bootstrap mode
write_env bootstrap 0
"${COMPOSE[@]}" up -d --no-deps --wait frontend edge >/dev/null
check "bootstrap: ACME challenge" "200 ci-token-content" \
    "$(curl --noproxy "*" -s -o "$WORK/body" -w '%{http_code}' --resolve "$HOST:80:127.0.0.1" "http://$HOST/.well-known/acme-challenge/ci-token") $(cat "$WORK/body")"
check "bootstrap: application not served over HTTP" "503" \
    "$(curl --noproxy "*" -s -o /dev/null -w '%{http_code}' --resolve "$HOST:80:127.0.0.1" "http://$HOST/")"
check "bootstrap: nothing on :443" "000" \
    "$(curl --noproxy "*" -s -o /dev/null -w '%{http_code}' --max-time 5 --resolve "$HOST:443:127.0.0.1" "https://$HOST/" || true)"

# ---------------------------------------------------------------- certificate via the deploy hook
RENEWED_LINEAGE="$WORK/lineage" "$ROOT/deploy/cloud/certbot/deploy-hook.sh"
check "edge-tls dir" "700 101:101" "$(stat -c '%a %u:%g' "$STATE/edge-tls")"
check "privkey.pem" "400 101:101" "$(stat -c '%a %u:%g' "$STATE/edge-tls/privkey.pem")"
check "fullchain.pem" "444 101:101" "$(stat -c '%a %u:%g' "$STATE/edge-tls/fullchain.pem")"
# A key that does not match is refused and the installed pair stays.
openssl req -newkey rsa:2048 -nodes -subj "/CN=other" -keyout "$WORK/other.key" -out /dev/null 2>/dev/null
mkdir -p "$WORK/bad" && cp "$WORK/lineage/fullchain.pem" "$WORK/bad/" && cp "$WORK/other.key" "$WORK/bad/privkey.pem"
before="$(sha256sum "$STATE/edge-tls/privkey.pem")"
if RENEWED_LINEAGE="$WORK/bad" "$ROOT/deploy/cloud/certbot/deploy-hook.sh" >/dev/null 2>&1; then
    bad "deploy hook accepted a mismatched key"
else
    check "mismatched key refused, pair unchanged" "$before" "$(sha256sum "$STATE/edge-tls/privkey.pem")"
fi

# ---------------------------------------------------------------- https mode
write_env https 300
"${COMPOSE[@]}" up -d --no-deps --wait --force-recreate edge >/dev/null
verify "nginx -t on the substituted HTTPS config with the test certificate" docker exec aegis-edge nginx -t -q
verify "envsubst: hostname substituted" docker exec aegis-edge grep -q "server_name $HOST;" /etc/nginx/conf.d/edge.conf
# shellcheck disable=SC2016 # the literal nginx variable $host must survive envsubst
verify "envsubst: nginx variables untouched" docker exec aegis-edge grep -qF 'proxy_set_header Host $host;' /etc/nginx/conf.d/edge.conf

C=(curl --noproxy "*" -s --cacert "$WORK/ca.pem" --resolve "$HOST:443:127.0.0.1" --resolve "$HOST:80:127.0.0.1")
check "http -> https redirect" "301 https://$HOST/workspace?x=1" \
    "$("${C[@]}" -o /dev/null -w '%{http_code} %{redirect_url}' "http://$HOST/workspace?x=1")"
check "ACME still served on :80 in https mode" "200" "$("${C[@]}" -o /dev/null -w '%{http_code}' "http://$HOST/.well-known/acme-challenge/ci-token")"
check "https: SPA proxied with X-Forwarded-Proto https" "200 stub proto=https host=$HOST uri=/workspace" \
    "$("${C[@]}" -o "$WORK/body" -w '%{http_code}' "https://$HOST/workspace") $(cat "$WORK/body")"
check "https: API path proxied" "200" "$("${C[@]}" -o /dev/null -w '%{http_code}' "https://$HOST/api/v1/health/ready")"
check "HSTS max-age from .env" "strict-transport-security: max-age=300" \
    "$("${C[@]}" -D - -o /dev/null "https://$HOST/" | tr -d '\r' | grep -i '^strict-transport-security' | tr '[:upper:]' '[:lower:]')"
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

# ---------------------------------------------------------------- container hardening
inspect="$(docker inspect aegis-edge)"
cat > "$WORK/hardening_check.py" <<'PY'
import json, sys
c = json.loads(sys.argv[1])[0]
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
PY
verify "edge: uid 101, read-only, cap_drop ALL, no-new-privileges, limits" python3 "$WORK/hardening_check.py" "$inspect"
check "frontend has no published ports" "" "$(docker inspect aegis-frontend -f '{{range $p, $b := .HostConfig.PortBindings}}{{$p}} {{end}}')"
check "edge processes run as uid 101" "101" "$(docker top aegis-edge -o pid,uid | awk "NR>1{print \$2}" | sort -u | xargs)"

if [[ "$FAILED" == 0 ]]; then echo "EDGE CHECK: ALL PASSED"; else echo "EDGE CHECK: FAILED"; "${COMPOSE[@]}" logs edge | tail -30; exit 1; fi
