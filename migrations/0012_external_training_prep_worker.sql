-- V14.6b: external dataset preparation worker (``prepare`` jobs only).
-- Forward-only and additive. Adds the prepare-job queue with lease, heartbeat,
-- retry and terminal immutability, the aegis_worker role and SECURITY DEFINER
-- functions. No training, model, inference or publication object is created and
-- the ml_training_run guards of 0009 are left untouched.
BEGIN;

DO $$ BEGIN
    CREATE TYPE ml_prep_job_status AS ENUM ('queued', 'running', 'succeeded', 'failed', 'cancelled');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

-- Worker role: no login here (LOGIN and a password are granted by a separate,
-- approved activation step), no inheritance, no table privileges at all.
DO $$ BEGIN
    CREATE ROLE aegis_worker NOLOGIN NOINHERIT;
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE ml_training_prep_job (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    dataset_version_id uuid NOT NULL,
    mapping_id uuid NOT NULL,
    status ml_prep_job_status NOT NULL DEFAULT 'queued',
    mapping_checksum char(64) NOT NULL CHECK (mapping_checksum ~ '^[0-9a-f]{64}$'),
    profile_checksum char(64) NOT NULL CHECK (profile_checksum ~ '^[0-9a-f]{64}$'),
    policy_snapshot_checksum char(64) NOT NULL CHECK (policy_snapshot_checksum ~ '^[0-9a-f]{64}$'),
    asset_sha256 char(64) NOT NULL CHECK (asset_sha256 ~ '^[0-9a-f]{64}$'),
    config jsonb NOT NULL CHECK (jsonb_typeof(config) = 'object' AND octet_length(config::text) <= 4096),
    config_checksum char(64) NOT NULL CHECK (config_checksum ~ '^[0-9a-f]{64}$'),
    attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 3),
    lease_owner varchar(128),
    lease_token uuid,
    lease_expires_at timestamptz,
    heartbeat_at timestamptz,
    result jsonb CHECK (result IS NULL OR (jsonb_typeof(result) = 'object' AND octet_length(result::text) <= 16384)),
    result_checksum char(64) CHECK (result_checksum IS NULL OR result_checksum ~ '^[0-9a-f]{64}$'),
    failure_code varchar(64) CHECK (failure_code IS NULL OR failure_code IN (
        'checksum_drift.mapping', 'checksum_drift.profile', 'checksum_drift.policy_snapshot',
        'checksum_drift.asset', 'checksum_drift.config', 'policy.blocked', 'mapping.not_approved',
        'mapping.unsupported', 'accounting.row_count_mismatch', 'accounting.sum_mismatch',
        'schema.header_mismatch', 'schema.type_mismatch', 'split.group_overlap', 'split.min_rows',
        'limits.rows_exceeded', 'limits.timeout', 'limits.memory', 'lease_expired', 'internal_error')),
    requested_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    finished_at timestamptz,
    FOREIGN KEY (dataset_version_id, organization_id)
        REFERENCES ml_external_dataset_version (id, organization_id),
    FOREIGN KEY (mapping_id, organization_id) REFERENCES ml_feature_mapping (id, organization_id),
    FOREIGN KEY (requested_by, organization_id) REFERENCES app_user (id, organization_id),
    CHECK (attempt <= max_attempts),
    CHECK ((status = 'succeeded') = (result IS NOT NULL AND result_checksum IS NOT NULL)),
    CHECK ((status = 'failed') = (failure_code IS NOT NULL)),
    CHECK ((status = 'running') = (lease_token IS NOT NULL AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)),
    CHECK ((status IN ('succeeded', 'failed', 'cancelled')) = (finished_at IS NOT NULL))
);

-- One active (queued or running) job per dataset version + mapping.
CREATE UNIQUE INDEX ux_ml_training_prep_job_active
    ON ml_training_prep_job (dataset_version_id, mapping_id) WHERE status IN ('queued', 'running');
CREATE INDEX ix_ml_training_prep_job_queue
    ON ml_training_prep_job (created_at, id) WHERE status = 'queued';
CREATE INDEX ix_ml_training_prep_job_lease
    ON ml_training_prep_job (lease_expires_at) WHERE status = 'running';
CREATE INDEX ix_ml_training_prep_job_version
    ON ml_training_prep_job (organization_id, dataset_version_id, created_at DESC);

