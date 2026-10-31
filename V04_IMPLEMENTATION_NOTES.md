# V04 implementation notes

Status: **IN REVIEW**. This package is a working implementation proposal and
does not freeze product contracts.

## Revision 05 alignment

- Roles remain exactly `Admin`, `Modeler`, `Analyst`, `Viewer`.
- Modeler can manage infrastructure drafts but cannot publish models.
- Viewer can read published infrastructure only.
- Graph direction is `provider_id → dependent_id`.
- `weight` is dependency significance; `propagation_probability` is a separate
  conditional simulation parameter. Neither is described as a real attack
  probability.
- Self-loops and directed cycles return HTTP 422 with node, dependency and
  cycle-path identifiers.
- Published models are immutable through both API status checks and existing
  PostgreSQL triggers.
- Publication calculates a deterministic SHA-256 snapshot checksum.

## No schema migration

V04 uses existing R05 tables from migrations `0001` and `0002`. No migration
is included or executed.

## Working implementation details

- Pagination uses `limit` (1–200) and `offset`.
- Component and dependency limits are protective MVP limits, not measured
  performance claims.
- An empty DAG can technically be published because Revision 05 does not define
  a minimum component count. A simulation-ready completeness rule remains a
  Project Lead decision.
- Archived models are readable only by Admin in this slice.
- Business-service endpoints are deferred because the R05 OpenAPI skeleton does
  not define their paths.

## Required follow-up before contract freeze

1. Run the database integration smoke test against the local V04 container.
2. Confirm frontend request/response models and pagination fields.
3. Decide whether publication requires at least one component and one business
   service.
4. Decide whether archived models are visible to non-Admin roles.
5. Add CSV/JSON import as a separate revision.
