# AEGIS NEXUS Database Working Baseline R05

Status: WORKING IMPLEMENTATION BASELINE

This package is not READY FOR CONTRACT FREEZE. It implements the first database
slice required for infrastructure modelling and import validation.

## Files

- `0001_foundation.up.sql` creates the foundation schema.
- `0001_foundation.verify.sql` verifies objects, privileges and triggers.
- `0001_foundation.down.sql` removes the foundation schema and all its data.
- `IMPLEMENTATION_ASSUMPTIONS.md` records decisions that still require review.

## Apply

Apply only to the empty AEGIS NEXUS development database after a successful
backup. Run the migration as `aegis_migrator`, not as `aegis_app`.

The migration is transactional. Any SQL error rolls back the complete change.

## Rollback

The down migration is destructive. It is intended only for the empty development
database while validating migration `0001`. After application data exists, use
the verified PostgreSQL backup and restore procedure instead.

## Scope intentionally deferred

- scenarios and common-cause events;
- protective controls and control sets;
- simulation runs, traces and results;
- publication, comparisons and exports;
- ML model metadata and predictions.
