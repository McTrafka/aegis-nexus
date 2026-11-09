# Changelog V14.4

## Added

- Rule-coded detectors for personal data, secrets, data quality and target leakage with a public rule catalogue.
- Optional `target_column` for validation jobs.
- Finding resolutions (Admin), immutable provenance, approval blocking policy and two-person approval guard (migration `0007`).
- Version reports with rule codes, blocking flags, resolutions, policy, report format and detector ruleset.
- Frontend types, client methods and contract tests for the new operations.

## Changed

- Profiler `external-profiler-2.0`; report checksum excludes fingerprints.
- IIN detection requires a valid check digit and birth date (fewer false positives).

## Security

- No raw values or unkeyed fingerprints in API, findings, audit or errors.
- Unsafe or undeclared datasets cannot be approved; approved versions are immutable.
