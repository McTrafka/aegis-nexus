# Changelog V09

## Added

- Protective-control create, read and publish API.
- Model-bound control-set create, read and publish API.
- Executable probability, propagation and recovery control effects.
- Effect-level provenance in treated simulation results.
- Paired baseline/treated comparison method `PAIRED-SEED-1.0`.
- Impact, quantile, service and component comparison deltas.
- Control-effect, comparison and end-to-end smoke tests.

## Changed

- Simulator advanced to `0.9.0` and image to `0.9.0-working`.
- Capabilities now advertise executable controls and paired comparisons.
- Simulation runs now accept published control sets compatible with the model.
- V07 and V08 regression smoke tests tolerate newly enabled foundations.

## Database

- No new migration; existing R05 migration `0002` is used.
- Comparison results are computed on demand and not persisted in V09.
