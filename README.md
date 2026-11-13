# AEGIS NEXUS

On-premises platform for modelling cascading cyber risk, paired baseline/treated simulations, risk assessment and response planning.

## Current release

- Backend/API: `0.15.1-working` (V14.6a.1, in review; deployed on the server: V14.6a `0.15.0-working`)
- Frontend: `0.4.1-working` (contract `0.15.1-working`)
- Runtime OpenAPI: `backend/src/aegis_nexus/openapi-v1.6.json` (frontend copy `frontend/contract/openapi-0.15.1-working.json`); V14.6a snapshot `openapi-v1.5.json`, V14 snapshot `openapi-v1.4.json`, frozen v1.0 `openapi-v1.0.json`
- Installers: `install_v14_6a1.sh` (0.15.0 → 0.15.1, migration `0011`, see `README_RELEASE_V14_6A1.md`), `install_v14_6a.sh` (0.14.x → 0.15.0, `README_RELEASE_V14_6A.md`), `install_v14.sh` (V14 0.14.0); release smoke `scripts/run_v14_6a_release_smoke.sh`
- Release status: **IN REVIEW / not production-certified**

Implemented areas include infrastructure models, deterministic and Monte Carlo simulation, executable controls, paired comparison, exports, a typed web interface, local synthetic-only ML, the V13 risk register with 5×5 assessments and response actions, and V14 governed external datasets (quarantine, validation and profiling, privacy/quality findings, provenance and two-person approval). V14.6a adds external training eligibility and two-person-approved feature mappings (`/api/v1/ml/external-training`, see `V14_6A_IMPLEMENTATION_NOTES.md`). External datasets are not used for training: external training, inference and publication are disabled and the synthetic-only ML engine is unchanged.

The platform does not perform real cyberattacks and does not modify customer infrastructure.

## Database migrations

Migration files are forward-only after deployment. Never rename or rewrite an applied migration.

- `0001`: organization, users, RBAC storage, infrastructure models, components, dependencies, provenance, imports and audit.
- `0002_simulation`: scenarios, recovery, controls, simulation runs, traces and results.
- `0002_ml_foundation.sql`: historical V11 ML migration. Its filename is retained for compatibility.
- `0003_risk_response.sql`: risk register, assessments and response actions.
- `0004_migration_registry_repair.sql`: records the historical ML and risk migrations and establishes the forward-only sequence.
- `0005_external_ml_dataset_foundation.sql`: governed external-dataset assets, profiling, findings, provenance, approvals and training runs.
- `0006_external_dataset_validation_jobs.sql`: validation jobs, asset state-transition guard, approval and training guards, finding location restriction.
- `0007_dataset_privacy_quality_provenance.sql`: finding resolutions, provenance validation, approval blocking policy (`ml_dataset_version_blockers`), two-person approval guard.
- `0008_external_dataset_approval.sql`: governed review submissions and four-eyes dataset approval.
- `0009_external_training_mapping.sql`: training blocker policy (`ml_external_training_blockers`), versioned feature mappings with two-person approval, administrative revocation, `ml_training_run` closed for the application.
- `0010_external_mapping_continuous_target.sql`: continuous (numeric score) mapping targets.
- `0011_external_dataset_reprofiling.sql`: re-profiling an existing dataset file into a new version with a target column (job lineage `based_on_version_id`, one active job per file).

New migrations must use the next unused numeric prefix; the next feature migration is `0012`.

## ML boundary

Current ML is **local, synthetic-only and experimental**. It must not be presented as training on real banking data or as suitable for production decisions. A governed external-dataset persistence foundation is defined in migration `0005`. V14.2 provides quarantined streaming upload for CSV, JSON/NDJSON, Parquet and controlled XLSX. External files remain ineligible for training until validation, profiling and approval are complete and an immutable dataset version is approved.

## Development workflow

1. Create a task branch from `main`.
2. Keep OpenAPI, generated frontend types and contract tests synchronized.
3. Open a pull request and wait for all CI jobs to pass.
4. Merge through GitHub; do not develop directly on the server.
5. Deploy the reviewed commit to the server, run the release smoke test, then create a backup and restore verification.

See `AGENTS.md` for mandatory rules.

## Administrators

`bootstrap_admin` creates only the first administrator. Additional administrators
(two-person approval steps need at least two other active Admins) are managed with a
local CLI inside the API container, not through the HTTP API:

```bash
docker exec aegis-api python -m aegis_nexus.cli.create_admin --list
docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor aegisadmin --username admin2
```

The password is prompted interactively; the action is recorded as `users.create_admin` in the audit log.

## Security

Secrets, environment files, database contents, imports, exports, ML artifacts and backups must not be committed to Git.
