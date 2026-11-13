# CHANGELOG V14.6a — API/contract 0.15.0-working

- External training eligibility: one PostgreSQL policy `ml_external_training_blockers` (validation and
  profile complete, asset checksum attested, approved with two independent approvers, review checksum,
  provenance with `model_training`, retention, V14.4 blockers, profiled target). Used by the new API, the
  mapping guards, the `ml_training_run` guard and the existing `training_eligible` field.
- **Behaviour change (B1):** an approved version whose provenance lacks `model_training` (for example only
  `model_validation`) now reports `training_eligible=false`.
- Versioned feature mappings with two-person approval (`ml_feature_mapping`, `ml_feature_mapping_decision`),
  first reject is final, supersede on newer approval, administrative revocation
  (`python -m aegis_nexus.cli.revoke_feature_mapping`).
- Seven endpoints under `/api/v1/ml/external-training` with ETag/If-Match (428/412), CSRF, RBAC and
  privacy-safe audit; `ml-capabilities.approved_external` added.
- New permissions `ml_external_training:read`, `ml_external_mapping:edit|approve|revoke` (Modeler: none).
- AEGIS-CANON-1 canonical JSON and domain-separated checksums with golden vectors.
- **B6:** `aegis_app` can no longer insert, update or delete `ml_training_run`; any insert/update is refused.
  External training stays disabled.
- Contract `0.15.0-working`: `openapi-v1.5.json`, `frontend/contract/openapi-0.15.0-working.json`,
  regenerated types and `permissions.json`; image tag `aegis-nexus-api:0.15.0-working`.
- Continuous (numeric score) targets: migration `0010_external_mapping_continuous_target.sql`, optional
  `positive_label` and `min_positive` (required for binary, forbidden for continuous), missing-ratio check
  (experimental 50 % threshold).
- Frontend: feature mapping card (eligibility, versions, suggested draft editor, submission, two-person review);
  `PUT` support in the HTTP client; contract tests for all seven external-training operations.
