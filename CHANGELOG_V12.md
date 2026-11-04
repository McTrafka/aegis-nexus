# AEGIS NEXUS V12 — Release hardening

## Added

- Transaction-safe database backup plus complete Git bundle and release manifest.
- Non-destructive restore verification in an isolated temporary PostgreSQL database.
- Release smoke covering the frontend proxy, API catalogs, ML inference and HTTP security headers.
- Runtime checks for read-only filesystems, non-root users, dropped capabilities and `no-new-privileges`.
- Frozen runtime OpenAPI snapshot for `0.12.0-working`.

## Changed

- Backend runtime version advanced to `0.12.0-working`.
- Frontend 0.2.0 is now the Compose-managed release frontend.
- Installation performs source, database and Git backups before replacing containers.

## Scope

V12 adds no simulation or ML behavior. It hardens installation, verification, backup and recovery before the MVP+ release candidate.
