# AEGIS NEXUS V13 — Risk and Response

## Added

- Organization-scoped information-risk register with immutable codes and optimistic concurrency.
- Versioned 5×5 inherent/residual assessments using `RISK-MATRIX-5X5-1.0`.
- Risk-to-model, simulation-run and infrastructure-component links.
- Response actions for mitigate, transfer, accept and avoid, including owner, due date, status and evidence.
- Risk dashboard totals by status/band plus open and overdue action counts.
- Typed OpenAPI 0.13.0 frontend integration for the Risk & Response page.
- V13 migration, backend tests, frontend contract tests and end-to-end smoke test.

## Compatibility

- Existing V12 simulation, controls, comparison, export and synthetic-only ML contracts remain available.
- The V13 database migration is additive and idempotent.
