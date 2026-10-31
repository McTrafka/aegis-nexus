# AEGIS NEXUS Backend V05 — Import and Validation

Status: **IN REVIEW**

Base checkpoint: `v0.4-infrastructure-api`
Target image: `aegis-nexus-api:0.5.0-working`

V05 implements the Revision 05 infrastructure import flow:

- multipart upload of one JSON file or one CSV batch;
- maximum total batch size of 25 MiB;
- path, duplicate-name, empty-file and ZIP-content rejection;
- local On-Premises storage with SHA-256 content binding;
- schema and semantic validation before commit;
- duplicate, reference, self-loop and directed-cycle diagnostics;
- preview report without infrastructure-model mutation;
- atomic commit into a new draft model version;
- no overwrite of published models;
- Admin/Modeler import permissions and server-side CSRF checks;
- audit events for upload, validation and commit.

No PostgreSQL migration is required. Existing R05 `import_job`, `import_issue`
and infrastructure tables are used.

## Install

```bash
cd /opt/aegis-nexus
unzip -q -o AEGIS_NEXUS_BACKEND_V05_IMPORT_VALIDATION_WORKING.zip -d staging
bash staging/backend_v05/install_v05.sh
```

Expected unit/contract result: `26 passed`.

After installation, run the synthetic JSON smoke test:

```bash
/opt/aegis-nexus/scripts/run_v05_import_smoke.sh
```

The smoke test asks for the Admin password interactively and creates one new
synthetic draft model through upload → validate → preview → commit.
