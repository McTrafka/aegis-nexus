# CHANGELOG V14 — API 0.14.0-working, frontend 0.4.0-working

Consolidated release of V14.1–V14.5. Detailed notes: `CHANGELOG_V14_1.md`, `CHANGELOG_V14_2.md`, `CHANGELOG_V14_3_2.md`, `CHANGELOG_V14_4.md`, `CHANGELOG_V14_5.md`, `frontend/CHANGELOG.md`.

## Added

- **Quarantine (V14.1–V14.2):** governed external dataset schema; size-limited upload of CSV, JSON, NDJSON, Parquet and XLSX into private quarantine storage with signature and media checks.
- **Readers and validation (V14.3):** bounded CSV/JSON/NDJSON readers (line, size, nesting, duplicate-key and encoding limits); validation jobs with idempotency, concurrency cap, stale recovery and controlled state transitions; Parquet/XLSX are never profiled.
- **Privacy, quality, provenance (V14.4):** rule-coded detectors for personal data (KZ IIN with check digit, phones, e-mail, payment cards, IBAN, identifiers), secrets (keys, tokens, JWT, credentials), quality and target leakage; HMAC fingerprints; finding resolutions; immutable provenance; approval blocking policy.
- **Approval (V14.5):** upload registry; review submission by the creator; two independent Admin approvals; reasoned rejection; immutable approved versions; strengthened training guard.
- **Frontend 0.4:** external dataset registry, validation, findings, provenance and two-step approval UI with RBAC from `permissions.json`.
- **Release tooling:** Git-based `install_v14.sh` (preflight, backups, rollback, restore verification), `scripts/run_v14_external_dataset_smoke.sh`, CI smoke job on PostgreSQL 17.

## Changed

- API and contract version `0.14.0-working`; OpenAPI snapshot `openapi-v1.4.json`, frontend contract `openapi-0.14.0-working.json` (paths and schemas unchanged from V14.5).
- Image tags `aegis-nexus-api:0.14.0-working`, `aegis-nexus-frontend:0.4.0-working`.
- Frontend nginx: `server_tokens off`, `Permissions-Policy`, `Cross-Origin-Opener-Policy`; one set of security headers for proxied API responses.
- Compose mounts `secrets/ml_fingerprint_key` (`AEGIS_ML_FINGERPRINT_KEY_FILE`).
- OpenAPI snapshot files normalised to LF as required by `.gitattributes`.

## Migrations

`0005_external_ml_dataset_foundation.sql`, `0006_external_dataset_validation_jobs.sql`, `0007_dataset_privacy_quality_provenance.sql`, `0008_external_dataset_approval.sql` — forward-only.

## Security

- No raw values, secrets, fingerprints or rationales in API responses, audit events, logs or smoke output.
- Unsafe or undeclared datasets cannot be approved; approval requires two different people; approved versions are immutable.
- Known limitation: no TLS and non-`Secure` cookies (internal demo network only); detectors are heuristics and cannot guarantee complete detection.

## Fixed after the first server run

- `install_v14.sh` server tests installed the whole `requirements-dev.txt` (including FastAPI, pydantic-core, argon2) into a `noexec` tmpfs and placed it before the image packages, so native modules failed with "failed to map segment from shared object" and the tests did not exercise the image's own packages. PR #25 made the test tmpfs executable; additionally now only the test-only extras are installed (pinned by `requirements-resolved.txt`, pure Python, verified), image packages take precedence, and the same script (`scripts/run_v14_server_tests.sh`) runs in CI against the freshly built API image. The failed run rolled back correctly: no containers replaced, no migrations applied.
