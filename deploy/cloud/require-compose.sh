#!/usr/bin/env bash
# AEGIS NEXUS cloud demo: refuse Docker Compose versions without the `!reset` YAML tag.
# compose.cloud.yaml removes the published ports of api and frontend with `ports: !reset []`
# (Compose >= 2.24.0). An older Compose would keep the 192.168.1.192 bindings of
# compose.backend.yaml, so the overlay must never be used with it.
#   deploy/cloud/require-compose.sh        exit 0 and print the version, or exit 1
set -Eeuo pipefail

MIN_VERSION="2.24.0"
version="$(docker compose version --short 2>/dev/null || true)"
version="${version#v}"
[[ "$version" =~ ^[0-9]+\.[0-9]+\.[0-9]+ ]] || { echo "ERROR: Docker Compose v2 plugin not found" >&2; exit 1; }
lowest="$(printf '%s\n%s\n' "$MIN_VERSION" "${BASH_REMATCH[0]}" | sort -V | head -1)"
if [[ "$lowest" != "$MIN_VERSION" ]]; then
    echo "ERROR: Docker Compose $version is older than $MIN_VERSION (no !reset support)" >&2
    exit 1
fi
echo "Docker Compose $version (>= $MIN_VERSION)"
