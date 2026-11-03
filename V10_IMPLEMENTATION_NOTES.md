# V10 implementation notes

Status: **IN REVIEW**. All risk outputs and comparisons remain
`synthetic_only` and must not be represented as production control
effectiveness or financial-loss estimates.

## Export contract

Result exports are available at:

- `GET /api/v1/simulation-runs/{run_id}/export?format=json`;
- `GET /api/v1/simulation-runs/{run_id}/export?format=csv`.

Paired comparison exports are available at:

- `POST /api/v1/simulation-comparisons/export?format=json`;
- `POST /api/v1/simulation-comparisons/export?format=csv`.

JSON uses export schema `1.0` and retains the complete immutable result or
comparison document. CSV uses stable columns
`record_type,entity_id,metric,value`, allowing summary, quantile, component,
service and control-effect rows in one file. Every response includes
`Content-Disposition` and `X-Content-SHA256`. Export authorization uses
`result:export`; each successful export creates an audit event containing the
format and digest.

## Frozen API contract

`GET /api/v1/api-contract` publishes contract version `1.0` and status
`frozen`. The canonical OpenAPI document is committed as
`backend/src/aegis_nexus/openapi-v1.0.json`. Unit tests and
`scripts/check_openapi_contract.py` compare the complete runtime document with
the snapshot. Any future API change therefore requires an explicit contract
review and snapshot update.

## Web UI

The static UI is packaged inside the API image and mounted at `/ui/`; `/`
redirects there. It provides:

- session login/logout using existing HTTP-only and CSRF cookies;
- organization model and recent-run overview;
- completed-result inspection and JSON/CSV download;
- selection and visualization of compatible baseline/treated runs;
- paired-comparison JSON/CSV download;
- link to interactive API documentation.

The UI contains no separate server, framework runtime or external CDN. A
restrictive Content Security Policy permits only same-origin scripts, styles
and API requests. Backend authorization remains the source of truth.

## Boundaries

V10 does not add model/scenario editors to the UI, persist comparison documents
or enable ML inference. These boundaries keep API v1.0 and the first UI slice
small enough to validate before V11 synthetic-only ML work.
