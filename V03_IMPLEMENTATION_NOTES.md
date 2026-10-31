# Revision 05 authentication implementation notes

Status: WORKING BASELINE, IN REVIEW.

No database migration is required for this increment. It uses the existing
`organization`, `app_user`, `user_role`, `auth_session` and `audit_event` tables
created by migration `0001`.

The following values remain configurable implementation defaults because
Revision 05 does not freeze exact values:

- session TTL: 480 minutes;
- failed-login limit: 5;
- temporary lock duration: 15 minutes;
- bootstrap password minimum: 12 characters.

The static permission matrix grants Viewer and Analyst coarse read/export
capabilities. Future resource endpoints must additionally enforce ownership,
publication and object-access predicates. In particular, Viewer export requires
a completed run and an approved result; the static permission alone is never
sufficient.

The Demo bootstrap command is intentionally one-time and refuses to run when an
organization already exists. Industrial provisioning, password recovery, MFA,
OIDC and LDAP remain outside this increment.
