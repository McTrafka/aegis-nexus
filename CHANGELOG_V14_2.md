# Changelog V14.2

## Added

- Streamed external-dataset upload API.
- Local quarantine storage with opaque asset identifiers.
- CSV, JSON, NDJSON, Parquet and controlled XLSX admission checks.
- Organization-scoped SHA-256 duplicate rejection.
- Read-only asset metadata endpoint.
- Quarantine storage and OpenAPI contract tests.

## Security

- Upload size limits are enforced while streaming.
- Partial files are removed on all rejected upload paths.
- XLSX macros, encryption, external links and excessive expansion are rejected.
- Quarantined assets remain unavailable to training.
