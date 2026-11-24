#!/usr/bin/env bash
# Browser E2E of the external-dataset approval workflow against a REAL stack:
# PostgreSQL 17 + uvicorn backend (containers) + production frontend build + Playwright.
# Requires Docker. Synthetic data only; nothing is mocked. Run from the repository root.
#   bash scripts/run_e2e_real_stack.sh            # exit code = Playwright exit code
set -Eeuo pipefail
export MSYS_NO_PATHCONV=1
ROOT="$(pwd -W 2>/dev/null || pwd)"
WORK="${AEGIS_E2E_WORK_DIR:-$ROOT/.e2e-work}"
NET=aegis-e2e-net
PG=aegis-e2e-pg
API=aegis-e2e-api
PW_IMAGE=mcr.microsoft.com/playwright:v1.64.1-noble
mkdir -p "$WORK" "$WORK/results"; WORK_ABS="$(cd "$WORK" && (pwd -W 2>/dev/null || pwd))"
cleanup() { docker rm -f "$API" "$PG" >/dev/null 2>&1 || true; docker network rm "$NET" >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create "$NET" >/dev/null
docker run -d --name "$PG" --network "$NET" -e POSTGRES_HOST_AUTH_METHOD=trust postgres:17-alpine >/dev/null
# The image first runs a temporary socket-only server during initdb; pg_isready passes on it.
# Poll a real query over TCP instead: only the final server listens on 127.0.0.1.
PG_UP=0
for _ in $(seq 1 60); do
  if docker exec "$PG" psql -h 127.0.0.1 -U postgres -tAc "select 1" >/dev/null 2>&1; then PG_UP=1; break; fi
  sleep 1
done
[ "$PG_UP" = 1 ] || { echo "PostgreSQL did not become ready in 60 s" >&2; docker logs "$PG" >&2 || true; exit 1; }
docker exec "$PG" psql -U postgres -tAc "select 'PostgreSQL ' || current_setting('server_version')"
PYRUN=(docker run --rm --network "$NET" -v "$ROOT:/repo" -v "$WORK_ABS:/work" -w /repo
  -e PYTHONPATH=backend/src -e AEGIS_E2E_WORK=/work -e "AEGIS_E2E_ADMIN_DSN=host=$PG port=5432 user=postgres dbname=postgres" python:3.13)
"${PYRUN[@]}" bash -c "pip install -q -r backend/requirements-resolved.txt && python scripts/e2e_real_stack_bootstrap.py"
docker run -d --name "$API" --network "$NET" -v "$ROOT:/repo:ro" -v "$WORK_ABS:/work" -w /repo \
  -e PYTHONPATH=backend/src -e AEGIS_DB_HOST="$PG" -e AEGIS_DB_PORT=5432 -e AEGIS_DB_NAME=aegis_e2e -e AEGIS_DB_USER=aegis_app \
  -e AEGIS_DB_PASSWORD_FILE=/work/db_password -e AEGIS_COOKIE_SECURE=false \
  -e AEGIS_ML_DATASET_QUARANTINE_ROOT=/work/quarantine -e AEGIS_ML_FINGERPRINT_KEY_FILE=/work/fingerprint_key \
  python:3.13 bash -c "pip install -q -r backend/requirements-resolved.txt && exec python -m uvicorn aegis_nexus.main:app --host 0.0.0.0 --port 8000" >/dev/null
for _ in $(seq 1 90); do
  docker exec "$API" python -c "import urllib.request,sys;urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready')" >/dev/null 2>&1 && break; sleep 2
done
docker exec "$API" python -c "import urllib.request;print('API ready:', urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/ready').read().decode())"
# Frontend is copied into the container (host node_modules are never touched).
docker run --rm --network "$NET" -v "$ROOT/frontend:/src:ro" -v "$WORK_ABS:/work:ro" -v "$WORK_ABS/results:/app/test-results" -e AEGIS_E2E_WORK=/work \
  -e VITE_DEV_API_TARGET="http://$API:8000" -e E2E_BASE_URL=http://127.0.0.1:4173 "$PW_IMAGE" bash -c '
set -e
mkdir -p /app && cd /src && tar cf - --exclude=node_modules --exclude=test-results --exclude=dist --exclude=test-results . | tar xf - -C /app
cd /app && npm ci --no-audit --no-fund >/dev/null && npm run build >/dev/null
(npm run preview -- --host 127.0.0.1 >/tmp/preview.log 2>&1 &)
for i in $(seq 1 30); do curl -fsS -o /dev/null http://127.0.0.1:4173/ && break; sleep 1; done
npx playwright test -c playwright.real.config.ts
'
