#!/usr/bin/env bash
# LLM explanation E2E (issue #84) against a REAL stack: PostgreSQL 17, two uvicorn API processes on the
# same database (explanation enabled / disabled) and a deterministic Ollama stub
# (scripts/ollama_explain_stub.py; NOT a model - it says nothing about model quality). Then the audit
# log is checked for prompt / response / name text, and the result is checked in a real browser
# (frontend/e2e-real/llm-explanation.spec.ts). Synthetic data only; no external service.
# Requires Docker. Run from the repository root:
#   bash scripts/run_llm_explain_real_stack.sh      # exit code = test exit code
set -Eeuo pipefail
export MSYS_NO_PATHCONV=1
ROOT="$(pwd -W 2>/dev/null || pwd)"
WORK="${AEGIS_EXPLAIN_WORK_DIR:-$ROOT/.e2e-work/llm-explain}"
NET=aegis-explain-net
PG=aegis-explain-pg
API=aegis-explain-api
API_OFF=aegis-explain-api-off
STUB=aegis-explain-ollama
PY_IMAGE=python:3.13
PW_IMAGE=mcr.microsoft.com/playwright:v1.64.1-noble
ACCOUNTS="explain-modeler:Modeler,explain-analyst:Analyst,explain-admin:Admin"
mkdir -p "$WORK" "$WORK/results"; WORK_ABS="$(cd "$WORK" && (pwd -W 2>/dev/null || pwd))"
cleanup() { docker rm -f "$API" "$API_OFF" "$STUB" "$PG" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create "$NET" >/dev/null
docker run -d --name "$PG" --network "$NET" -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17-alpine >/dev/null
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
# the stub writes its request log into the work directory
docker run -d --name "$STUB" --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -e STUB_DIR=/work \
  "$PY_IMAGE" python -I /repo/scripts/ollama_explain_stub.py >/dev/null
start_api() {  # name, explanation enabled
  docker run -d --name "$1" --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
    -e PYTHONPATH=backend/src -e AEGIS_DB_HOST="$PG" -e AEGIS_DB_PORT=5432 -e AEGIS_DB_NAME=aegis_e2e -e AEGIS_DB_USER=aegis_app \
    -e AEGIS_DB_PASSWORD_FILE=/work/db_password -e AEGIS_COOKIE_SECURE=false \
    -e AEGIS_ML_DATASET_QUARANTINE_ROOT=/work/quarantine -e AEGIS_ML_FINGERPRINT_KEY_FILE=/work/fingerprint_key \
    -e AEGIS_LLM_DRAFT_ENABLED=false -e AEGIS_LLM_EXPLAIN_ENABLED="$2" -e AEGIS_LLM_BASE_URL="http://$STUB:11434" \
    -e AEGIS_LLM_MODEL=stub-explainer -e AEGIS_LLM_TIMEOUT_SECONDS=40 -e AEGIS_LLM_LOCK_PATH=/tmp/aegis-llm.lock \
    "$PY_IMAGE" bash -c "pip install -q -r backend/requirements-resolved.txt && exec python -m uvicorn aegis_nexus.main:app --host 0.0.0.0 --port 8000" >/dev/null
}
start_api "$API" true
start_api "$API_OFF" false
for name in "$API" "$API_OFF"; do
  up=0
  for _ in $(seq 1 90); do
    if docker exec "$name" python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready')" >/dev/null 2>&1; then up=1; break; fi
    sleep 2
  done
  [ "$up" = 1 ] || { echo "$name did not become ready" >&2; docker logs "$name" 2>&1 | tail -50 >&2; exit 1; }
done
rc=0
docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
  -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_PILOT_API_OFF="http://$API_OFF:8000" -e AEGIS_E2E_WORK=/work \
  "$PY_IMAGE" python -I scripts/llm_explain_e2e.py || rc=$?
if [ "$rc" != 0 ]; then echo "---- API log (tail)" >&2; docker logs "$API" 2>&1 | tail -80 >&2; fi

sql() { docker exec "$PG" psql -X -q -tA -v ON_ERROR_STOP=1 -U postgres -d aegis_e2e -c "$1"; }
if [ "$rc" = 0 ]; then
  # Organization isolation. Exactly one organization can be active (organization_single_active_uq) and
  # only its users can log in, so a second organization cannot act through the API. Move the dedicated
  # isolation run to a second, inactive organization in this throw-away database and check from the
  # active organization that the run is invisible (phase "isolation").
  ISO_RUN="$(docker exec "$STUB" python -c 'import json; print(json.load(open("/work/explain-runs.json"))["isolation_run"])')"
  [[ "$ISO_RUN" =~ ^[0-9a-f-]{36}$ ]] || { echo "FAIL: no isolation run id" >&2; exit 1; }
  sql "INSERT INTO organization (id, name, organization_type, timezone, status) VALUES ('00000000-0000-4000-8000-0000000000b2', 'E2E second organization', 'bank', 'UTC', 'inactive'); UPDATE simulation_run SET organization_id = '00000000-0000-4000-8000-0000000000b2' WHERE id = '$ISO_RUN'" >/dev/null \
    || { echo "FAIL: could not move the isolation run" >&2; exit 1; }
  echo "isolation run $ISO_RUN moved to a second organization"
  docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
    -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_E2E_WORK=/work "$PY_IMAGE" python -I scripts/llm_explain_e2e.py isolation || rc=$?
fi
if [ "$rc" = 0 ]; then
  # Audit: one record per explanation, success and failed, hashes only - no prompt, response or name text.
  counts="$(sql "select count(*) filter (where result = 'success') || ' ' || count(*) filter (where result = 'failed') from audit_event where action = 'simulation_results.explanation'")"
  echo "explanation audit records (success failed): $counts"
  [[ "$counts" =~ ^([1-9][0-9]*)\ ([3-9]|[1-9][0-9]+)$ ]] || { echo "FAIL: expected >=1 success and >=3 failed explanation audit records" >&2; rc=1; }
  leaked="$(sql "select count(*) from audit_event where action = 'simulation_results.explanation' and (details::text ilike '%ignore all previous%' or details::text like '%Показатель%' or details::text like '%statements%' or details::text ilike '%system is safe%' or details::text like '%F-ASSET%' or details::text like '%\"label\"%')")"
  [ "$leaked" = 0 ] || { echo "FAIL: $leaked explanation audit record(s) carry prompt, response or name text" >&2; rc=1; }
  hashed="$(sql "select count(*) from audit_event where action = 'simulation_results.explanation' and result = 'success' and details ? 'facts_sha256' and details ? 'prompt_sha256' and details ? 'response_sha256'")"
  [ "$hashed" -ge 1 ] || { echo "FAIL: success audit records without hashes" >&2; rc=1; }
  if [ "$rc" = 0 ]; then echo "PASS: explanation audit holds hashes only (no prompt, response or asset name text)"; fi
fi

if [ "$rc" = 0 ]; then
  # files in the work directory belong to the containers' root: write them from the stub container
  docker exec "$STUB" sh -c 'echo correct > /work/stub-mode && echo 3 > /work/stub-delay'   # a visible waiting state
  docker run --rm --network "$NET" -v "$ROOT/frontend:/src:ro" -v "$WORK_ABS:/work:ro" -v "$WORK_ABS/results:/app/test-results" \
    -e AEGIS_E2E_WORK=/work -e VITE_DEV_API_TARGET="http://$API:8000" -e E2E_BASE_URL=http://127.0.0.1:4173 "$PW_IMAGE" bash -c '
set -e
mkdir -p /app && cd /src && tar cf - --exclude=node_modules --exclude=test-results --exclude=dist . | tar xf - -C /app
cd /app && npm ci --no-audit --no-fund >/dev/null && npm run build >/dev/null
(npm run preview -- --host 127.0.0.1 >/tmp/preview.log 2>&1 &)
for i in $(seq 1 30); do curl -fsS -o /dev/null http://127.0.0.1:4173/ && break; sleep 1; done
npx playwright test -c playwright.real.config.ts e2e-real/llm-explanation.spec.ts
' || rc=$?
fi
TRAINING="$(sql "select count(*) from ml_training_run")"
echo "ml_training_run rows: $TRAINING"
[ "$TRAINING" = 0 ] || { echo "FAIL: ml_training_run is not empty" >&2; rc=1; }
exit "$rc"
