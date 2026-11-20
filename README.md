# AEGIS NEXUS

On-premises platform for modelling cascading cyber risk, paired baseline/treated simulations, risk assessment and response planning.

> **Project boundary:** AEGIS NEXUS models risk. It does not execute real attacks or modify customer infrastructure. Current ML is local, experimental and synthetic-only; it is not trained on real banking data and must not be used for production decisions.

## Repository and deployment status

| Area | State on `main` | Deployment status |
|---|---|---|
| Backend/API | `0.16.2-working` | deployed release line; document status remains **IN REVIEW** |
| OpenAPI contract | `0.16.0-working` — `backend/src/aegis_nexus/openapi-v1.7.json` | operations and schemas are unchanged by the 0.16.1/0.16.2 database-security patches |
| Frontend | `0.8.0-working` | prepared for deployment; the documented installed baseline is `0.7.0-working` |
| Database | migrations `0001`–`0014` | forward-only |
| External-data worker | preparation only, disabled by default | activation requires a separate Project Lead decision; no external model training is enabled |

The current release documentation is:

- backend/security: [README_RELEASE_V14_6B2.md](README_RELEASE_V14_6B2.md);
- frontend: [README_RELEASE_FRONTEND_0_8_0.md](README_RELEASE_FRONTEND_0_8_0.md);
- privilege audit: [V14_6B2_PRIVILEGE_AUDIT.md](V14_6B2_PRIVILEGE_AUDIT.md);
- release history: `CHANGELOG_*.md` and [frontend/CHANGELOG.md](frontend/CHANGELOG.md).

A merge into `main` is not a deployment. Every installation or worker activation requires an explicit Project Lead decision and the corresponding release procedure.

## Capabilities

- infrastructure models, components, dependencies, provenance and validated imports;
- deterministic and Monte Carlo simulations;
- executable controls, paired baseline/treated comparison and exports;
- risk register with 5×5 assessments and response actions;
- governed external datasets with quarantine, validation, profiling, privacy/quality findings, provenance and two-person approval;
- approved feature mappings and external-dataset **preparation** jobs;
- a typed React interface split into a business-facing Workspace and a Technical Console;
- local synthetic-only experimental ML.

External dataset ingestion and preparation do not enable training. External training, inference and publication remain disabled, and the `ml_training_run` database guard remains in place.

## Architecture

| Component | Location | Purpose |
|---|---|---|
| FastAPI backend | `backend/src/aegis_nexus/` | API, authentication/RBAC, simulation, risk and dataset-governance services |
| OpenAPI source | `backend/src/aegis_nexus/openapi-v1.7.json` | checked-in runtime contract |
| React frontend | `frontend/` | Workspace and Technical Console |
| Frontend contract copy | `frontend/contract/openapi-0.16.0-working.json` | input to generated TypeScript types |
| PostgreSQL migrations | `migrations/` | immutable, forward-only schema history |
| Runtime composition | `compose.yaml`, `compose.backend.yaml`, `compose.worker.yaml` | database, API, frontend and optional preparation worker |
| Release tooling | `install_*.sh`, `scripts/` | preflight, installation, smoke, backup and restore verification |

The backend OpenAPI file, frontend contract copy, generated TypeScript types and contract tests must be updated together. Do not add routes or request fields that are absent from the checked-in OpenAPI contract.

## Database migrations

Applied migrations are immutable. Add a new forward-only migration with the next unused numeric prefix.

- `0001`–`0004`: core organization/RBAC, infrastructure, simulation, historical ML and risk-response foundations, plus registry repair.
- `0005`–`0008`: governed external datasets, validation, privacy/quality/provenance and four-eyes approval.
- `0009`–`0011`: feature mappings, continuous targets and dataset re-profiling.
- `0012`: external-training preparation queue and isolated worker functions; preparation only.
- `0013`: SECURITY DEFINER `search_path` hardening and TEMP/CREATE privilege revocation.
- `0014`: least-privilege `aegis_function_owner` for the ten SECURITY DEFINER functions.

The next feature migration prefix is `0015`.

## Development and verification

1. Create a task branch from `main`; never push feature work directly to `main`.
2. Keep the API contract, generated frontend types, permissions and contract tests synchronized.
3. Run the relevant backend, frontend, contract, installer and smoke tests.
4. Open a pull request and require a green CI run before merge.
5. Deploy only a reviewed commit using its documented installer.
6. After deployment, run the release smoke test, create the database/Git backup and verify restore.

Typical repository checks:

```bash
# Backend and contract suites
python -m pip install -r backend/requirements-resolved.txt -r backend/requirements-dev.txt
PYTHONPATH=backend/src python -m pytest -q backend/tests

# Frontend unit tests, types and production build
cd frontend
npm ci
npm run test
npm run typecheck
npm run build
npm run check:dist

# Browser acceptance (requires Playwright dependencies)
npm run e2e
```

CI additionally builds both container images, runs release-compatibility suites, scans for secrets and checks that a new `main` head is associated with a merged pull request.

## Release and security notes

- The repository is private on GitHub Free, so `main` is not technically branch-protected. The `Governance · main via merged PR` CI job detects direct or forced pushes after the fact; see [.github/BRANCH_PROTECTION.md](.github/BRANCH_PROTECTION.md).
- Secrets, `.env` files, database contents, imports, exports, ML artifacts, dumps and backups must not be committed.
- The preparation worker is off by default, has no published ports and must not be activated before the documented infrastructure and approval gates are satisfied.
- Migration `0014` moves SECURITY DEFINER execution away from the bootstrap superuser, but the bootstrap database owner remains a superuser for migrations, backup and restore.
- A plain `pg_dump --no-owner --no-acl` is not sufficient for disaster recovery of post-`0014` ownership and grants. Use the owner/ACL dump and role-first restore procedure in [README_RELEASE_V14_6B2.md](README_RELEASE_V14_6B2.md), then run both security check scripts.
- The release remains **IN REVIEW / not production-certified**. TLS, worker activation and any move toward external-data training are separate governed decisions.

## Administration

`bootstrap_admin` creates only the first administrator. Additional administrators—required for two-person approval—are managed locally inside the API container, not through the HTTP API:

```bash
docker exec aegis-api python -m aegis_nexus.cli.create_admin --list
docker exec -it aegis-api python -m aegis_nexus.cli.create_admin --actor aegisadmin --username admin2
```

The password is prompted interactively, and the action is recorded as `users.create_admin` in the audit log.

See [AGENTS.md](AGENTS.md) for mandatory contribution and release rules.
