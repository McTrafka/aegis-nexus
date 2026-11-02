# V08 implementation notes

Status: **IN REVIEW**. Results remain synthetic and are not production risk,
availability or financial-loss estimates.

## Monte Carlo contract

`MonteCarloPlan` derives each iteration seed with the existing
`SHA256-TO-UINT64-0.1` scheme. Identical immutable inputs, master seed and
iteration count produce identical simulation statistics. The maximum remains
5,000 iterations per run.
An additional five-million work-unit budget bounds iterations multiplied by
model components, dependencies and common-cause targets.

Each iteration independently samples:

- scenario seed occurrence using `initial_failure_probability`;
- dependency propagation using `weight × propagation_probability`;
- common-cause occurrence using `conditional_probability`;
- each common-cause target using `shock_strength`.

The result stores mean `IMPACT-1.0`, P50/P90/P95, a two-sided 95% confidence
interval for the mean and the trace of the iteration closest to P50.

## Redundancy and recovery

Redundancy affects mapped business-service availability:

- active/passive uses primary/reserve roles and `failover_delay_steps`;
- active/active reports the available-member fraction;
- k-of-n reaches full availability when at least `min_required` members are
  available.

Component recovery rules are evaluated in every iteration. Redundancy does not
silently alter component state or block graph propagation.

## Lifecycle and cancellation

Monte Carlo runs use the existing queued/running/completed/failed/
cancel-requested/cancelled lifecycle. Progress and completed iterations are
persisted in bounded increments. Cancellation is checked between iterations.

Controls remain a V09 foundation and non-null control sets are rejected. ML
feature extraction remains `synthetic_only`; model training and inference are
not enabled.
