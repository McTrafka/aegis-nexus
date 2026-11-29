#!/usr/bin/env bash
# Issue #93 E2E against a REAL stack: PostgreSQL 17, the uvicorn API and the worker process
# (python -m aegis_nexus.ml_worker as aegis_worker) in throw-away containers, migrations 0001-0017.
# The worker container is attached ONLY to an internal Docker network without internet (the worker refuses
# to start otherwise); its Python packages are installed beforehand into the work directory.
#   1. scripts/pilot_chain_e2e.py: synthetic model -> four completed simulation runs (no training);
#   2. operator steps: experimental_ml granted to pilot-admin by its account id, database switch on;
#   3. scripts/experimental_training_e2e.py main: synthetic_only regression before and after, synthetic CSV ->
#      checks -> mapping of the holder -> preparation in the worker -> training in the worker ->
#      experimental_external, refusals of an ordinary Admin and a Modeler, same seed = same artifact;
#   4. revoked (operator revokes the right) and switched_off (database switch off) phases;
#   5. the experimental result and its label in a real browser (frontend production build, Playwright);
#   6. database checks: every run experimental_external, every model and prediction synthetic_only.
# Nothing is mocked; data is synthetic. No deploy, no grant on any server.
# Requires Docker. Run from the repository root:
#   bash scripts/run_experimental_training_real_stack.sh      # exit code = test exit code
# Evidence: $AEGIS_EXP_WORK_DIR/experimental-training-evidence-*.json (default .e2e-work/experimental).
set -Eeuo pipefail
export MSYS_NO_PATHCONV=1
ROOT="$(pwd -W 2>/dev/null || pwd)"
WORK="${AEGIS_EXP_WORK_DIR:-$ROOT/.e2e-work/experimental}"
NET=aegis-exp-net
INTERNAL=aegis-exp-internal
PG=aegis-exp-pg
API=aegis-exp-api
WORKER=aegis-exp-worker
PY_IMAGE=python:3.13
PW_IMAGE=mcr.microsoft.com/playwright:v1.64.1-noble
ACCOUNTS="pilot-modeler:Modeler,pilot-analyst:Analyst,pilot-admin:Admin,pilot-admin2:Admin"
mkdir -p "$WORK" "$WORK/results"; WORK_ABS="$(cd "$WORK" && (pwd -W 2>/dev/null || pwd))"
cleanup() {
  docker rm -f "$WORKER" "$API" "$PG" >/dev/null 2>&1 || true
  docker network rm "$NET" "$INTERNAL" >/dev/null 2>&1 || true
}
trap cleanup EXIT
cleanup
psql_e2e() { docker exec "$PG" psql -X -q -tA -v ON_ERROR_STOP=1 -U postgres -d aegis_e2e -c "$1"; }
# Operator actions of issue #93 (never the application): the right by account id, the database switch.
operator() {
  case "$1" in
    grant)  psql_e2e "SELECT aegis_grant_dataset_use((SELECT id FROM app_user WHERE username = 'pilot-admin'), 'experimental_ml', 'E2E: Project Lead decision 2026-11-29')" ;;
    revoke) psql_e2e "SELECT aegis_revoke_dataset_use((SELECT id FROM app_user WHERE username = 'pilot-admin'), 'experimental_ml', 'E2E: revocation check of issue 93')" ;;
    on)     psql_e2e "SELECT aegis_set_external_training(true, 'E2E: experimental training on')" ;;
    off)    psql_e2e "SELECT aegis_set_external_training(false, 'E2E: experimental training off')" ;;
  esac
}
run_script() {
  docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
    -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_E2E_WORK=/work "$PY_IMAGE" python -I "$@"
}
logs() { echo "---- API log (tail)" >&2; docker logs "$API" 2>&1 | tail -60 >&2; echo "---- worker log (tail)" >&2; docker logs "$WORKER" 2>&1 | tail -60 >&2; }

