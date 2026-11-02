# AEGIS NEXUS Backend V07 — Deterministic Simulation Engine

Status: **IN REVIEW**

Base checkpoint: `v0.6-model-lifecycle`
Target image: `aegis-nexus-api:0.7.0-working`

V07 adds an executable deterministic simulation vertical slice:

- published scenario versions with typed seeds and recovery rules;
- published deterministic parameter sets;
- idempotent simulation-run creation with a required `Idempotency-Key`;
- queued/running/completed/failed/cancel lifecycle;
- deterministic DAG cascade and recovery execution;
- result contract `1.1` using impact method `IMPACT-1.0`;
- stored component results, service results and cascade trace;
- Admin result approval;
- synthetic-only ML feature extraction;
- explicit, non-executable foundations for Monte Carlo and controls.

No PostgreSQL migration is required. V07 uses the R05 simulation schema already
installed with migration `0002`.

## Install

```bash
cd /opt/aegis-nexus
unzip -q -o AEGIS_NEXUS_BACKEND_V07_SIMULATION_ENGINE_WORKING.zip -d staging
bash staging/backend_v07/install_v07.sh
```

Expected unit and contract result: `38 passed`.

After installation, run the single end-to-end flow:

```bash
/opt/aegis-nexus/scripts/run_v07_simulation_smoke.sh
```

It asks for the Admin password, creates and publishes isolated test inputs,
executes one deterministic run, verifies idempotency/result/trace/foundations,
and approves the result.
