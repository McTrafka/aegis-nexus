#!/usr/bin/env bash
set -Eeuo pipefail

# Runs the backend test suite inside the built API image, as install_v14.sh does
# on the server and CI does after building the image.
#
#   scripts/run_v14_server_tests.sh <api-image> <release-tree>
#
# <release-tree> is an exported release tree (git archive), mounted read-only.
# Runtime packages come from the image under test; only the test-only extras of
# backend/requirements-dev.txt are installed into the temporary /tmp, pinned by
# backend/requirements-resolved.txt, and they must be pure Python so that they
# cannot shadow the image's compiled packages. /tmp stays exec (PR #25) so the
# run also works where the host /tmp is noexec.

IMAGE="${1:?usage: run_v14_server_tests.sh <api-image> <release-tree>}"
TREE="$(cd "${2:?usage: run_v14_server_tests.sh <api-image> <release-tree>}" && pwd)"

docker run --rm \
    --network bridge \
    --read-only \
    --tmpfs /tmp:rw,exec,nosuid,nodev,size=256m,mode=1777 \
    --cap-drop ALL \
    --security-opt no-new-privileges:true \
    --volume "$TREE:/src:ro,Z" \
    --entrypoint sh \
    "$IMAGE" \
    -c '
      grep -vE "^[[:space:]]*(-r|#|$)" /src/backend/requirements-dev.txt > /tmp/test-requirements.txt &&
      python -m pip install --disable-pip-version-check --no-cache-dir --quiet \
        --target /tmp/testdeps --constraint /src/backend/requirements-resolved.txt \
        -r /tmp/test-requirements.txt >/tmp/test-install.log 2>&1 \
        || { tail -5 /tmp/test-install.log; exit 1; } &&
      if find /tmp/testdeps -name "*.so" -print -quit | grep -q .; then
        echo "test-only dependencies contain native modules; refusing to shadow image packages"; exit 1;
      fi &&
      cd /tmp &&
      PYTHONPATH=/app/src:/tmp/testdeps python -m pytest -q -p no:cacheprovider /src/backend/tests &&
      PYTHONPATH=/app/src:/tmp/testdeps python /src/scripts/check_openapi_contract.py &&
      PYTHONPATH=/app/src:/tmp/testdeps python /src/scripts/export_frontend_permissions.py --check
    '
