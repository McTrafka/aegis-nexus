#!/usr/bin/env bash
# Pilot chain E2E against a REAL stack: PostgreSQL 17 + uvicorn API in throw-away containers,
# migrations 0001-0014, synthetic accounts (Modeler, Analyst, Admin), then scripts/pilot_chain_e2e.py:
# import -> publish model -> run -> Monte Carlo (fixed seed) -> paired comparison with a control
# -> publication, exports -> risk. Nothing is mocked; data is synthetic. No worker, no LLM.
# Requires Docker. Run from the repository root:
#   bash scripts/run_pilot_chain_real_stack.sh      # exit code = test exit code
# Evidence: $AEGIS_PILOT_WORK_DIR/pilot-chain-evidence.json (default .e2e-work/pilot).
set -Eeuo pipefail
export MSYS_NO_PATHCONV=1
ROOT="$(pwd -W 2>/dev/null || pwd)"
WORK="${AEGIS_PILOT_WORK_DIR:-$ROOT/.e2e-work/pilot}"
NET=aegis-pilot-net
PG=aegis-pilot-pg
API=aegis-pilot-api
PY_IMAGE=python:3.13
ACCOUNTS="pilot-modeler:Modeler,pilot-analyst:Analyst,pilot-admin:Admin"
mkdir -p "$WORK"; WORK_ABS="$(cd "$WORK" && (pwd -W 2>/dev/null || pwd))"
cleanup() { docker rm -f "$API" "$PG" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create "$NET" >/dev/null
docker run -d --name "$PG" --network "$NET" -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17-alpine >/dev/null
PG_UP=0
for _ in $(seq 1 60); do
  if docker exec "$PG" psql -h 127.0.0.1 -U postgres -tAc "select 1" >/dev/null 2>&1; then PG_UP=1; break; fi
  sleep 1
done
[ "$PG_UP" = 1 ] || { echo "PostgreSQL did not become ready in 60 s" >&2; docker logs "$PG" >&2 || true; exit 1; }
docker exec "$PG" psql -U postgres -tAc "select 'PostgreSQL ' || current_setting('server_version')"
docker run --rm --network "$NET" -v "$ROOT:/repo" -v "$WORK_ABS:/work" -w /repo \
  -e PYTHONPATH=backend/src -e AEGIS_E2E_WORK=/work -e AEGIS_E2E_ACCOUNTS="$ACCOUNTS" \
  -e "AEGIS_E2E_ADMIN_DSN=host=$PG port=5432 user=postgres dbname=postgres" "$PY_IMAGE" \
  bash -c "pip install -q -r backend/requirements-resolved.txt && python scripts/e2e_real_stack_bootstrap.py"
docker run -d --name "$API" --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
  -e PYTHONPATH=backend/src -e AEGIS_DB_HOST="$PG" -e AEGIS_DB_PORT=5432 -e AEGIS_DB_NAME=aegis_e2e -e AEGIS_DB_USER=aegis_app \
  -e AEGIS_DB_PASSWORD_FILE=/work/db_password -e AEGIS_COOKIE_SECURE=false \
  -e AEGIS_ML_DATASET_QUARANTINE_ROOT=/work/quarantine -e AEGIS_ML_FINGERPRINT_KEY_FILE=/work/fingerprint_key \
  -e AEGIS_LLM_DRAFT_ENABLED=false \
  "$PY_IMAGE" bash -c "pip install -q -r backend/requirements-resolved.txt && exec python -m uvicorn aegis_nexus.main:app --host 0.0.0.0 --port 8000" >/dev/null
API_UP=0
for _ in $(seq 1 90); do
  if docker exec "$API" python -c "import urllib.request;urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready')" >/dev/null 2>&1; then API_UP=1; break; fi
  sleep 2
done
[ "$API_UP" = 1 ] || { echo "API did not become ready" >&2; docker logs "$API" 2>&1 | tail -50 >&2; exit 1; }
rc=0
docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
  -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_E2E_WORK=/work "$PY_IMAGE" python -I scripts/pilot_chain_e2e.py || rc=$?
if [ "$rc" != 0 ]; then echo "---- API log (tail)" >&2; docker logs "$API" 2>&1 | tail -80 >&2; fi
# No ML training row may exist: the chain never touches ML or external datasets.
TRAINING="$(docker exec "$PG" psql -U postgres -d aegis_e2e -tAc "select count(*) from ml_training_run")"
echo "ml_training_run rows: $TRAINING"
[ "$TRAINING" = 0 ] || { echo "FAIL: ml_training_run is not empty" >&2; rc=1; }
# (pilot_chain_e2e.py itself checks that no password or secret of the work directory is in its evidence.)
exit "$rc"