docker network create "$NET" >/dev/null
docker network create --internal "$INTERNAL" >/dev/null
docker run -d --name "$PG" --network "$NET" -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17-alpine >/dev/null
docker network connect "$INTERNAL" "$PG"
PG_UP=0
for _ in $(seq 1 60); do
  if docker exec "$PG" psql -h 127.0.0.1 -U postgres -tAc "select 1" >/dev/null 2>&1; then PG_UP=1; break; fi
  sleep 1
done
[ "$PG_UP" = 1 ] || { echo "PostgreSQL did not become ready in 60 s" >&2; exit 1; }
docker exec "$PG" psql -U postgres -tAc "select 'PostgreSQL ' || current_setting('server_version')"
docker run --rm --network "$NET" -v "$ROOT:/repo" -v "$WORK_ABS:/work" -w /repo \
  -e PYTHONPATH=backend/src -e AEGIS_E2E_WORK=/work -e AEGIS_E2E_ACCOUNTS="$ACCOUNTS" \
  -e "AEGIS_E2E_ADMIN_DSN=host=$PG port=5432 user=postgres dbname=postgres" "$PY_IMAGE" \
  bash -c "pip install -q -r backend/requirements-resolved.txt && python scripts/e2e_real_stack_bootstrap.py"
# Test-only worker activation: packages for the offline worker, a split key, LOGIN for aegis_worker.
docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo "$PY_IMAGE" bash -c '
set -e
pip install -q --target /work/pydeps -r backend/requirements-resolved.txt
python - <<PY
import os, secrets
for name in ("split_key", "worker_password"):
    path = f"/work/{name}"
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(secrets.token_hex(32))
    os.chmod(path, 0o600)
PY
'
KEY_ID="$(docker run --rm -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work:ro" -w /repo -e PYTHONPATH=/work/pydeps:backend/src "$PY_IMAGE" \
  python -c "from aegis_nexus.ml_prepare.split import split_key_id; print(split_key_id(open('/work/split_key','rb').read().strip()))")"
[[ "$KEY_ID" =~ ^[0-9a-f]{64}$ ]] || { echo "FAIL: no split key id" >&2; exit 1; }
psql_e2e "ALTER ROLE aegis_worker LOGIN PASSWORD '$(cat "$WORK/worker_password")'" >/dev/null
COMMON=(-e PYTHONPATH=/work/pydeps:backend/src -e AEGIS_DB_HOST="$PG" -e AEGIS_DB_PORT=5432 -e AEGIS_DB_NAME=aegis_e2e
        -e AEGIS_COOKIE_SECURE=false -e AEGIS_ML_DATASET_QUARANTINE_ROOT=/work/quarantine
        -e AEGIS_ML_FINGERPRINT_KEY_FILE=/work/fingerprint_key -e AEGIS_LLM_DRAFT_ENABLED=false
        -e AEGIS_ML_WORKER_ENABLED=true -e AEGIS_ML_SPLIT_KEY_ID="$KEY_ID" -e AEGIS_ML_EXTERNAL_TRAINING_ENABLED=true)
docker run -d --name "$API" --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo "${COMMON[@]}" \
  -e AEGIS_DB_USER=aegis_app -e AEGIS_DB_PASSWORD_FILE=/work/db_password \
  "$PY_IMAGE" python -m uvicorn aegis_nexus.main:app --host 0.0.0.0 --port 8000 >/dev/null
docker run -d --name "$WORKER" --network "$INTERNAL" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo "${COMMON[@]}" \
  -e AEGIS_DB_USER=aegis_worker -e AEGIS_DB_PASSWORD_FILE=/work/worker_password \
  -e AEGIS_ML_SPLIT_KEY_FILE=/work/split_key -e AEGIS_ML_WORKER_POLL_SECONDS=1 -e AEGIS_ML_WORKER_HEARTBEAT_SECONDS=5 \
  "$PY_IMAGE" python -m aegis_nexus.ml_worker >/dev/null
API_UP=0
for _ in $(seq 1 90); do
  if docker exec "$API" python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready')" >/dev/null 2>&1; then API_UP=1; break; fi
  sleep 2
