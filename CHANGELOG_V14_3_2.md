# Changelog V14.3.2

## Added

- Validation jobs for quarantined CSV, JSON and NDJSON datasets with persisted reports.
- Migration `0006`: job table, asset state-transition guard, approval and training guards, finding location restriction.
- Profiling limits (rows, distinct budget, concurrency, stale expiry) and optional HMAC key for fingerprints.
- Missing-value findings and typed CSV literals.
- Frontend API types, client methods and contract tests for the external-dataset operations.
- PostgreSQL 17 integration tests in CI.

## Changed

- Profiling runs only through validation jobs; the unreleased direct `POST /uploads/{asset_id}/profiles` was removed.
- `ExternalDatasetAssetRead.status` now reports `validating`, `profiled`, `review_required` and `failed`.

## Security

- No raw values, unkeyed fingerprints or raw summaries are stored in findings or returned by the API.
- External dataset versions cannot be approved and cannot be used for training.