-- ----------------------------------------------------------------------- guards
CREATE OR REPLACE FUNCTION ml_training_prep_job_insert_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status <> 'queued' OR NEW.attempt <> 0 OR NEW.lease_token IS NOT NULL
       OR NEW.result IS NOT NULL OR NEW.started_at IS NOT NULL OR NEW.finished_at IS NOT NULL THEN
        RAISE EXCEPTION 'a prepare job starts queued and empty' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM ml_feature_mapping m
         WHERE m.id = NEW.mapping_id AND m.organization_id = NEW.organization_id
           AND m.dataset_version_id = NEW.dataset_version_id AND m.status = 'approved'
           AND m.mapping_checksum = NEW.mapping_checksum
           AND m.policy_snapshot_checksum = NEW.policy_snapshot_checksum
           AND m.profile_checksum = NEW.profile_checksum
    ) THEN
        RAISE EXCEPTION 'prepare jobs need the approved mapping and its checksums' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM ml_external_training_blockers(NEW.dataset_version_id, NEW.organization_id)) THEN
        RAISE EXCEPTION 'dataset version is not eligible' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION ml_training_prep_job_update_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status IN ('succeeded', 'failed', 'cancelled') THEN
        RAISE EXCEPTION 'a finished prepare job is immutable' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id OR NEW.organization_id IS DISTINCT FROM OLD.organization_id
       OR NEW.dataset_version_id IS DISTINCT FROM OLD.dataset_version_id
       OR NEW.mapping_id IS DISTINCT FROM OLD.mapping_id
       OR NEW.mapping_checksum IS DISTINCT FROM OLD.mapping_checksum
       OR NEW.profile_checksum IS DISTINCT FROM OLD.profile_checksum
       OR NEW.policy_snapshot_checksum IS DISTINCT FROM OLD.policy_snapshot_checksum
       OR NEW.asset_sha256 IS DISTINCT FROM OLD.asset_sha256
       OR NEW.config IS DISTINCT FROM OLD.config OR NEW.config_checksum IS DISTINCT FROM OLD.config_checksum
       OR NEW.max_attempts IS DISTINCT FROM OLD.max_attempts
       OR NEW.requested_by IS DISTINCT FROM OLD.requested_by OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
        RAISE EXCEPTION 'prepare job identity and pinned checksums are immutable' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT (
        (OLD.status = 'queued' AND NEW.status IN ('running', 'cancelled'))
        OR (OLD.status = 'running' AND NEW.status IN ('running', 'succeeded', 'failed', 'queued'))
    ) THEN
        RAISE EXCEPTION 'invalid prepare job transition % -> %', OLD.status, NEW.status
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.attempt < OLD.attempt OR NEW.attempt > OLD.attempt + 1 THEN
        RAISE EXCEPTION 'attempt only grows by one on claim' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION ml_training_prep_job_no_delete() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'prepare jobs are never deleted' USING ERRCODE = 'check_violation';
END;
$$;

CREATE TRIGGER trg_ml_training_prep_job_insert BEFORE INSERT ON ml_training_prep_job
    FOR EACH ROW EXECUTE FUNCTION ml_training_prep_job_insert_guard();
CREATE TRIGGER trg_ml_training_prep_job_update BEFORE UPDATE ON ml_training_prep_job
    FOR EACH ROW EXECUTE FUNCTION ml_training_prep_job_update_guard();
CREATE TRIGGER trg_ml_training_prep_job_no_delete BEFORE DELETE ON ml_training_prep_job
    FOR EACH ROW EXECUTE FUNCTION ml_training_prep_job_no_delete();

-- ------------------------------------------------------------------- audit helper
CREATE OR REPLACE FUNCTION ml_prep_job_audit(
    p_job ml_training_prep_job, p_actor uuid, p_action text, p_result text, p_correlation_id text,
    p_code text DEFAULT NULL, p_checksum text DEFAULT NULL
) RETURNS void
LANGUAGE sql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
    INSERT INTO audit_event (id, organization_id, actor_user_id, actor_role, action, object_type,
                             object_id, result, correlation_id, after_hash, details)
    VALUES (gen_random_uuid(), p_job.organization_id, p_actor,
            CASE WHEN p_actor IS NULL THEN NULL ELSE 'Admin'::app_role END,
            'ml.external_training.prep_job.' || p_action, 'ml_training_prep_job', p_job.id, p_result,
            CASE WHEN char_length(coalesce(p_correlation_id, '')) BETWEEN 8 AND 128
                 THEN p_correlation_id ELSE 'worker:' || p_job.id::text END,
            p_checksum,
            jsonb_strip_nulls(jsonb_build_object(
                'job_id', p_job.id::text, 'mapping_id', p_job.mapping_id::text,
                'dataset_version_id', p_job.dataset_version_id::text,
                'status', p_job.status::text, 'attempt', p_job.attempt, 'code', p_code)));
