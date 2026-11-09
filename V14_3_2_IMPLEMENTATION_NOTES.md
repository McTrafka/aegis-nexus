# V14.3.2 Implementation Notes

## Scope

Integrates the V14.3.1 readers with validation and profiling through validation jobs:

`upload → quarantine → validation job → schema validation + profiling → persisted report`

Migration `0006_external_dataset_validation_jobs.sql` (forward-only) adds the job table and database guards. No earlier migration is modified.

## API (prefix `/api/v1/ml/external-datasets`)

| Method | Path | Permission | Notes |
|---|---|---|---|
| POST | `/uploads/{asset_id}/validation-jobs` | `ml_external_dataset:validate` + CSRF | `{"dataset_name": "..."}`; 202 new job, 200 existing job (idempotent), 409 other name, 422 Parquet/XLSX, 429 capacity |
| GET | `/uploads/{asset_id}/validation-jobs` | `ml_external_dataset:read` | newest first, max 100 |
| GET | `/validation-jobs/{job_id}` | `ml_external_dataset:read` | status and persisted report; `Retry-After` while active |
| GET | `/uploads/{asset_id}/profiles` | `ml_external_dataset:read` | dataset versions |
| GET | `/versions/{version_id}` | `ml_external_dataset:read` | version report |

The direct `POST /uploads/{asset_id}/profiles` from the first V14.3.2 draft (PR #10, never released) is removed: profiling runs only through jobs.

## State model

Asset: `quarantined → validating → profiled | review_required | failed`; re-validation from a final state only with a new profiler version; infrastructure errors restore the previous status. Job: `queued → running → completed | error`.

Database guards (0006): asset transition trigger; versions cannot be `approved`/`rejected`/`revoked`/`expired`; `ml_training_run` insert requires an approved version bound to an approval of the same profile checksum (currently unreachable); `ml_data_finding.location_document` may only contain `code` and `detail`.

## Checks

Schema (header, row width, consistent columns, column names, duplicate keys, nesting, UTF-8), missing values (`info`, `warning` for an empty column), duplicate rows, types (CSV canonical literals typed), personal data and secrets. `review_required` when any warning/critical finding exists.

## Limits (settings, sized for the 512 MiB API container)

| Setting | Default | Purpose |
|---|---|---|
| `AEGIS_ML_PROFILE_MAX_ROWS` | 250000 | rows per job |
| `AEGIS_ML_PROFILE_DISTINCT_BUDGET` | 500000 | distinct fingerprints across all columns |
| `AEGIS_ML_PROFILE_MAX_CONCURRENT_JOBS` | 1 | global active jobs |
| `AEGIS_ML_PROFILE_JOB_STALE_MINUTES` | 30 | stale queued/running jobs are expired |
| `AEGIS_ML_FINGERPRINT_KEY_FILE` | unset | HMAC key (≥32 bytes) for finding fingerprints; unset → no fingerprints stored |

Measured: 250k rows × 20 columns ≈ +135 MiB, ~25 s. Without the distinct budget 100k × 20 already took +313 MiB. Lines are bounded to 4 Mi characters; JSON to 25 MiB.

## Concurrency, isolation, idempotency

- job creation under a PostgreSQL advisory lock; one queued/running/completed job per asset and profiler version (partial unique index);
- every query filters by `organization_id`; the job→asset FK includes the organization;
- the result is persisted only if the job is still `running` (late results of expired jobs are discarded).

## Privacy

API responses never include raw values, fingerprints or the raw summary. Unkeyed SHA-256 fingerprints from the core are replaced by HMAC or dropped before persistence; failure findings store only the error code and a sanitized detail. Background errors log the exception type only.

## Tests

`backend/tests/test_external_dataset_validation_api.py` runs against PostgreSQL 17 in CI (`AEGIS_TEST_PG_DSN`), applying all migrations to a throw-away database.

## Deferred

Parquet/XLSX adapters; approval/provenance workflow (V14.4); a durable job runner outside the API process (jobs currently run as FastAPI background tasks and are recovered by stale expiry).
