# AEGIS NEXUS 0.13.0-working

V13 turns the Risk & Response area of frontend 0.3 into a real, API-backed workflow.

## Workflow

1. Register an information risk and optionally link it to a model, completed run and affected assets.
2. Record a 5×5 inherent assessment and an optional residual assessment.
3. Create treatment actions with owner, deadline and response type.
4. Complete actions with evidence and close or accept the risk.
5. Review live dashboard counts and the risk register in the web interface.

Risk scores use `likelihood × impact` with bands: low 1–4, medium 5–9, high 10–16 and critical 17–25. A residual score cannot exceed its inherent score.

## Installation

The versioned `install_v13.sh` is retained in the repository as the reproducible release installer source. A distributable release package must also contain its generated `SHA256SUMS`.

Run `install_v13.sh` as root from the extracted release package. It requires a clean checkout at tag `frontend-v0.3.0-tz2-openapi-0.12.0`, healthy V12 containers and the existing Docker Compose secrets.

The installer verifies package hashes, creates source/database backups, builds both images, runs backend and frontend tests, applies `0003_risk_response.sql` and `0004_migration_registry_repair.sql`, deploys, verifies hardening and checks restore viability. It leaves the worktree uncommitted for review.

After deployment run:

```bash
/opt/aegis-nexus/scripts/run_v13_risk_response_smoke.sh
```

The smoke test creates synthetic audit evidence.

## V13.1 integrity note

Existing V13 installations remain compatible. Apply `0004_migration_registry_repair.sql` once to repair the migration registry; do not rename or re-run historical migration files manually.
