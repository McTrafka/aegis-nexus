#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
PYTHON_SCRIPT="$PROJECT_DIR/scripts/v05_import_smoke.py"
SAMPLE_JSON="$PROJECT_DIR/examples/import_v05/valid_infrastructure.json"

if [[ ! -f "$PYTHON_SCRIPT" || ! -f "$SAMPLE_JSON" ]]; then
    echo "ERROR: Smoke test files missing" >&2
    exit 1
fi

cleanup() {
    docker exec aegis-api sh -c \
      'rm -f /tmp/v05_import_smoke.py /tmp/v05_valid_infrastructure.json' \
      >/dev/null 2>&1 || true
}

trap cleanup EXIT

docker exec -i aegis-api sh -c \
  'umask 077; cat > /tmp/v05_import_smoke.py' \
  < "$PYTHON_SCRIPT"

docker exec -i aegis-api sh -c \
  'umask 077; cat > /tmp/v05_valid_infrastructure.json' \
  < "$SAMPLE_JSON"

docker exec -it \
  -e PYTHONDONTWRITEBYTECODE=1 \
  aegis-api python /tmp/v05_import_smoke.py
