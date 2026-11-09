# V14.3.2 Implementation Notes

## Scope

V14.3.2 connects quarantined text assets (CSV, JSON, NDJSON) to the V14.3 profiling core through the API and persists the result in the migration `0005` tables. No new migration is required.

## API

- `POST /api/v1/ml/external-datasets/uploads/{asset_id}/profiles` — permission `ml_external_dataset:validate`, CSRF required. Body: `{"name": "..."}`. Creates the next `version_no` for that name.
- `GET /api/v1/ml/external-datasets/uploads/{asset_id}/profiles` — permission `ml_external_dataset:read`, newest first, at most 100.
- `GET /api/v1/ml/external-datasets/versions/{version_id}` — permission `ml_external_dataset:read`.

## Behaviour

- the quarantined path must resolve inside `AEGIS_ML_DATASET_QUARANTINE_ROOT`;
- the file SHA-256 is re-verified before profiling (`409 ml.dataset.integrity_mismatch`);
- Parquet and XLSX return `422 ml.dataset.format_not_ready` and create no version;
- profiling runs outside the database transaction; the result is written in one transaction with an asset row lock and an audit event `ml.external_datasets.profile`;
- version status: `profiled` (no findings), `review_required` (any finding) or `failed` (validation error, stored as a critical `schema` finding with the error code only);
- column sensitivity is derived from findings (`secret` > `personal` > `none`); all columns start with role `feature`;
- the asset stays `quarantined`; only `scanned_at` is updated.

## Safety boundary

- `training_eligible` is always `false`; no approval, provenance or training transition is introduced;
- API responses never contain raw cell values, value fingerprints or the raw profile summary.

## Known limitations

- CSV values are strings, so CSV columns are inferred as `string`; typed CSV inference is deferred;
- `value_fingerprint` is an unsalted SHA-256 (from the V14.3 core); low-entropy values such as IIN or phone numbers are brute-forceable from the database. Replace with a keyed HMAC before external data is admitted;
- profiling is synchronous in the API worker thread pool (up to 1,000,000 rows / 25 MiB JSON); a background job queue is deferred.
