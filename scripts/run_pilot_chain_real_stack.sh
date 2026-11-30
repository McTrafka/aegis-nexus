#!/usr/bin/env bash
# Pilot chain E2E against a REAL stack: PostgreSQL 17 + uvicorn API in throw-away containers,
# migrations 0001-0017, synthetic accounts (Modeler, Analyst, Admin), then scripts/pilot_chain_e2e.py:
# import -> publish model -> run -> Monte Carlo (fixed seed) -> paired comparison with a control
# -> publication, exports -> risk; then (issue #81) the result pages and exports in a real browser,
# including a result stored without the 0.18.0 fields; then (issue #83) scripts/pilot_dataset_chain_e2e.py:
# the operator grants the right for infrastructure_model to pilot-admin by its account id, synthetic CSV ->
# server checks -> import -> model -> Monte Carlo, refusals (ordinary Admin, Modeler, open finding, purpose,
# retention), the revocation of the right (new import and earlier commit refused) and, after switching the
# active organization, another organization (404); finally the asset source and the readiness card in a real
# browser. Then the KZ archive converter on a synthetic copy of the archive structure: four outputs through
# validate -> preview -> commit (scripts/kz_conversion_e2e.py). Nothing is mocked; data is synthetic.
# No worker, no LLM, no training.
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
PW_IMAGE=mcr.microsoft.com/playwright:v1.64.1-noble
ACCOUNTS="pilot-modeler:Modeler,pilot-analyst:Analyst,pilot-admin:Admin,pilot-admin2:Admin"
# issue #83: an Admin of a second organization (inactive until the cross-organization check)
FOREIGN_ACCOUNTS="pilot-foreign:Admin"
mkdir -p "$WORK" "$WORK/results"; WORK_ABS="$(cd "$WORK" && (pwd -W 2>/dev/null || pwd))"
cleanup() { docker rm -f "$API" "$PG" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
# Operator action of issue #83: grant / revoke the right for infrastructure_model to pilot-admin by its id.
grant_right() {
  local fn=aegis_grant_dataset_use
  [ "$1" = revoke ] && fn=aegis_revoke_dataset_use
  docker exec "$PG" psql -X -q -tA -v ON_ERROR_STOP=1 -U postgres -d aegis_e2e -c     "SELECT $fn((SELECT id FROM app_user WHERE username = 'pilot-admin'), 'infrastructure_model', 'Pilot chain: Project Lead decision 2026-11-29')"
}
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
  -e PYTHONPATH=backend/src -e AEGIS_E2E_WORK=/work -e AEGIS_E2E_ACCOUNTS="$ACCOUNTS" -e AEGIS_E2E_FOREIGN_ACCOUNTS="$FOREIGN_ACCOUNTS" \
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
if [ "$rc" = 0 ]; then
  # Issue #81: a result stored before 0.18.0 has no p05/p10 and no zero-impact share. Make one from the
  # reproducibility run (identical to the baseline) by removing exactly those fields in this throw-away
  # database, so that the browser check can see "нет данных" for it. Nothing else is changed.
  LEGACY="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1]))["legacy_run"])' "$WORK/pilot-runs.json")"
  [[ "$LEGACY" =~ ^[0-9a-f-]{36}$ ]] || { echo "FAIL: no legacy run id" >&2; exit 1; }
  docker exec "$PG" psql -X -q -v ON_ERROR_STOP=1 -U postgres -d aegis_e2e -c "UPDATE simulation_result SET result_document = result_document #- '{monte_carlo,zero_impact_share}' #- '{monte_carlo,zero_impact_iterations}' #- '{monte_carlo,quantiles,p05}' #- '{monte_carlo,quantiles,p10}' #- '{quantiles,p05}' #- '{quantiles,p10}' WHERE run_id = '$LEGACY'"     || { echo "FAIL: could not prepare the legacy result" >&2; exit 1; }
  echo "legacy result prepared (run $LEGACY: no p05/p10, no zero-impact share)"
  # Issue #83: the operator binds the right to one stable account by its id (Project Lead decision 2026-11-29).
  grant_right grant || { echo "FAIL: could not grant the right" >&2; exit 1; }
  docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
    -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_E2E_WORK=/work "$PY_IMAGE" python -I scripts/pilot_dataset_chain_e2e.py main || rc=$?
fi
if [ "$rc" = 0 ]; then
  grant_right revoke || { echo "FAIL: could not revoke the right" >&2; exit 1; }
  docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo     -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_E2E_WORK=/work "$PY_IMAGE" python -I scripts/pilot_dataset_chain_e2e.py revoked || rc=$?
fi
if [ "$rc" = 0 ]; then
  # Only one organization can be active (organization_single_active_uq): switch to the second one in this
  # throw-away database, check that it sees nothing of the first, and switch back.
  switch_org() {
    docker exec "$PG" psql -X -q -v ON_ERROR_STOP=1 -U postgres -d aegis_e2e \
      -c "UPDATE organization SET status = 'inactive' WHERE status = 'active'" \
      -c "UPDATE organization SET status = 'active' WHERE name = '$1'"
  }
  switch_org "E2E foreign synthetic org" || { echo "FAIL: could not switch the organization" >&2; exit 1; }
  docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
    -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_E2E_WORK=/work "$PY_IMAGE" python -I scripts/pilot_dataset_chain_e2e.py foreign || rc=$?
  switch_org "E2E synthetic org" || { echo "FAIL: could not switch the organization back" >&2; exit 1; }
  # granted again for the browser check (the readiness card offers the import only to this account)
  grant_right grant || { echo "FAIL: could not grant the right again" >&2; exit 1; }
  if [ "$rc" != 0 ]; then echo "---- API log (tail)" >&2; docker logs "$API" 2>&1 | tail -80 >&2; fi
fi
if [ "$rc" = 0 ]; then
  # KZ archive converter on a SYNTHETIC copy of the archive structure (no real archive row anywhere): generate and
  # convert inside the API container, then every output through validate -> preview -> commit (scripts/kz_conversion_e2e.py).
  docker exec "$API" sh -c 'rm -rf /work/kz && mkdir -p /work/kz && python backend/tests/kz_synthetic.py /work/kz/archive.zip >/dev/null     && python -m aegis_nexus.kz_infrastructure /work/kz/archive.zip /work/kz/out && chmod -R a+rX /work/kz' \n    || { echo "FAIL: KZ conversion" >&2; rc=1; }
  if [ "$rc" = 0 ]; then
    docker run --rm --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo       -e AEGIS_PILOT_API="http://$API:8000" -e AEGIS_E2E_WORK=/work "$PY_IMAGE" python -I scripts/kz_conversion_e2e.py || rc=$?
  fi
  if [ "$rc" != 0 ]; then echo "---- API log (tail)" >&2; docker logs "$API" 2>&1 | tail -80 >&2; fi
fi
if [ "$rc" = 0 ]; then
  # Browser check against the same real API (frontend production build, Playwright; nothing mocked).
  docker run --rm --network "$NET" -v "$ROOT/frontend:/src:ro" -v "$WORK_ABS:/work:ro" -v "$WORK_ABS/results:/app/test-results"     -e AEGIS_E2E_WORK=/work -e VITE_DEV_API_TARGET="http://$API:8000" -e E2E_BASE_URL=http://127.0.0.1:4173 "$PW_IMAGE" bash -c '
set -e
mkdir -p /app && cd /src && tar cf - --exclude=node_modules --exclude=test-results --exclude=dist . | tar xf - -C /app
cd /app && npm ci --no-audit --no-fund >/dev/null && npm run build >/dev/null
(npm run preview -- --host 127.0.0.1 >/tmp/preview.log 2>&1 &)
for i in $(seq 1 30); do curl -fsS -o /dev/null http://127.0.0.1:4173/ && break; sleep 1; done
npx playwright test -c playwright.real.config.ts e2e-real/pilot-result.spec.ts e2e-real/pilot-dataset-source.spec.ts
' || rc=$?
fi
# No ML training row may exist: the chains never train (the dataset part only imports an approved file).
TRAINING="$(docker exec "$PG" psql -U postgres -d aegis_e2e -tAc "select count(*) from ml_training_run")"
echo "ml_training_run rows: $TRAINING"
[ "$TRAINING" = 0 ] || { echo "FAIL: ml_training_run is not empty" >&2; rc=1; }
# (pilot_chain_e2e.py itself checks that no password or secret of the work directory is in its evidence.)
exit "$rc"
