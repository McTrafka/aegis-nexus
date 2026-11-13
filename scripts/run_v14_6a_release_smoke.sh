#!/usr/bin/env bash
set -Eeuo pipefail

# V14.6a release smoke, run on the server after install_v14_6a.sh:
#   1. read-only database checks (scripts/v14_6a_release_checks.sql) inside
#      aegis-postgres, in a READ ONLY transaction;
#   2. HTTP smoke (scripts/v14_6a_release_smoke.py) through the frontend proxy.
#
#   AEGIS_SMOKE_USER=<admin-or-analyst> AEGIS_SMOKE_EXPECT_APPROVED=3 \
#   AEGIS_SMOKE_REQUIRE_SCORE=1 bash scripts/run_v14_6a_release_smoke.sh
#
# Optional: AEGIS_SMOKE_EXPECT_VERSION_IDS (comma-separated; the installer prints
# the list it snapshotted), AEGIS_SMOKE_SCORE_TARGET (default impact_score),
# AEGIS_SMOKE_ML_TRAIN (auto|1|0), AEGIS_SMOKE_SKIP_DB=1 (HTTP only).
# Neither step creates a feature mapping or starts training. Nothing secret,
# personal or row-level is printed.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[[ -n "${AEGIS_SMOKE_USER:-}" ]] || { echo "ERROR: set AEGIS_SMOKE_USER" >&2; exit 2; }
MIN_APPROVED="${AEGIS_SMOKE_EXPECT_APPROVED:-0}"
SCORE_TARGET="${AEGIS_SMOKE_SCORE_TARGET:-impact_score}"
REQUIRE_SCORE="${AEGIS_SMOKE_REQUIRE_SCORE:-0}"
[[ "$MIN_APPROVED" =~ ^[0-9]+$ ]] || { echo "ERROR: AEGIS_SMOKE_EXPECT_APPROVED must be a number" >&2; exit 2; }
[[ "$SCORE_TARGET" =~ ^[A-Za-z0-9_]+$ ]] || { echo "ERROR: invalid AEGIS_SMOKE_SCORE_TARGET" >&2; exit 2; }

if [[ "${AEGIS_SMOKE_SKIP_DB:-0}" != "1" ]]; then
    echo "=== V14.6a database checks (read-only) ==="
    docker exec -i aegis-postgres sh -c \
        'psql -X -q -v ON_ERROR_STOP=1 -U "$POSTGRES_USER" -d "$POSTGRES_DB" \
             -v min_approved="$1" -v score_target="$2" -v require_score="$3"' \
        sh "$MIN_APPROVED" "$SCORE_TARGET" "$REQUIRE_SCORE" \
        < "$SCRIPT_DIR/v14_6a_release_checks.sql"
fi

echo "=== V14.6a HTTP smoke ==="
exec python3 -I "$SCRIPT_DIR/v14_6a_release_smoke.py"
