# Changelog V10

## Added

- Authenticated simulation-run listing API.
- JSON and normalized CSV result exports.
- JSON and normalized CSV paired-comparison exports.
- Export SHA-256 response digests and audit events.
- Frozen OpenAPI contract version `1.0` and regression checker.
- Built-in responsive operator web UI.
- Browser CSP and Permissions-Policy security headers.
- Export, UI and API-contract tests and end-to-end smoke test.

## Changed

- Application advanced to `0.10.0-working` and simulator metadata to `0.10.0`.
- Root URL now redirects to `/ui/`.
- OpenAPI description now identifies the v1.0 contract.

## Database

- No new migration; existing R05 tables and audit events are used.
