#!/usr/bin/env bash
set -Eeuo pipefail

# V14 external dataset release smoke (see scripts/v14_external_dataset_smoke.py).
# Requires three distinct accounts of the active organization:
#   AEGIS_SMOKE_UPLOADER (Analyst), AEGIS_SMOKE_REVIEWER_1 and AEGIS_SMOKE_REVIEWER_2 (Admin).
# Passwords are prompted without echo, or read from AEGIS_SMOKE_<ROLE>_PASSWORD_FILE (0600).
# Nothing secret, personal or row-level is printed.

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
for variable in AEGIS_SMOKE_UPLOADER AEGIS_SMOKE_REVIEWER_1 AEGIS_SMOKE_REVIEWER_2; do
    if [[ -z "${!variable:-}" ]]; then
        echo "ERROR: set $variable" >&2
        exit 2
    fi
done
exec python3 -I "$SCRIPT_DIR/v14_external_dataset_smoke.py"
