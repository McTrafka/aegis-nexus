# AEGIS NEXUS Backend V10 — Export, Frozen API and Web UI

Status: **IN REVIEW**

Base checkpoint: `v0.9-controls-comparison`
Target image: `aegis-nexus-api:0.10.0-working`
Frozen API contract: `1.0`

V10 turns the backend into the first operator-facing MVP+ slice:

- recent simulation-run listing for authenticated users;
- result export in canonical JSON and normalized CSV;
- paired-comparison export in canonical JSON and normalized CSV;
- SHA-256 digest and attachment metadata on every export;
- audited export operations under existing RBAC permissions;
- committed OpenAPI v1.0 snapshot with byte-stable regression check;
- built-in responsive web UI for login, models, runs, results and comparisons;
- strict browser security headers and same-origin session/CSRF handling;
- backward-compatible V07–V09 execution and smoke flows.

No PostgreSQL migration is required. V10 reads the existing immutable result
documents and writes only normal audit events.

## Install

```bash
cd /opt/aegis-nexus
unzip -q -o AEGIS_NEXUS_BACKEND_V10_EXPORT_API_UI_WORKING.zip -d staging
bash staging/backend_v10/install_v10.sh
```

Expected unit and contract result: `52 passed`.

After installation, run:

```bash
/opt/aegis-nexus/scripts/run_v10_export_ui_smoke.sh
```

The smoke test uses the completed V09 baseline/treated pair, verifies the UI,
frozen API contract, all four export variants, export digests and paired
comparison. The UI is served at `/ui/` through the same origin as the API.
