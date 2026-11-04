# AEGIS NEXUS V11.1 — Integrated operator frontend

V11.1 connects the React operator frontend to the real V11 API contract and moves the frontend container under Docker Compose management.

## Install

Baseline must be clean and tagged `v0.11-local-synthetic-ml`.

```bash
cd /opt/aegis-nexus
unzip -q -o /root/AEGIS_NEXUS_V11_1_FRONTEND_INTEGRATION_WORKING.zip -d staging
bash staging/backend_v11_1/install_v11_1.sh
/opt/aegis-nexus/scripts/run_v11_1_integration_smoke.sh
```

The UI is available at `http://192.168.1.192:8080/`.

