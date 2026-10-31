# AEGIS NEXUS R05 Working Implementation Assumptions

Status: WORKING BASELINE, NOT CONTRACT FREEZE

1. Revision 05 remains IN REVIEW. This package implements only the foundation slice.
2. Application users may currently hold multiple roles because the supplied DDL and OpenAPI use `user_role` and `roles[]`. Authorization semantics must be confirmed before user-management implementation.
3. Infrastructure model contents are mutable only while the model is `draft` or `validating`.
4. A published model is immutable. The only allowed parent-row transition is `published` to `archived` without changing model content.
5. DAG validation remains a transactional backend responsibility because a directed-cycle invariant is not a row-local SQL constraint.
6. Cross-model references are protected with composite foreign keys.
7. Redundancy membership is normalized into `redundancy_group_member` because the import contract contains a members collection.
8. Common-cause scenario entities are deferred to the scenario and simulation migration.
9. Authentication uses server-side sessions storing hashes only. Raw session and CSRF tokens are never stored.
10. Import jobs and validation issues are persisted because validation and commit are separate API operations.
11. UUID values are supplied by the application. The migration does not add a UUID-generation extension.
12. This package does not implement scenarios, controls, simulation runs, results, exports, comparisons or ML tables.
