# V09 implementation notes

Status: **IN REVIEW**. Controls and comparisons remain synthetic and are not
production risk, availability, control-effectiveness or financial-loss
estimates.

## Control lifecycle and targeting

Protective controls and control sets use the existing R05 database schema.
Draft resources receive ETags; publication requires `If-Match`, records a
checksum and makes the resource immutable. A control set is bound to one
published infrastructure model and may reference only published protective
controls and targets belonging to that model.

V09 supports three explicit multiplier effects:

- `failure_probability_multiplier` on scenario-seed components;
- `propagation_probability_multiplier` on model dependencies;
- `recovery_time_multiplier` on component recovery rules or redundancy-group
  failover delay.

Probabilities are clamped to `[0, 1]`. Recovery and failover steps are rounded
up and clamped to `[0, 100]`. Input rows are copied before transformation, so a
treated run never mutates its published scenario or model.

Each result identifies the published control set and records effect-level
provenance: protective-control identity, target, multiplier, before/after value
and whether the effect matched an executable input.

## Paired comparison contract

`POST /api/v1/simulation-comparisons` accepts a completed baseline run with no
control set and a completed treated run with a control set. The endpoint
requires identical model, scenario version, parameter-set version, master seed
and iteration count.

Method `PAIRED-SEED-1.0` reports:

- absolute and relative `IMPACT-1.0` reduction;
- P50/P90/P95 reduction when Monte Carlo distributions are present;
- per-service availability change and impact reduction;
- per-component failure-frequency reduction.

The comparison is generated from immutable persisted result documents, marked
`synthetic_only` and audited. It is intentionally non-persistent in V09;
versioned comparison/export artifacts belong to V10.

## Compatibility and boundaries

Deterministic and Monte Carlo execution remain available. Earlier V07/V08 smoke
tests no longer assume that the controls foundation is disabled. ML feature
extraction remains `synthetic_only`; training and inference are not enabled.
