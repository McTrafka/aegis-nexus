# Changelog V14.3.2

## Added

- Profiling API for quarantined CSV, JSON and NDJSON external datasets.
- Persistence of dataset versions, profiles, columns and findings (migration `0005` tables).
- Dataset version list and detail endpoints.
- Persistence-free profiling orchestration with path containment and SHA-256 re-verification.
- OpenAPI, frontend contract copy and generated TypeScript types synchronized.

## Security

- No raw values or fingerprints are returned by the API.
- External dataset versions remain non-approved and training-ineligible.
