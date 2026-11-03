# AEGIS NEXUS Backend V09 — Protective Controls and Paired Comparison

Status: **IN REVIEW**

Base checkpoint: `v0.8-monte-carlo`
Target image: `aegis-nexus-api:0.9.0-working`

V09 turns the controls foundation into an executable treatment layer:

- versioned protective controls and model-bound control sets;
- draft/published lifecycle with optimistic concurrency and immutable publication;
- failure-probability, propagation-probability and recovery-time multipliers;
- deterministic and Monte Carlo execution with control provenance in every result;
- strict paired baseline/treated comparison using the same immutable inputs and seed;
- impact, quantile, service and component deltas;
- synthetic-only labeling, audit events and existing RBAC enforcement;
- backward-compatible V07 deterministic and V08 Monte Carlo flows.

No PostgreSQL migration is required. Existing R05 migration `0002` already
contains protective-control, control-target, control-set and run association
storage. Comparison documents are computed on demand and are not persisted in
V09.

## Install

```bash
cd /opt/aegis-nexus
unzip -q -o AEGIS_NEXUS_BACKEND_V09_CONTROLS_COMPARISON_WORKING.zip -d staging
bash staging/backend_v09/install_v09.sh
```

Expected unit and contract result: `48 passed`.

Run the end-to-end treated simulation flow after installation:

```bash
/opt/aegis-nexus/scripts/run_v09_controls_comparison_smoke.sh
```

The smoke test publishes a protective control and control set, executes paired
200-iteration baseline and treated runs with the same master seed, verifies
control provenance and improvement, computes comparison deltas and approves the
treated result.
