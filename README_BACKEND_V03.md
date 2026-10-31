# AEGIS NEXUS Backend v0.3 Auth and RBAC

Status: WORKING BASELINE. Revision 05 remains IN REVIEW.

This increment adds local Argon2id authentication, hashed server-side sessions,
CSRF protection, secure cookies, an initial Admin bootstrap CLI, immutable audit
events and a server-side permission matrix for Admin, Modeler, Analyst and Viewer.

## API

- `POST /api/v1/auth/login`
- `POST /api/v1/auth/logout`
- `GET /api/v1/auth/me`

## Configurable working defaults

- session lifetime: 480 minutes;
- failed-login limit: 5;
- lock duration: 15 minutes;
- minimum bootstrap password length: 12 characters.

These values are implementation defaults, not frozen product requirements.

## Security properties

- raw passwords, session tokens and CSRF tokens are never stored in PostgreSQL;
- session and CSRF cookies use `Secure` and `SameSite=Strict`;
- session cookie is `HttpOnly`;
- state-changing authenticated requests require the CSRF cookie and matching
  `X-CSRF-Token` header;
- Modeler remains restricted to infrastructure and import operations.
