# V14.4 Implementation Notes — Privacy, Data Quality, Provenance

Extends the existing V14 pipeline (upload → quarantine → validation job → profiling → persisted report). No parallel processing path was added. Migration: `0007_dataset_privacy_quality_provenance.sql` (forward-only).

## Detection (heuristic)

`external_dataset_detectors.py` defines a rule catalogue (`GET /api/v1/ml/external-datasets/detector-rules`). Every finding carries a rule `code`, a severity and whether it may be accepted.

| Area | Rules |
|---|---|
| Personal data | Kazakhstan IIN (check digit + birth date + century digit), KZ and international phones, e-mail, payment card (Luhn), IBAN (mod-97), column-name hints, near-unique potential identifiers |
| Secrets | private key blocks, JWT (header must decode to JSON with `alg`), AWS/GitHub/Slack/Stripe/Google keys, password/key assignments, credentials in URLs, high-entropy values in secret-like columns, secret-like column names |
| Quality | missing (partial → info, entire column → warning), mixed types, ranges implied by column names (ratio, percent, non-negative, age), constant columns, duplicate ratio, small samples |
| Target leakage | (with `target_column`) exact copy, deterministic mapping, \|r\| ≥ 0.98, outcome-like names, missing target |

**Limitations.** Detectors are heuristics. Validation (checksums, Luhn, mod-97, JWT header decoding, entropy and name exceptions) reduces false positives; false negatives remain, e.g. names or addresses in free text, obfuscated or reformatted identifiers, IINs with typos, identifiers in columns with more distinct values than the tracking budget, leakage through features with more than 5 000 distinct values. Findings support human review; they do not prove a dataset is free of personal data or secrets.

## Severity and blocking policy

`ml_dataset_version_blockers(version_id)` (SQL) is the single policy used by the API (`policy` in every version report) and by the database guards:

- provenance missing or retention expired;
- any open `warning`/`critical` finding;
- a secret, schema failure or payment card number marked other than `false_positive`;
- personal-data findings (not false positive) without provenance declaring personal data.

Approval records (`ml_dataset_approval`) require two different people of the dataset organization, the current profile checksum and no blockers. Versions can become `approved` only with such a record; approved versions are immutable. Training remains guarded by the 0006 trigger. There is no approval API yet (V14.5).

## Resolutions

`POST /versions/{version_id}/findings/{finding_id}/resolution` (Admin, CSRF): `accepted` or `false_positive` with a 10–2000 character rationale. One final decision per finding, recorded in `ml_data_finding_resolution`; finding status changes only through it.

## Provenance

`POST /versions/{version_id}/provenance` (Analyst+, CSRF), immutable once recorded; `GET` for readers. Fields: accountable owner, source URI (https/http/s3/sftp/file/smb, no credentials or secret query parameters), lawful basis (`consent`, `contract`, `legal_obligation`, `vital_interests`, `public_task`, `legitimate_interests`, `no_personal_data`), permitted purposes (`cyber_risk_modelling`, `model_training`, `model_validation`, `reporting`, `research`), licence/terms, personal-data flag, future retention date. Validated in the API and again in the database.

## Reports

`profiler_version = external-profiler-2.0`, `report_format = aegis-dataset-report/2`, `detector_ruleset = aegis-detectors-2026.11`. The checksum covers the canonical summary without fingerprints, so it is reproducible for the same input and profiler regardless of HMAC key rotation. Assets profiled by 1.0 can be re-validated (jobs are unique per profiler version).

## Privacy guarantees

- the API returns codes, counts, types and ranges only — no cell values, fingerprints or raw summaries; per-column min/max are deliberately not exposed;
- fingerprints are HMAC-SHA256 with `AEGIS_ML_FINGERPRINT_KEY_FILE`, otherwise not stored;
- audit events carry identifiers and codes, never values or rationales; policy errors use constant messages.

## Performance

50 000 rows × 20 columns with a target: about +100 MiB and 8 s (feature→target mapping bounded to 5 000 keys per column).