$$;

-- ------------------------------------------------------------- application side
CREATE OR REPLACE FUNCTION ml_prep_job_enqueue(
    p_organization_id uuid, p_version_id uuid, p_mapping_id uuid, p_actor_id uuid,
    p_policy_snapshot_checksum text, p_config jsonb, p_config_checksum text, p_correlation_id text
) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    m record;
    v record;
    job ml_training_prep_job;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM app_user u JOIN user_role r ON r.user_id = u.id
                    WHERE u.id = p_actor_id AND u.organization_id = p_organization_id
                      AND u.status = 'active' AND r.role = 'Admin') THEN
        RAISE EXCEPTION 'prepare jobs require an active administrator' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT id, status::text AS status, mapping_checksum, profile_checksum, policy_snapshot_checksum
      INTO m FROM ml_feature_mapping
     WHERE id = p_mapping_id AND organization_id = p_organization_id AND dataset_version_id = p_version_id
       FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'feature mapping not found' USING ERRCODE = 'no_data_found';
    END IF;
    IF m.status <> 'approved' THEN
        RAISE EXCEPTION 'feature mapping is not approved' USING ERRCODE = 'check_violation';
    END IF;
    IF m.policy_snapshot_checksum <> p_policy_snapshot_checksum THEN
        RAISE EXCEPTION 'policy snapshot changed since approval' USING ERRCODE = 'check_violation';
    END IF;
    SELECT a.sha256 INTO v
      FROM ml_external_dataset_version d JOIN ml_dataset_asset a ON a.id = d.asset_id
     WHERE d.id = p_version_id AND d.organization_id = p_organization_id;
    INSERT INTO ml_training_prep_job (id, organization_id, dataset_version_id, mapping_id, mapping_checksum,
                                      profile_checksum, policy_snapshot_checksum, asset_sha256,
                                      config, config_checksum, requested_by)
    VALUES (gen_random_uuid(), p_organization_id, p_version_id, p_mapping_id, m.mapping_checksum,
            m.profile_checksum, m.policy_snapshot_checksum, btrim(v.sha256), p_config, p_config_checksum, p_actor_id)
    RETURNING * INTO job;
    PERFORM ml_prep_job_audit(job, p_actor_id, 'enqueue', 'success', p_correlation_id, NULL, job.config_checksum);
    RETURN job.id;
END;
$$;

CREATE OR REPLACE FUNCTION ml_prep_job_cancel(
    p_job_id uuid, p_organization_id uuid, p_actor_id uuid, p_correlation_id text
) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    job ml_training_prep_job;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM app_user u JOIN user_role r ON r.user_id = u.id
                    WHERE u.id = p_actor_id AND u.organization_id = p_organization_id
                      AND u.status = 'active' AND r.role = 'Admin') THEN
        RAISE EXCEPTION 'cancelling requires an active administrator' USING ERRCODE = 'insufficient_privilege';
    END IF;
    UPDATE ml_training_prep_job
       SET status = 'cancelled', finished_at = clock_timestamp(), updated_at = clock_timestamp()
     WHERE id = p_job_id AND organization_id = p_organization_id AND status = 'queued'
    RETURNING * INTO job;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    PERFORM ml_prep_job_audit(job, p_actor_id, 'cancel', 'success', p_correlation_id);
    RETURN true;
END;
$$;

