# AEGIS NEXUS Backend v0.2 Working Skeleton

Status: WORKING BASELINE. Revision 05 documentation remains IN REVIEW.

This package adds a FastAPI backend skeleton without changing the existing
PostgreSQL service or applying new database migrations.

Implemented endpoints:

- `GET /api/v1/health/live`
- `GET /api/v1/health/ready`
- `GET /api/v1/version`
- development OpenAPI at `/api/openapi.json`
- development Swagger UI at `/api/docs`

The API binds to host loopback only. Use an SSH tunnel for access from the
Windows workstation. Authentication and RBAC endpoints are deferred to v0.3.

