# V14.1 Implementation Notes

## Scope

V14.1 introduces the persistence and authorization foundation for governed external datasets. It does not enable file upload or external-data training by itself.

The preliminary Kazakhstan workbook is treated as a design fixture only. It is not committed, imported automatically or designated as the production training source.

## Persistence

Migration `0005_external_ml_dataset_foundation.sql` adds:

- immutable asset metadata and organization-scoped SHA-256 duplicate detection;
- versioned external datasets and explicit lifecycle states;
- column roles and sensitivity classification;
- profiles containing aggregate statistics rather than raw row samples;
- privacy, secret, quality and target-leakage findings;
- provenance and permitted-purpose records;
- four-eyes approval history;
- reproducible external training-run metadata.

Existing `ml_dataset`, `ml_model_version` and `ml_prediction` remain synthetic-only and unchanged.

## Security boundaries

- Assets start outside the training path and must progress through quarantine, validation, profiling and approval.
- Original filenames cannot contain path separators.
- Asset size is capped at 1 GiB at the database boundary; the future upload service must apply a lower configurable runtime limit.
- Findings store fingerprints and locations, not detected raw secrets or personal values.
- The submitter cannot approve or reject their own dataset.
- Only Admin receives the external-dataset approval permission.
- Analyst may upload, validate and read; Viewer is read-only.

## Deferred to V14.2+

- quarantine storage and streaming upload;
- CSV, JSON/NDJSON, Parquet and controlled XLSX parsers;
- privacy and secret scanners;
- profiling workers and quality gates;
- approval and training APIs;
- OpenAPI and frontend workflow;
- model-card publication and drift monitoring.
