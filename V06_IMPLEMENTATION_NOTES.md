# V06 implementation notes

Status: **IN REVIEW**. This package is a Demo MVP+ working checkpoint, not a
production certification claim.

## Lifecycle contract

- `POST /api/v1/models/{id}/validate` performs a dry-run validation.
- `POST /api/v1/models/{id}/submit` changes a valid draft to `validating`.
- `POST /api/v1/models/{id}/publish` is Admin-only and accepts only a submitted
  model.
- `POST /api/v1/models/{id}/archive` is Admin-only and preserves checksum and
  content.
- `POST /api/v1/models/{id}/versions` copies a published or archived model into
  a new draft with a new organization-wide `version_no`.

Modeler has draft CRUD, validation and submission permissions but does not
receive `model:publish`. Admin retains publication and archival authority.

## Optimistic concurrency

ETag covers the model record and all infrastructure content tables, including
business services and provenance imported in V05. Model-scoped mutations require
`If-Match`. Missing preconditions return HTTP 428; stale values return the
contract error HTTP 409 `resource.version_conflict`.

## Validation decisions

- At least one technical component is required for publication.
- Directed cycles and self-loops remain blocking errors.
- A missing business service is a warning, not a blocker, because the Project
  Lead decision on mandatory business-service coverage remains open.
- Publication recalculates validation and a SHA-256 content checksum inside the
  same database transaction.

## Version-copy scope

The new draft receives fresh UUIDs and copies components, dependencies, business
services, redundancy groups and members, service-component mappings, provenance
records and provenance links. Published rows remain unchanged.

No DDL change is introduced in V06.
