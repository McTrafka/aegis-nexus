# V14 implementation notes

Consolidated notes for the V14 release (API `0.14.0-working`, frontend `0.4.0-working`). Stage notes: `V14_1_IMPLEMENTATION_NOTES.md` … `V14_5_IMPLEMENTATION_NOTES.md`.

## Pipeline

```
upload (quarantined) → validation job (validating) → bounded readers → schema validation
→ profiling + detectors → persisted report (profiled | review_required | failed)
→ finding resolutions + provenance → policy clean → review submission
→ approval #1 → approval #2 (approved, immutable)    | rejection (rejected)
```

One pipeline only: uploads, jobs, reports, provenance and reviews all reference the same `ml_dataset_asset` / `ml_external_dataset_version` rows.

## Enforcement points

| Concern | API | Database |
|---|---|---|
| Organization isolation | every query filtered by `organization_id`, foreign objects → 404 | composite FKs and org checks in guards |
| Asset lifecycle | job service | `trg_ml_dataset_asset_transition` (0006) |
| Policy (provenance, findings, PD declaration, retention) | `policy` in every version report | `ml_dataset_version_blockers()` (0007), used by approval guards |
| Two-person approval | creator cannot vote; Admin only | unique votes, distinct actors, checksum binding (0008) |
| Immutability | 409 on changes | triggers on version and dependent rows (0008) |
| Training | synthetic-only ML engine unchanged | `ml_training_run` eligibility guard (0006/0008) |

## Limits

API container 512 MiB: 250 000 rows per job, distinct budget 500 000, one concurrent job, 30-minute stale expiry, 4 Mi characters per line, 25 MiB JSON, 100 MiB upload.

## Release engineering (this release)

- **Git-based installer.** The release is identified by a full commit SHA that must be merged into `origin/main`; the installer refuses to run if it differs from `install_v14.sh` in that commit (replaces the `SHA256SUMS` package check of V12/V13). Optional signed-commit verification.
- **Clean baseline.** Explicit baseline SHA = HEAD; untracked, staged or content changes block installation. Some OpenAPI snapshot blobs in `main` were committed with CRLF although `.gitattributes` requires LF, so a fresh checkout reports them as modified; differences consisting only of line endings are tolerated, and this release stores the renamed snapshots with LF.
- **Tests on the server** run on a `git archive` export of the release in a read-only container with a private SELinux label, so the project directory (including `secrets/`) is never relabelled.
- **Migrations** `0005`–`0008` are applied only if not registered; `0008` is intentionally not re-runnable.
- **Rollback** keeps the previous images under `rollback-pre-v14-<stamp>` tags; source rollback is a forced checkout of the baseline after the clean-tree proof. Database restore is manual because migrations are forward-only and the V13 runtime is compatible with the additive schema.
- **Headers.** The API sets its own security headers; nginx now hides the duplicated ones on `/api/` and serves a single set (plus `Permissions-Policy`, `Cross-Origin-Opener-Policy`, `server_tokens off`). `Cache-Control: no-store` from the API is preserved.
- **Smoke** uses a generated synthetic CSV (no personal data, no regional files), three accounts, and prints only statuses, codes, identifiers and counts. CI runs it end-to-end on PostgreSQL 17.

## Open items

- TLS termination and `Secure` cookies before any production use.
- Pin the frontend base images (`node:22-alpine`, `nginxinc/nginx-unprivileged:1.27-alpine`) by digest, as the API base image already is.
- The API port `8000` is published on the LAN in addition to the frontend proxy; restrict it to the host or a firewall rule when direct access is not needed.
- Durable job runner outside the API process; Parquet/XLSX profiling adapters.
