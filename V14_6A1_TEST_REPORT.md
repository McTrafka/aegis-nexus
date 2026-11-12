# AEGIS NEXUS V14.6a.1 — Test Report

**Status:** READY FOR PROJECT LEAD REVIEW

**Baseline:** `2db4c9c`
**Test environment:** Windows; isolated Python virtual environment. Docker and PostgreSQL integration DSN were unavailable.

## Executed checks

| Check | Result | Notes |
| --- | --- | --- |
| Dataset reader and quarantine regression suite | Pass | `46 passed` for `test_external_dataset_readers.py` and `test_external_dataset_storage.py`. |
| Backend pytest suite | Pass | `249 passed, 72 skipped` in 4.63s. Skips require `AEGIS_TEST_PG_DSN`. |
| PostgreSQL integration / Feature Mapping lifecycle | Not executed locally | Requires a PostgreSQL superuser DSN and real migration application. |
| Docker build / V14 smoke | Not executed locally | Docker daemon unavailable. |
| Three research datasets | Not executed | Files absent from the local workspace. |
| Frontend type check | Pass | `tsc -b --noEmit` completed successfully. |
| Frontend contract tests | Pass | `10 files / 159 tests passed`. |
| Frontend production build | Pass with existing size warning | Vite build completed; one minified bundle is over 900 kB. |
| Frontend mock-data distribution check | Pass | `dist` clean; 37 mock-data markers were not found. |
| OpenAPI / RBAC / generated Frontend contract / mapping-policy subset | Pass | `48 passed`; frontend permissions export check passed. |
| Secret and PII scan of new materials | Pass | No potential secret, PII pattern or raw fixture marker found in changed reports. |

## Regression cases added

- UTF-8 CSV without BOM;
- UTF-8 CSV with BOM, including the first-header check;
- UTF-8 Cyrillic;
- LF and CRLF row endings;
- quoted line breaks and quoted CRLF preservation;
- empty upload;
- missing CSV header;
- invalid UTF-8 and CP1251;
- generic semicolon-delimited input under current no-inference behavior;
- quoted parser failure without value disclosure;
- a field above the CSV parser limit;
- original quarantine bytes and original SHA-256;
- upload-size limit (existing coverage retained).

## Feature Mapping audit coverage

The repository already contains API/integration coverage for draft, update with ETag/If-Match, submission, independent decisions, self-approval prohibitions, checksum/provenance/retention/target blockers, cross-organization visibility, RBAC and audit records. These PostgreSQL-backed tests are skipped without `AEGIS_TEST_PG_DSN`; their pass state must be confirmed by CI or an isolated PostgreSQL runner.

## Known environment-only deviations

- A POSIX permission-bit assertion cannot be meaningful on Windows and now runs only on POSIX. The runtime still calls `chmod(0o600)`; Windows access control must be verified in a supported deployment environment.
- `uvloop` in the fully pinned resolved requirements does not support Windows. Runtime dependencies were installed from `backend/requirements.txt` for local checks.
- The package-manager wrapper required an ignored `esbuild` build approval for its own dependency-status phase. Direct TypeScript, Vitest and Vite invocations completed successfully without changing repository policy.

## Acceptance statement

The current code accepts valid UTF-8 BOM according to the existing implementation. This work does not approve external datasets, enable external training, or claim production readiness.
