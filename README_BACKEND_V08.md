# AEGIS NEXUS Backend V08 — Monte Carlo Simulation

Status: **IN REVIEW**

Base checkpoint: `v0.7-simulation-engine`
Target image: `aegis-nexus-api:0.8.0-working`

V08 promotes the Monte Carlo foundation into an executable simulation mode:

- reproducible per-iteration seeds derived from an unsigned 64-bit master seed;
- probabilistic scenario seeds and dependency propagation;
- common-cause events with independently sampled occurrence and targets;
- active/passive, active/active and k-of-n service redundancy evaluation;
- recovery processing in deterministic and Monte Carlo runs;
- mean impact score, P50/P90/P95 and 95% confidence interval;
- representative P50 cascade trace;
- iteration progress and cooperative cancellation;
- deterministic-run compatibility retained;
- controls and ML inference remain explicitly non-executable.

No PostgreSQL migration is required. Existing R05 migration `0002` already
contains common-cause, iteration, quantile and confidence-interval storage.

## Install

```bash
cd /opt/aegis-nexus
unzip -q -o AEGIS_NEXUS_BACKEND_V08_MONTE_CARLO_WORKING.zip -d staging
bash staging/backend_v08/install_v08.sh
```

Expected unit and contract result: `44 passed`.

Run the end-to-end Monte Carlo flow after installation:

```bash
/opt/aegis-nexus/scripts/run_v08_monte_carlo_smoke.sh
```

The smoke test creates published inputs, executes two 200-iteration runs with
the same master seed, verifies reproducibility, distribution statistics,
representative trace and Admin approval.
