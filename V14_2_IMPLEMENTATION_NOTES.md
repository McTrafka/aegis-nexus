# V14.2 Implementation Notes

## Scope

V14.2 adds a quarantined external-dataset upload boundary. Uploaded content is not parsed into training rows, approved or made available to ML training.

## Upload safeguards

- one streamed file per request;
- 100 MiB runtime default and 1 GiB database ceiling;
- opaque UUID storage keys instead of user filenames;
- SHA-256 calculated while streaming;
- UTF-8 requirement for CSV, JSON and NDJSON;
- Parquet header and footer signature checks;
- controlled XLSX inspection without extraction;
- rejection of path traversal, control characters, empty files and unsupported extensions;
- rejection of encrypted, macro-enabled, externally linked or excessive-expansion XLSX files;
- duplicate protection by organization and SHA-256;
- cleanup of partial files after validation or database failures;
- audit event after successful quarantine registration.

## Supported formats

- CSV;
- JSON object or array;
- NDJSON objects;
- Parquet;
- XLSX with a valid OOXML workbook structure and no macros or external links.

File extensions and declared MIME values are advisory. The service records its detected media type and applies format-specific signature checks.

## Storage

The API uses `AEGIS_ML_DATASET_QUARANTINE_ROOT`, mounted outside the read-only container filesystem. Files are created with mode `0600` and remain in `quarantined` state.

## Deferred

V14.3 will add schema validation, privacy and secret scanning, duplicate-row detection, profiling and quality findings. No asset from V14.2 is training-eligible.
