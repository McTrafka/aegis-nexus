# AEGIS NEXUS Backend V06 — Model Lifecycle and Publication

Status: **IN REVIEW**

Base checkpoint: `v0.5-import-validation`
Target image: `aegis-nexus-api:0.6.0-working`

V06 completes the infrastructure-model lifecycle required for the Demo MVP+:

- strong model ETags on model and model-content responses;
- mandatory `If-Match` on mutable model operations;
- HTTP 409 `resource.version_conflict` for stale writes;
- dry-run publication validation;
- Modeler/Admin submission from `draft` to `validating`;
- Admin-only publication from `validating` to `published`;
- Admin-only archival of a published version;
- immutable submitted, published and archived models through the API;
- creation of a new draft version from published or archived content;
- full copy of components, dependencies, business services, redundancy groups,
  service mappings and provenance;
- audit events for submit, publish, archive and version creation.

No PostgreSQL migration is required. Existing R05 model status, version,
immutability triggers and infrastructure tables are used.

## Install

```bash
cd /opt/aegis-nexus
unzip -q -o AEGIS_NEXUS_BACKEND_V06_MODEL_LIFECYCLE_WORKING.zip -d staging
bash staging/backend_v06/install_v06.sh
```

Expected unit and contract result: `30 passed`.

After installation, run the lifecycle smoke test:

```bash
/opt/aegis-nexus/scripts/run_v06_lifecycle_smoke.sh
```

The smoke test asks for the Admin password interactively and checks one complete
draft → validate → submit → publish → new draft version → archive flow.