done
[ "$API_UP" = 1 ] || { echo "API did not become ready" >&2; logs; exit 1; }
sleep 3
[ "$(docker inspect -f '{{.State.Running}}' "$WORKER")" = true ] || { echo "FAIL: the worker did not start (network isolation or configuration)" >&2; logs; exit 1; }
docker logs "$WORKER" 2>&1 | grep -q "split key id $KEY_ID" || { echo "FAIL: the worker did not report its split key id" >&2; logs; exit 1; }
echo "worker running on the internal network only (split key id $KEY_ID)"

rc=0
run_script scripts/pilot_chain_e2e.py || rc=$?
if [ "$rc" = 0 ]; then
  operator grant >/dev/null && operator on >/dev/null || { echo "FAIL: operator steps" >&2; exit 1; }
  run_script scripts/experimental_training_e2e.py main || rc=$?
fi
if [ "$rc" = 0 ]; then
  operator revoke >/dev/null
  run_script scripts/experimental_training_e2e.py revoked || rc=$?
  operator grant >/dev/null
fi
if [ "$rc" = 0 ]; then
  operator off >/dev/null
  run_script scripts/experimental_training_e2e.py switched_off || rc=$?
  operator on >/dev/null
fi
if [ "$rc" = 0 ]; then
  docker run --rm --network "$NET" -v "$ROOT/frontend:/src:ro" -v "$WORK_ABS:/work:ro" -v "$WORK_ABS/results:/app/test-results" \
    -e AEGIS_E2E_WORK=/work -e VITE_DEV_API_TARGET="http://$API:8000" -e E2E_BASE_URL=http://127.0.0.1:4173 "$PW_IMAGE" bash -c '
set -e
mkdir -p /app && cd /src && tar cf - --exclude=node_modules --exclude=test-results --exclude=dist . | tar xf - -C /app
cd /app && npm ci --no-audit --no-fund >/dev/null && npm run build >/dev/null
(npm run preview -- --host 127.0.0.1 >/tmp/preview.log 2>&1 &)
for i in $(seq 1 30); do curl -fsS -o /dev/null http://127.0.0.1:4173/ && break; sleep 1; done
npx playwright test -c playwright.real.config.ts e2e-real/experimental-training.spec.ts
' || rc=$?
fi
[ "$rc" = 0 ] || logs
# Database checks (read-only): the experimental runs and the untouched synthetic registry.
RUNS="$(psql_e2e "SELECT count(*) FILTER (WHERE status = 'succeeded') || '/' || count(*) || '/' || count(*) FILTER (WHERE validation_status <> 'experimental_external') FROM ml_training_run")"
MODELS="$(psql_e2e "SELECT count(*) || '/' || count(*) FILTER (WHERE validation_status <> 'synthetic_only') FROM ml_model_version")"
PREDICTIONS="$(psql_e2e "SELECT count(*) || '/' || count(*) FILTER (WHERE validation_status <> 'synthetic_only') FROM ml_prediction")"
echo "ml_training_run succeeded/total/not experimental_external: $RUNS"
echo "ml_model_version total/not synthetic_only: $MODELS; ml_prediction total/not synthetic_only: $PREDICTIONS"
[ "$rc" != 0 ] || [ "$RUNS" = "2/2/0" ] || { echo "FAIL: expected two succeeded experimental_external runs" >&2; rc=1; }
[ "${MODELS#*/}" = 0 ] && [ "${PREDICTIONS#*/}" = 0 ] || { echo "FAIL: a model or prediction is not synthetic_only" >&2; rc=1; }
SUCCEEDED="$(docker logs "$WORKER" 2>&1 | grep -c 'training run .* -> succeeded' || true)"
echo "worker log: $SUCCEEDED training runs succeeded"
if docker logs "$WORKER" 2>&1 | grep -q Traceback; then echo "FAIL: the worker logged a traceback" >&2; rc=1; fi
exit "$rc"