-- ------------------------------------------------------------------ worker side
CREATE OR REPLACE FUNCTION ml_prep_job_claim(p_worker text, p_lease_seconds integer)
RETURNS TABLE (job_id uuid, lease_token uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    job ml_training_prep_job;
BEGIN
    IF p_lease_seconds NOT BETWEEN 10 AND 900 OR char_length(coalesce(p_worker, '')) NOT BETWEEN 1 AND 128 THEN
        RAISE EXCEPTION 'invalid claim parameters' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    UPDATE ml_training_prep_job j
       SET status = 'running', lease_owner = p_worker, lease_token = gen_random_uuid(),
           lease_expires_at = clock_timestamp() + make_interval(secs => p_lease_seconds),
           heartbeat_at = clock_timestamp(), started_at = coalesce(j.started_at, clock_timestamp()),
           attempt = j.attempt + 1, updated_at = clock_timestamp()
     WHERE j.id = (SELECT q.id FROM ml_training_prep_job q
                    WHERE q.status = 'queued' AND q.attempt < q.max_attempts
                    ORDER BY q.created_at, q.id FOR UPDATE SKIP LOCKED LIMIT 1)
    RETURNING j.* INTO job;
    IF NOT FOUND THEN
        RETURN;
    END IF;
    PERFORM ml_prep_job_audit(job, NULL, 'claim', 'success', NULL);
    job_id := job.id;
    lease_token := job.lease_token;
    RETURN NEXT;
END;
$$;

CREATE OR REPLACE FUNCTION ml_prep_job_heartbeat(p_job_id uuid, p_lease_token uuid, p_lease_seconds integer)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
BEGIN
    IF p_lease_seconds NOT BETWEEN 10 AND 900 THEN
        RAISE EXCEPTION 'invalid lease' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    UPDATE ml_training_prep_job
       SET lease_expires_at = clock_timestamp() + make_interval(secs => p_lease_seconds),
           heartbeat_at = clock_timestamp(), updated_at = clock_timestamp()
     WHERE id = p_job_id AND status = 'running' AND lease_token = p_lease_token
       AND lease_expires_at > clock_timestamp();
    RETURN FOUND;
END;
$$;

CREATE OR REPLACE FUNCTION ml_prep_job_complete(
    p_job_id uuid, p_lease_token uuid, p_result jsonb, p_result_checksum text
) RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    job ml_training_prep_job;
    v_rows bigint;
    v_allowed text[] := ARRAY['rows_read', 'rows', 'excluded', 'groups', 'group_overlap', 'design_width',
                              'levels_per_categorical', 'split_checksum', 'preprocessing_checksum',
                              'config_checksum', 'result_checksum'];
BEGIN
    IF jsonb_typeof(p_result) <> 'object' OR NOT (p_result ?& v_allowed)
       OR EXISTS (SELECT 1 FROM jsonb_object_keys(p_result) k WHERE k <> ALL (v_allowed))
       OR p_result->>'result_checksum' IS DISTINCT FROM p_result_checksum
       OR (p_result->>'group_overlap')::int <> 0
       OR (p_result->'rows'->>'train')::bigint + (p_result->'rows'->>'validation')::bigint
          + (p_result->'rows'->>'test')::bigint
          + coalesce((SELECT sum(value::bigint) FROM jsonb_each_text(p_result->'excluded')), 0)
          <> (p_result->>'rows_read')::bigint THEN
        RAISE EXCEPTION 'prepare result does not satisfy the accounting contract' USING ERRCODE = 'check_violation';
    END IF;
    SELECT d.row_count INTO v_rows
      FROM ml_training_prep_job j JOIN ml_external_dataset_version d ON d.id = j.dataset_version_id
     WHERE j.id = p_job_id;
    IF v_rows IS DISTINCT FROM (p_result->>'rows_read')::bigint THEN
        RAISE EXCEPTION 'prepare result row count differs from the profiled version' USING ERRCODE = 'check_violation';
    END IF;
    UPDATE ml_training_prep_job
       SET status = 'succeeded', result = p_result, result_checksum = p_result_checksum,
           lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
           finished_at = clock_timestamp(), updated_at = clock_timestamp()
     WHERE id = p_job_id AND status = 'running' AND lease_token = p_lease_token
       AND lease_expires_at > clock_timestamp()
    RETURNING * INTO job;
    IF NOT FOUND THEN
        RETURN false;
    END IF;
    PERFORM ml_prep_job_audit(job, NULL, 'complete', 'success', NULL, NULL, p_result_checksum);
    RETURN true;
END;
$$;

CREATE OR REPLACE FUNCTION ml_prep_job_fail(p_job_id uuid, p_lease_token uuid, p_code text)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    job ml_training_prep_job;
    v_retry boolean := p_code IN ('lease_expired', 'limits.memory', 'internal_error');
BEGIN
    SELECT * INTO job FROM ml_training_prep_job
     WHERE id = p_job_id AND status = 'running' AND lease_token = p_lease_token FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF v_retry AND job.attempt < job.max_attempts THEN
        UPDATE ml_training_prep_job
           SET status = 'queued', lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
               updated_at = clock_timestamp()
         WHERE id = p_job_id RETURNING * INTO job;
    ELSE
        UPDATE ml_training_prep_job
           SET status = 'failed', failure_code = p_code, lease_owner = NULL, lease_token = NULL,
               lease_expires_at = NULL, finished_at = clock_timestamp(), updated_at = clock_timestamp()
         WHERE id = p_job_id RETURNING * INTO job;
    END IF;
    PERFORM ml_prep_job_audit(job, NULL, 'fail', 'failed', NULL, p_code);
    RETURN job.status::text;
END;
$$;

CREATE OR REPLACE FUNCTION ml_prep_job_reap() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    job ml_training_prep_job;
    reaped integer := 0;
BEGIN
    FOR job IN SELECT * FROM ml_training_prep_job
                WHERE status = 'running' AND lease_expires_at <= clock_timestamp()
                FOR UPDATE SKIP LOCKED LOOP
        IF job.attempt < job.max_attempts THEN
            UPDATE ml_training_prep_job
               SET status = 'queued', lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
                   updated_at = clock_timestamp()
             WHERE id = job.id RETURNING * INTO job;
        ELSE
            UPDATE ml_training_prep_job
               SET status = 'failed', failure_code = 'lease_expired', lease_owner = NULL, lease_token = NULL,
                   lease_expires_at = NULL, finished_at = clock_timestamp(), updated_at = clock_timestamp()
             WHERE id = job.id RETURNING * INTO job;
        END IF;
        PERFORM ml_prep_job_audit(job, NULL, 'lease_expired', 'failed', NULL, 'lease_expired');
        reaped := reaped + 1;
    END LOOP;
    RETURN reaped;
END;
$$;

-- The only read interface of the worker (design §1.2): the inputs of the job it
-- holds, and nothing else. NULL unless the job is running, the lease token matches
-- and the lease has not expired. Returns pinned and current checksums, the mapping
-- document, profiled column names, row count, storage key and format, and the
-- governance metadata the policy-snapshot checksum is recomputed from (ids,
-- statuses, provenance record, blocker codes). No dataset cell values, no users,
-- sessions, audit events or other jobs.
CREATE OR REPLACE FUNCTION ml_prep_job_input(p_job_id uuid, p_lease_token uuid)
RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    job ml_training_prep_job;
    v_doc jsonb;
BEGIN
    IF p_job_id IS NULL OR p_lease_token IS NULL THEN
        RETURN NULL;
    END IF;
    SELECT * INTO job FROM ml_training_prep_job
     WHERE id = p_job_id AND status = 'running' AND lease_token = p_lease_token
       AND lease_expires_at > clock_timestamp();
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    SELECT jsonb_build_object(
               'job_id', job.id,
               'organization_id', job.organization_id,
               'dataset_version_id', job.dataset_version_id,
               'mapping_id', job.mapping_id,
               'pinned', jsonb_build_object(
                   'mapping', job.mapping_checksum, 'profile', job.profile_checksum,
                   'policy_snapshot', job.policy_snapshot_checksum, 'asset', job.asset_sha256,
                   'config', job.config_checksum),
               'current', jsonb_build_object(
                   'mapping', m.mapping_checksum, 'profile', p.checksum, 'asset', a.sha256),
               'mapping_status', m.status::text,
               'mapping_document', m.mapping_document,
               'row_count', d.row_count,
               'storage_key', a.storage_key,
               'asset_format', a.asset_format::text,
               'profile_columns', coalesce((
                   SELECT jsonb_agg(c.normalized_name ORDER BY c.ordinal_no)
                     FROM ml_dataset_column c WHERE c.dataset_version_id = d.id), '[]'::jsonb),
               'policy', jsonb_build_object(
                   'version_status', d.status::text,
                   'asset_sha256', a.sha256,
                   'profile_checksum', p.checksum,
                   'detector_ruleset', p.summary->'detector_ruleset',
                   'review_submission_id', s.id,
                   'approvals', coalesce((
                       SELECT jsonb_agg(jsonb_build_object('id', ap.id, 'decided_by', ap.decided_by) ORDER BY ap.id)
                         FROM ml_dataset_approval ap
                        WHERE ap.review_submission_id = s.id AND ap.decision = 'approved'), '[]'::jsonb),
                   'false_positive_overrides', coalesce((
                       SELECT jsonb_agg(jsonb_build_object('finding_id', f.id, 'code', f.location_document->>'code',
                                                           'column', f.column_name) ORDER BY f.id)
                         FROM ml_data_finding f
                        WHERE f.dataset_version_id = d.id
                          AND f.finding_type IN ('secret', 'personal_data', 'target_leakage', 'schema')
                          AND ml_finding_verified_false_positive(f.id)), '[]'::jsonb),
                   'blockers', coalesce((
                       SELECT jsonb_agg(DISTINCT b.reason ORDER BY b.reason)
                         FROM ml_external_training_blockers(d.id, d.organization_id) b), '[]'::jsonb),
                   'provenance', (
                       SELECT jsonb_build_object(
                                  'source_owner', pv.source_owner, 'source_uri', pv.source_uri,
                                  'lawful_basis', pv.lawful_basis, 'permitted_purpose', pv.permitted_purpose,
                                  'license_or_terms', pv.license_or_terms,
                                  'contains_personal_data', pv.contains_personal_data,
                                  'retention_until', pv.retention_until, 'recorded_by', pv.recorded_by,
                                  'recorded_at', pv.recorded_at)
                         FROM ml_dataset_provenance pv WHERE pv.dataset_version_id = d.id)))
      INTO v_doc
      FROM ml_feature_mapping m
      JOIN ml_external_dataset_version d
        ON d.id = job.dataset_version_id AND d.organization_id = job.organization_id
      JOIN ml_dataset_asset a ON a.id = d.asset_id
      JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
      LEFT JOIN ml_dataset_review_submission s ON s.dataset_version_id = d.id
     WHERE m.id = job.mapping_id AND m.organization_id = job.organization_id;
    RETURN v_doc;
END;
$$;

-- ------------------------------------------------------------------------ grants
REVOKE ALL ON ml_training_prep_job FROM PUBLIC;
REVOKE ALL ON FUNCTION
    ml_prep_job_audit(ml_training_prep_job, uuid, text, text, text, text, text),
    ml_prep_job_enqueue(uuid, uuid, uuid, uuid, text, jsonb, text, text),
    ml_prep_job_cancel(uuid, uuid, uuid, text),
    ml_prep_job_claim(text, integer),
    ml_prep_job_heartbeat(uuid, uuid, integer),
    ml_prep_job_complete(uuid, uuid, jsonb, text),
    ml_prep_job_fail(uuid, uuid, text),
    ml_prep_job_reap(),
    ml_prep_job_input(uuid, uuid)
FROM PUBLIC;

-- Application: read jobs, enqueue, cancel, reap. No direct DML on the queue.
GRANT SELECT ON ml_training_prep_job TO aegis_app;
GRANT EXECUTE ON FUNCTION
    ml_prep_job_enqueue(uuid, uuid, uuid, uuid, text, jsonb, text, text),
    ml_prep_job_cancel(uuid, uuid, uuid, text),
    ml_prep_job_reap()
TO aegis_app;

-- Worker: no privilege on any table. Only the lease functions and the input of the
-- job it holds (design §1.2). Strip anything a re-run or earlier draft may have left.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM aegis_worker;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM aegis_worker;
GRANT EXECUTE ON FUNCTION
    ml_prep_job_claim(text, integer),
    ml_prep_job_heartbeat(uuid, uuid, integer),
    ml_prep_job_input(uuid, uuid),
    ml_prep_job_complete(uuid, uuid, jsonb, text),
    ml_prep_job_fail(uuid, uuid, text),
    ml_prep_job_reap()
TO aegis_worker;

INSERT INTO schema_migrations (version, description)
VALUES ('0012', 'V14.6b external training prepare worker')
ON CONFLICT (version) DO NOTHING;

COMMIT;
