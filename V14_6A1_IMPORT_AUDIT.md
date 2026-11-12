# AEGIS NEXUS V14.6a.1 — Dataset Import Audit

**Status:** READY FOR PROJECT LEAD REVIEW

**Base:** `main` at `2db4c9c29eb998ba8c1f4662bf78741f2b9a7378`
**Scope:** diagnosis and targeted regression hardening only; no V14.6b/V14.6c work.

## Findings

| Area | Result | Evidence |
| --- | --- | --- |
| Upload decoding | UTF-8 and UTF-8 with BOM are accepted. | `external_dataset_storage._validate_text()` decodes the prefix using `utf-8-sig`. |
| CSV profiling | BOM does not become part of the first header. | `external_dataset_readers.read_csv_records()` opens CSV with `encoding="utf-8-sig"`. |
| Quarantine integrity | The staged file is written byte-for-byte; its SHA-256 is calculated while writing those original bytes. | `stage_upload()` hashes each incoming binary chunk before `_validate_content()` and performs no rewrite. |
| Newline handling | LF and CRLF record endings are accepted. Quoted embedded line endings are not silently rewritten. | CSV is opened with `newline=""`; dedicated tests cover LF, CRLF and quoted CRLF. |
| Cyrillic | Valid UTF-8 Cyrillic is accepted. | Regression test uses `система,оценка` and `платёж`. |
| Bad encoding | Invalid UTF-8 and CP1251 bytes are rejected with `ml.dataset.encoding_invalid` at upload. | Storage regression tests. |
| Privacy of errors | CSV/parser and encoding errors do not echo raw fixture contents. | Existing and new regression assertions. |
| Feature Mapping | Static review confirms the V14.6a routes, permissions, PostgreSQL migration guards and unit-level policy tests are present. | `test_openapi_contract.py`, `test_permissions.py`, `test_v14_6a_mapping_migration.py`, `test_external_training_policy.py`. |

## P0 report: `ml.dataset.encoding_invalid`

The supplied production-like failure could **not** be reproduced from the checked-out baseline commit. Both the quarantine gate and the CSV reader already support UTF-8 BOM. Therefore BOM is not established as the cause on `2db4c9c`.

The three stated research files were not present in the local workspace. Their actual byte encoding, BOM state, row counts, columns, detector outputs and upload outcome could not be independently verified. No dataset was approved or used for training.

## Targeted changes

Only regression tests were changed:

- deterministic binary fixtures for UTF-8 without BOM, UTF-8 with BOM and UTF-8 Cyrillic;
- original-byte/quarantine/SHA-256 assertions;
- LF, CRLF and quoted embedded CRLF cases;
- missing-header, invalid UTF-8/CP1251, empty-file and large-field cases;
- platform-safe POSIX permission assertion;
- explicit current behavior for a semicolon-delimited generic one-column CSV.

No runtime code, migration, OpenAPI snapshot, generated Frontend type or RBAC permission was changed.

## Contract and security observations

- The quarantine SHA-256 is a checksum of the uploaded bytes. The profile checksum is a separate semantic/profile artifact and must not be substituted for the asset checksum.
- `utf-8-sig` removes only a leading BOM from the decoded text view; it does not modify the stored upload.
- A semicolon delimiter cannot be inferred safely for an unconstrained external dataset: a one-column comma-CSV is valid. Rejecting it requires a Project Lead-approved schema/delimiter policy.
- The current `synthetic_only` ML behaviour and the absence of external-data training endpoints remain unchanged.

## Limitations

- PostgreSQL integration tests require `AEGIS_TEST_PG_DSN`; it was not supplied.
- Docker was unavailable in the audit environment.
- The three research datasets were unavailable locally, so their isolated upload is pending provision of the exact files.
- A successful local unit/contract run is not a substitute for CI or a production-readiness claim.
