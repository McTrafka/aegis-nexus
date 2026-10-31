# AEGIS NEXUS Backend V04 — Infrastructure API

Status: **IN REVIEW**
Base checkpoint: `v0.3-auth-rbac`
Target image: `aegis-nexus-api:0.4.0-working`

This package is a complete backend overlay for the first infrastructure-model
vertical slice. It does not change the PostgreSQL schema and requires migrations
`0001` and `0002` to already be applied.

## Included

- infrastructure model list/create/read/update/publish;
- technical component CRUD in draft models;
- dependency CRUD using canonical `provider_id → dependent_id` direction;
- separate `weight` and `propagation_probability` fields;
- self-loop and directed-cycle rejection during dependency editing;
- DAG revalidation before publication;
- Admin-only model publication;
- Modeler infrastructure-only permissions;
- Analyst and Viewer read restrictions from Revision 05;
- CSRF checks on every state-changing endpoint;
- audit events for successful mutations and denied permission checks;
- preliminary limits of 2,000 components and 10,000 dependencies per model;
- unit and contract tests.

## Deliberately deferred

- CSV/JSON import and preview;
- business-service CRUD;
- provenance CRUD;
- scenarios, controls and simulation execution;
- frontend and external HTTPS exposure.

## Installation

Copy the ZIP file to `/opt/aegis-nexus`, then run:

```bash
cd /opt/aegis-nexus
unzip -q -o AEGIS_NEXUS_BACKEND_V04_INFRASTRUCTURE_API_WORKING.zip -d staging
bash staging/backend_v04/install_v04.sh
```

The installer verifies the package, requires a clean `v0.3-auth-rbac`
checkpoint, creates a pre-install backup, builds the image, runs tests, deploys
only the API container and verifies health/version/OpenAPI. PostgreSQL is not
recreated or migrated.

Expected test result: `17 passed`.

Do not commit or tag V04 until installation output and the subsequent database
integration smoke test have been reviewed.
