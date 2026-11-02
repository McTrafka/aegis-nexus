# Changelog V08

## Added

- Executable Monte Carlo simulation mode.
- Common-cause scenario input and persistence.
- Reproducible seed, probability and dependency sampling.
- Active/passive, active/active and k-of-n redundancy evaluation.
- P50/P90/P95 and 95% confidence interval output.
- Representative P50 trace, iteration progress and cancellation checks.
- Monte Carlo unit tests and end-to-end reproducibility smoke test.

## Changed

- Simulator advanced to `0.8.0` and image to `0.8.0-working`.
- Capabilities now advertise deterministic and Monte Carlo execution.
- Deterministic results retain backward-compatible result schema `1.1`.

## Database

- No new migration; existing R05 migration `0002` is used.
