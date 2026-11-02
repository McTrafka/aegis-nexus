# V07 implementation notes

Status: **IN REVIEW**. This is a Demo MVP+ working checkpoint, not a production
validation or model-risk certification claim.

## Executable scope

The executable mode is deterministic only. A scenario seed changes component
state at a configured step. Dependencies propagate impact when
`weight × propagation_probability` meets the configured threshold. Recovery
rules move impacted components through recovery states. `IMPACT-1.0` is a
criticality-weighted time-severity score across all simulated steps.

Run creation requires published, mutually compatible model/scenario/parameter
inputs and a required `Idempotency-Key`. The key is stored only as a SHA-256
hash. Reuse with the same request returns the original run; reuse with a
different request returns a conflict.

Results and traces are persisted atomically before a run becomes `completed`.
Result approval remains Admin-only and is enforced by both API authorization
and the existing PostgreSQL trigger.

## Foundations included now

- **Monte Carlo:** unsigned 64-bit master seed, stable SHA-256-to-uint64
  per-iteration derivation, and a 5,000-iteration validation limit.
- **Controls:** typed targets, allowed effect parameters and duplicate-effect
  validation.
- **ML:** stable synthetic feature schema `CYBERRISK-FEATURES-0.1`, checksum and
  extraction from each deterministic result.

These foundations deliberately do not claim capabilities that are not yet
implemented. `/api/v1/simulation-capabilities` reports Monte Carlo and control
execution as false and ML inference as false. Monte Carlo parameter sets may be
defined and published for forward compatibility, but cannot create an
executable V07 run. A non-null control set is similarly rejected.

## Contract boundaries

- Result document schema: `1.1`
- Simulator version: `0.7.0`
- Impact method: `IMPACT-1.0`
- Validation status: `synthetic_only`
- Baseline run control set: `null`
- No empirical calibration, stochastic execution, control-effect application,
  ML training or ML inference is claimed.
