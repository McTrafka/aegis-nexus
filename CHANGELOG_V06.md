# Changelog V06

## Added

- model validation and submission endpoints;
- strong ETag and `If-Match` concurrency control;
- Admin-only archive endpoint;
- creation of a complete next draft version from published content;
- lifecycle audit events;
- V06 lifecycle unit, contract and smoke tests.

## Changed

- publication now requires the `validating` state;
- publication checksum covers the complete infrastructure snapshot;
- API working version is `0.6.0-working`.

## Database

- no migration required;
- existing R05 triggers continue to enforce published-model immutability.
