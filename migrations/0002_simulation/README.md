# Migration 0002 — Simulation persistence

Status: WORKING BASELINE, documentation remains IN REVIEW.

## Scope

- scenarios and scenario versions;
- initial conditions and recovery;
- common-cause events;
- simulation parameter sets;
- protective controls and control sets;
- simulation runs and polling state;
- cascade and recovery traces;
- component and service results;
- result publication approval.

## Apply

Apply after migration `0001` using the `aegis_migrator` database role.

## Rollback

The down migration is destructive and is intended only for development.
After application data exists, use the verified PostgreSQL restore procedure.
