#!/usr/bin/env bash
set -u

PROJECT_DIR="${AEGIS_PROJECT_DIR:-/opt/aegis-nexus}"
PYTHON_SCRIPT="$PROJECT_DIR/scripts/v06_lifecycle_smoke.py"

if [[ ! -f "$PYTHON_SCRIPT" ]]; then
    echo "ERROR: V06 smoke-test file is missing" >&2
    exit 1
fi

cleanup() {
    docker exec aegis-api sh -c 'rm -f /tmp/v06_lifecycle_smoke.py' \
      >/dev/null 2>&1 || true
}
trap cleanup EXIT

docker exec -i aegis-api sh -c \
  'cat > /tmp/v06_lifecycle_smoke.py' < "$PYTHON_SCRIPT" || exit 1

docker exec -it aegis-api python /tmp/v06_lifecycle_smoke.py
