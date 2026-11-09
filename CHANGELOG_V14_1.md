# Changelog V14.1

## Added

- Forward-only `0005` migration for governed external datasets.
- Asset, version, column, profile, finding, provenance, approval and training-run tables.
- Organization-scoped checksum duplicate protection.
- Four-eyes dataset approval constraint.
- External-dataset upload, validation, approval and read permissions.
- Migration and RBAC regression tests.

## Security

- Raw detected values are forbidden in finding locations.
- Original filenames cannot contain path separators.
- External training remains disabled until the ingestion and approval API is implemented.
