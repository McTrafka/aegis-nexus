-- Synthetic V14.5-era state for the V14.6a upgrade-path test (schema 0001-0008).
-- Three approved external dataset versions, as on a server that approved them
-- under 0.14.x. Only generated identifiers, synthetic column names and
-- placeholder checksums: no dataset rows, no banking or personal data.
-- Triggers are bypassed (session_replication_role = replica) because this
-- simulates rows that were created by the governed V14.5 flow.
BEGIN;
SET LOCAL session_replication_role = replica;

INSERT INTO organization (id, name, organization_type, timezone, status) VALUES
    ('a0000000-0000-4000-8000-000000000001', 'Upgrade test org', 'bank', 'UTC', 'active');

INSERT INTO app_user (id, organization_id, username, password_hash, status) VALUES
    ('a0000000-0000-4000-8000-0000000000a1', 'a0000000-0000-4000-8000-000000000001', 'upgrade-uploader', repeat('x', 40), 'active'),
    ('a0000000-0000-4000-8000-0000000000a2', 'a0000000-0000-4000-8000-000000000001', 'upgrade-reviewer-1', repeat('x', 40), 'active'),
    ('a0000000-0000-4000-8000-0000000000a3', 'a0000000-0000-4000-8000-000000000001', 'upgrade-reviewer-2', repeat('x', 40), 'active');

-- n = 1: binary target "incident"; n = 2: score dataset (continuous impact_score);
-- n = 3: binary target, no provenance recorded.
INSERT INTO ml_dataset_asset (id, organization_id, original_filename, storage_key, asset_format,
                              declared_media_type, detected_media_type, byte_size, sha256, status, uploaded_by)
SELECT ('a0000000-0000-4000-8000-00000000010' || n)::uuid, 'a0000000-0000-4000-8000-000000000001',
       'synthetic_' || n || '.csv', 'upgrade-test/asset-' || n, 'csv', 'text/csv', 'text/csv',
       1000 + n, repeat(n::text, 64), 'approved', 'a0000000-0000-4000-8000-0000000000a1'
  FROM generate_series(1, 3) AS n;

INSERT INTO ml_external_dataset_version (id, organization_id, asset_id, name, version_no, status, target_column,
                                         row_count, column_count, normalized_checksum, created_by, approved_at)
SELECT ('a0000000-0000-4000-8000-00000000020' || n)::uuid, 'a0000000-0000-4000-8000-000000000001',
       ('a0000000-0000-4000-8000-00000000010' || n)::uuid, 'synthetic_' || n, 1, 'approved',
       CASE WHEN n = 2 THEN 'impact_score' ELSE 'incident' END,
       120, CASE WHEN n = 2 THEN 7 ELSE 4 END, repeat(chr(96 + n), 64),
       'a0000000-0000-4000-8000-0000000000a1', now()
  FROM generate_series(1, 3) AS n;

INSERT INTO ml_dataset_profile (id, dataset_version_id, profiler_version, summary, missing_cell_count,
                                duplicate_row_count, checksum)
SELECT ('a0000000-0000-4000-8000-00000000030' || n)::uuid, ('a0000000-0000-4000-8000-00000000020' || n)::uuid,
       'external-profiler-2.0', '{}'::jsonb, 0, 0, repeat(chr(96 + n), 64)
  FROM generate_series(1, 3) AS n;

INSERT INTO ml_dataset_column (id, dataset_version_id, ordinal_no, source_name, normalized_name,
                               inferred_type, column_role, nullable)
SELECT gen_random_uuid(), ('a0000000-0000-4000-8000-00000000020' || v.n)::uuid, c.ordinal_no, c.name, c.name,
       c.inferred_type, CASE WHEN c.name IN ('incident', 'impact_score') THEN 'target' ELSE 'feature' END, false
  FROM generate_series(1, 3) AS v(n)
  JOIN (VALUES
        (1, 0, 'component_ref', 'string'), (1, 1, 'zone', 'string'), (1, 2, 'load_ratio', 'number'), (1, 3, 'incident', 'integer'),
        (3, 0, 'component_ref', 'string'), (3, 1, 'zone', 'string'), (3, 2, 'load_ratio', 'number'), (3, 3, 'incident', 'integer'),
        (2, 0, 'run_id', 'string'), (2, 1, 'split_group_id', 'string'), (2, 2, 'scenario_type', 'string'),
        (2, 3, 'scenario_type_ru', 'string'), (2, 4, 'likelihood', 'number'), (2, 5, 'created_at', 'string'),
        (2, 6, 'impact_score', 'number')
       ) AS c(version_n, ordinal_no, name, inferred_type) ON c.version_n = v.n;

INSERT INTO ml_dataset_provenance (dataset_version_id, source_owner, source_uri, lawful_basis, permitted_purpose,
                                   license_or_terms, contains_personal_data, retention_until, recorded_by)
SELECT ('a0000000-0000-4000-8000-00000000020' || n)::uuid, 'Synthetic Risk Office', NULL, 'consent',
       'model_training,model_validation', 'Synthetic test data', false,
       CASE WHEN n = 2 THEN NULL ELSE DATE '2030-12-31' END, 'a0000000-0000-4000-8000-0000000000a1'
  FROM generate_series(1, 2) AS n;

INSERT INTO ml_dataset_review_submission (id, organization_id, dataset_version_id, submitted_by, profile_checksum,
                                          status, decided_at)
SELECT ('a0000000-0000-4000-8000-00000000040' || n)::uuid, 'a0000000-0000-4000-8000-000000000001',
       ('a0000000-0000-4000-8000-00000000020' || n)::uuid, 'a0000000-0000-4000-8000-0000000000a1',
       repeat(chr(96 + n), 64), 'approved', now()
  FROM generate_series(1, 3) AS n;

INSERT INTO ml_dataset_approval (id, dataset_version_id, decision, submitted_by, decided_by, rationale,
                                 profile_checksum, review_submission_id, organization_id)
SELECT gen_random_uuid(), ('a0000000-0000-4000-8000-00000000020' || n)::uuid, 'approved',
       'a0000000-0000-4000-8000-0000000000a1', r.reviewer, 'Independent synthetic review',
       repeat(chr(96 + n), 64), ('a0000000-0000-4000-8000-00000000040' || n)::uuid,
       'a0000000-0000-4000-8000-000000000001'
  FROM generate_series(1, 3) AS n
 CROSS JOIN (VALUES ('a0000000-0000-4000-8000-0000000000a2'::uuid),
                    ('a0000000-0000-4000-8000-0000000000a3'::uuid)) AS r(reviewer);

COMMIT;
