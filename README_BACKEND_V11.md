# AEGIS NEXUS Backend V11 — Local Synthetic ML

V11 adds a fully local, synthetic-only machine-learning lifecycle on top of the V10.1 UI-access baseline.

## Included

- immutable datasets assembled only from completed synthetic simulation results;
- `ML-FEATURES-2.0` input schema without target leakage;
- deterministic local ridge-regression training without cloud services;
- leave-one-out validation metrics (`MAE`, `RMSE`, `R²`);
- versioned draft/published model registry;
- bounded impact-score inference with risk bands;
- dataset, model and prediction checksums plus audit events;
- ML registry panel in the operator UI;
- additive ML API while preserving frozen v1.0 routes;
- idempotent PostgreSQL migration and end-to-end smoke test.

## Install

Baseline must be clean and tagged `v0.10.1-ui-access`.

```bash
cd /opt/aegis-nexus
unzip -q -o /root/AEGIS_NEXUS_BACKEND_V11_LOCAL_SYNTHETIC_ML_WORKING.zip -d staging
bash staging/backend_v11/install_v11.sh
/opt/aegis-nexus/scripts/run_v11_ml_smoke.sh
```

The installer builds, runs unit tests, applies the idempotent ML migration, deploys the API and verifies runtime capabilities. It leaves V11 uncommitted for review.

## Guardrails

- `synthetic_only=true` is persisted on datasets, models and predictions.
- No external ML API, remote telemetry or cloud training service is used.
- The feature vector contains only run inputs and topology statistics; the impact target is stored separately.
- V10.1 LAN access remains bound to `192.168.1.192:8000` with the dedicated edge network.
- The demo uses HTTP and `AEGIS_COOKIE_SECURE=false`; production requires HTTPS and secure cookies.
