# V12 implementation notes

- Baseline tag: `frontend-v0.2.0-openapi-v11.1`.
- Backend image: `aegis-nexus-api:0.12.0-working`.
- Frontend image: `aegis-nexus-frontend:0.2.0`.
- No schema migration is introduced.
- The installer validates the pre-install database backup through a real isolated restore.
- Rollback restores the previous source tree and recreates the previous Compose services.
- The runtime OpenAPI document remains schema-compatible with frontend contract V11.1; only the application release version advances.
- Known release blocker: deploy TLS and enable secure cookies before declaring production readiness.
