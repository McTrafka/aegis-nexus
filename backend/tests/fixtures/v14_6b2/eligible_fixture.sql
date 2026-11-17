-- V14.6b.2 tests: a synthetic, eligible external dataset version with an approved feature
-- mapping, seeded by a superuser on a throw-away database (row triggers off while seeding).
-- No real data. Used by test_v14_6b2_owner_hardening.py only.
\set ON_ERROR_STOP 1
SET session_replication_role = replica;
\set O  '''aaaaaaaa-0000-4000-8000-000000000001'''
\set O2 '''aaaaaaaa-0000-4000-8000-000000000002'''
\set U  '''bbbbbbbb-0000-4000-8000-000000000001'''
\set A1 '''bbbbbbbb-0000-4000-8000-000000000002'''
\set A2 '''bbbbbbbb-0000-4000-8000-000000000003'''
\set M  '''bbbbbbbb-0000-4000-8000-000000000004'''
\set X2 '''bbbbbbbb-0000-4000-8000-000000000005'''
\set AS '''cccccccc-0000-4000-8000-000000000001'''
\set V  '''dddddddd-0000-4000-8000-000000000001'''
\set J  '''eeeeeeee-0000-4000-8000-000000000001'''
\set S  '''ffffffff-0000-4000-8000-000000000001'''
\set F  '''99999999-0000-4000-8000-000000000001'''
\set MP '''88888888-0000-4000-8000-000000000001'''
\set HA '''aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa'''
\set PC '''bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb'''
\set MC '''cccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccccc'''
\set PS '''dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd'''
\set PV '''eeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeeee'''
\set PW '''x2345678901234567890123'''

INSERT INTO organization (id, name, organization_type, timezone, status) VALUES
  (:O, 'Fixture org', 'bank', 'UTC', 'active'), (:O2, 'Other org', 'bank', 'UTC', 'inactive');
INSERT INTO app_user (id, organization_id, username, password_hash, status) VALUES
  (:U, :O, 'uploader', :PW, 'active'), (:A1, :O, 'admin1', :PW, 'active'),
  (:A2, :O, 'admin2', :PW, 'active'), (:M, :O, 'author', :PW, 'active'),
  (:X2, :O2, 'other-admin', :PW, 'active');
INSERT INTO user_role (user_id, role) VALUES (:U, 'Analyst'), (:A1, 'Admin'), (:A2, 'Admin'), (:M, 'Admin'), (:X2, 'Admin');
INSERT INTO ml_dataset_asset (id, organization_id, original_filename, storage_key, asset_format, detected_media_type,
                              byte_size, sha256, status, uploaded_by)
  VALUES (:AS, :O, 'f.csv', 'org/f.csv', 'csv', 'text/csv', 100, :HA, 'approved', :U);
INSERT INTO ml_external_dataset_version (id, organization_id, asset_id, name, version_no, status, target_column,
                                         row_count, column_count, normalized_checksum, created_by)
  VALUES (:V, :O, :AS, 'fixture', 1, 'approved', 'incident', 80, 3, :PC, :U);
INSERT INTO ml_dataset_profile (id, dataset_version_id, profiler_version, summary, missing_cell_count, duplicate_row_count, checksum)
  VALUES (gen_random_uuid(), :V, 'p1', '{"detector_ruleset": "r1"}', 0, 0, :PC);
INSERT INTO ml_dataset_column (id, dataset_version_id, ordinal_no, source_name, normalized_name, inferred_type, column_role, nullable) VALUES
  (gen_random_uuid(), :V, 0, 'component_ref', 'component_ref', 'string', 'group', false),
  (gen_random_uuid(), :V, 1, 'zone', 'zone', 'string', 'feature', false),
  (gen_random_uuid(), :V, 2, 'incident', 'incident', 'integer', 'target', false);
INSERT INTO ml_dataset_validation_job (id, organization_id, asset_id, dataset_name, status, profiler_version, max_rows,
                                       asset_status_before, dataset_version_id, outcome, requested_by, completed_at)
  VALUES (:J, :O, :AS, 'fixture', 'completed', 'p1', 1000, 'quarantined', :V, 'profiled', :U, now());
INSERT INTO audit_event (id, organization_id, actor_user_id, action, object_type, object_id, result, correlation_id, before_hash, after_hash)
  VALUES (gen_random_uuid(), :O, :U, 'ml.external_datasets.validation_job.complete', 'job', :J, 'success', 'fixture-corr', :HA, :PC);
-- A personal-data finding verified as false positive (exercises ml_finding_verified_false_positive).
INSERT INTO ml_data_finding (id, dataset_version_id, finding_type, severity, column_name, location_document, status)
  VALUES (:F, :V, 'personal_data', 'warning', 'zone', '{"code": "pii.email"}', 'false_positive');
INSERT INTO ml_data_finding_resolution (id, organization_id, finding_id, decision, rationale, decided_by)
  VALUES (gen_random_uuid(), :O, :F, 'false_positive', 'synthetic false positive', :A1);
INSERT INTO audit_event (id, organization_id, actor_user_id, action, object_type, object_id, result, correlation_id)
  VALUES (gen_random_uuid(), :O, :A1, 'ml.external_datasets.finding.resolve', 'finding', :F, 'success', 'fixture-corr');
INSERT INTO ml_dataset_review_submission (id, organization_id, dataset_version_id, submitted_by, profile_checksum, status, decided_at)
  VALUES (:S, :O, :V, :U, :PC, 'approved', now());
INSERT INTO ml_dataset_approval (id, dataset_version_id, decision, submitted_by, decided_by, rationale, profile_checksum, review_submission_id, organization_id) VALUES
  (gen_random_uuid(), :V, 'approved', :U, :A1, 'approved fixture', :PC, :S, :O),
  (gen_random_uuid(), :V, 'approved', :U, :A2, 'approved fixture', :PC, :S, :O);
INSERT INTO ml_dataset_provenance (dataset_version_id, source_owner, lawful_basis, permitted_purpose, license_or_terms,
                                   contains_personal_data, retention_until, recorded_by)
  VALUES (:V, 'synthetic', 'synthetic', 'model_training', 'synthetic', false, current_date + 365, :U);
INSERT INTO ml_feature_mapping (id, organization_id, dataset_version_id, version_no, status, feature_schema_version, split_strategy,
                                target_column, target_kind, positive_label, mapping_document, mapping_checksum, profile_checksum,
                                provenance_checksum, policy_snapshot, policy_snapshot_checksum, created_by, submitted_by,
                                submitted_at, decided_at)
  VALUES (:MP, :O, :V, 1, 'approved', 'v1', 'group', 'incident', 'binary', '1',
          '{"columns": [{"column": "component_ref", "role": "group"}, {"column": "zone", "role": "feature"}, {"column": "incident", "role": "target"}]}',
          :MC, :PC, :PV, '{}', :PS, :M, :M, now(), now());
INSERT INTO ml_feature_mapping_decision (id, organization_id, mapping_id, voter_id, decision, rationale, mapping_checksum, policy_snapshot_checksum) VALUES
  (gen_random_uuid(), :O, :MP, :A1, 'approve', 'approve fixture', :MC, :PS),
  (gen_random_uuid(), :O, :MP, :A2, 'approve', 'approve fixture', :MC, :PS);
SET session_replication_role = origin;
SELECT 'blockers:' || coalesce(string_agg(reason, ','), 'none') FROM ml_external_training_blockers(:V, :O);
