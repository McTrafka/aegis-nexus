# CHANGELOG V14.0.1 — hotfix API 0.14.1-working (branch `release/v14.x`)

- **Fix (incident V14.6a.2):** text upload validation (`external_dataset_storage._validate_text`) decoded
  only a fixed 8192-byte prefix. A valid multi-byte UTF-8 character crossing that boundary raised a false
  `UnicodeDecodeError`, so valid CSV files (e.g. `02_aegis_nexus_scenario_dataset_UTF8.csv`) were rejected
  with HTTP 422 `ml.dataset.encoding_invalid`. The whole file is now validated by a streaming incremental
  `utf-8-sig` decoder in 64 KiB chunks: BOM accepted, NUL rejected anywhere, really invalid or truncated UTF-8
  anywhere still returns 422 `ml.dataset.encoding_invalid`; JSON/NDJSON first-character checks kept.
- Previously bytes after the first 8192 were not checked at upload; they now are.
- Version `0.14.1-working` (API, image tag, OpenAPI `info.version`, frontend contract copy and generated types).
  OpenAPI paths and schemas, migrations, RBAC and synthetic ML are unchanged.
- `install_v14.sh` also accepts release commits reviewed on `origin/release/v14.x`.
- Same fix for the 0.15 line: PR #31 into `main`.
- Build resilience (frontend image only): `npm ci` uses a persistent BuildKit cache for `/root/.npm` and npm
  fetch retries/timeouts, so an unstable server link no longer aborts the installation with `ETIMEDOUT`;
  a retried installation continues from the already downloaded packages. No application change.
