-- Issue #93 (Project Lead decision 2026-11-29): experimental training on an external dataset version under the
-- sole control of one stable account (aegisadmin on the first pilot). Forward-only; 0001-0016 are unchanged.
--
-- * dataset_use_grant gets the purpose experimental_ml: a separate record bound to the account id; the holder
--   of infrastructure_model does not get it and other administrators do not inherit it.
-- * ml_external_training_switch: the database stage of the flag (one row, disabled, changed only by the
--   operator). Every write path of ml_training_run reads the row, never a session parameter.
-- * ml_feature_mapping.approval_mode: 'two_person' (unchanged V14.6a rules) or 'sole_holder' (the holder of
--   experimental_ml creates, submits and approves the mapping; no votes).
-- * ml_experimental_training_blockers: the training blockers of 0009 without the two-person dataset approval.
-- * The prepare path (0012) honours the mode: enqueue and claim re-check the right of the holder.
-- * ml_training_run becomes the queue and the result of experimental training (validation_status
--   'experimental_external' only). The guards of 0009 are replaced: insert and update are allowed only for
--   this path; every other write is refused as before. No general switch-off of the guard.
-- * Seven SECURITY DEFINER functions for the training queue, owned by aegis_function_owner.
BEGIN;

-- ------------------------------------------------------------------ preflight
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0016') THEN
        RAISE EXCEPTION '0017 requires migration 0016';
    END IF;
    IF EXISTS (SELECT 1 FROM ml_training_run) THEN
        RAISE EXCEPTION '0017 expects an empty ml_training_run (training was disabled until now)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_function_owner') THEN
        RAISE EXCEPTION '0017 requires the role aegis_function_owner (migration 0014)';
    END IF;
END $$;

-- ------------------------------------------------------------- 1. the right
ALTER TABLE dataset_use_grant DROP CONSTRAINT dataset_use_grant_purpose_check;
ALTER TABLE dataset_use_grant ADD CONSTRAINT dataset_use_grant_purpose_check
    CHECK (purpose IN ('infrastructure_model', 'experimental_ml'));

-- ------------------------------------------------- 2. database stage of the flag
CREATE TABLE ml_external_training_switch (
    id boolean PRIMARY KEY DEFAULT true CHECK (id),
    enabled boolean NOT NULL DEFAULT false,
    changed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    change_note text NOT NULL CHECK (char_length(btrim(change_note)) BETWEEN 10 AND 500)
);
INSERT INTO ml_external_training_switch (id, enabled, change_note)
VALUES (true, false, 'Created disabled by migration 0017');

CREATE FUNCTION ml_external_training_switch_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'the external training switch row is never inserted or deleted' USING ERRCODE = 'check_violation';
END $$;
CREATE TRIGGER trg_ml_external_training_switch_guard BEFORE INSERT OR DELETE ON ml_external_training_switch
    FOR EACH ROW EXECUTE FUNCTION ml_external_training_switch_guard();

-- Reads the table row only: no current_setting(), so no session parameter can change the answer.
CREATE FUNCTION ml_external_training_enabled() RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT coalesce((SELECT s.enabled FROM ml_external_training_switch s WHERE s.id), false)
$$;

-- Operator only (database owner).
CREATE FUNCTION aegis_set_external_training(p_enabled boolean, p_note text) RETURNS boolean
LANGUAGE plpgsql AS $$
DECLARE v boolean;
BEGIN
    UPDATE ml_external_training_switch
       SET enabled = p_enabled, changed_at = clock_timestamp(), change_note = btrim(p_note)
     WHERE id RETURNING enabled INTO v;
    RETURN v;
END $$;

-- ------------------------------------------------------- 3. mapping approval mode
ALTER TABLE ml_feature_mapping
    ADD COLUMN approval_mode varchar(16) NOT NULL DEFAULT 'two_person'
        CHECK (approval_mode IN ('two_person', 'sole_holder')),
    ADD COLUMN holder_approved_by uuid,
    ADD CONSTRAINT ml_feature_mapping_holder_approved_by_fk
        FOREIGN KEY (holder_approved_by, organization_id) REFERENCES app_user (id, organization_id),
    ADD CONSTRAINT ml_feature_mapping_holder_approval_check
        CHECK (holder_approved_by IS NULL OR (approval_mode = 'sole_holder' AND holder_approved_by = created_by));

-- Training blockers of 0009 for the sole-holder path: the two-person approval of the dataset version is
-- replaced by the right of the holder; every other check (validation, sha256, provenance, purpose
-- model_training, retention, findings, target, rejected or revoked versions) stays.
CREATE FUNCTION ml_experimental_training_blockers(p_version_id uuid, p_organization_id uuid)
RETURNS TABLE (reason text) LANGUAGE sql STABLE AS $$
    SELECT DISTINCT b.reason FROM ml_external_training_blockers(p_version_id, p_organization_id) b
     WHERE b.reason NOT IN ('policy.version_not_approved', 'policy.approval_insufficient')
$$;

CREATE FUNCTION ml_mode_training_blockers(p_version_id uuid, p_organization_id uuid, p_mode text)
RETURNS TABLE (reason text) LANGUAGE sql STABLE AS $$
    SELECT b.reason FROM ml_external_training_blockers(p_version_id, p_organization_id) b
     WHERE p_mode IS DISTINCT FROM 'sole_holder'
    UNION
    SELECT b.reason FROM ml_experimental_training_blockers(p_version_id, p_organization_id) b
     WHERE p_mode = 'sole_holder'
$$;

-- ----------------------------------------------------------- 4. mapping guards
CREATE OR REPLACE FUNCTION ml_feature_mapping_insert_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_next integer;
BEGIN
    IF NEW.status <> 'draft' OR NEW.row_version <> 1 OR NEW.submitted_by IS NOT NULL
       OR NEW.submitted_at IS NOT NULL OR NEW.decided_at IS NOT NULL
       OR NEW.policy_snapshot IS NOT NULL OR NEW.superseded_by IS NOT NULL
       OR NEW.revoked_at IS NOT NULL OR NEW.holder_approved_by IS NOT NULL THEN
        RAISE EXCEPTION 'feature mappings are created as drafts' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.approval_mode = 'sole_holder'
       AND NOT dataset_use_allowed(NEW.created_by, NEW.organization_id, 'experimental_ml') THEN
        RAISE EXCEPTION 'the account has no right to use datasets for experimental_ml' USING ERRCODE = 'insufficient_privilege';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('ml_feature_mapping:' || NEW.dataset_version_id::text, 0));
    SELECT coalesce(max(version_no), 0) + 1 INTO v_next
      FROM ml_feature_mapping
     WHERE organization_id = NEW.organization_id AND dataset_version_id = NEW.dataset_version_id;
    IF NEW.version_no <> v_next THEN
        RAISE EXCEPTION 'mapping version number must be the next one' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM ml_mode_training_blockers(NEW.dataset_version_id, NEW.organization_id, NEW.approval_mode)) THEN
        RAISE EXCEPTION 'dataset version is not eligible for external training' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM ml_feature_mapping_violations(NEW.dataset_version_id, NEW.mapping_document, NEW.target_column)) THEN
        RAISE EXCEPTION 'feature mapping violates the mapping policy' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.profile_checksum <> (SELECT checksum FROM ml_dataset_profile WHERE dataset_version_id = NEW.dataset_version_id) THEN
        RAISE EXCEPTION 'mapping must reference the current profile checksum' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION ml_feature_mapping_update_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_approvals integer;
    v_rejects integer;
    v_holder boolean := NEW.approval_mode = 'sole_holder';
BEGIN
    IF NEW.id <> OLD.id OR NEW.organization_id <> OLD.organization_id
       OR NEW.dataset_version_id <> OLD.dataset_version_id OR NEW.version_no <> OLD.version_no
       OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at
       OR NEW.based_on_mapping_id IS DISTINCT FROM OLD.based_on_mapping_id
       OR NEW.approval_mode IS DISTINCT FROM OLD.approval_mode THEN
        RAISE EXCEPTION 'feature mapping identity is immutable' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.holder_approved_by IS DISTINCT FROM OLD.holder_approved_by
       AND NOT (v_holder AND OLD.status = 'submitted' AND NEW.status = 'approved' AND OLD.holder_approved_by IS NULL) THEN
        RAISE EXCEPTION 'the holder approval is recorded once, on the approval of a sole-holder mapping'
            USING ERRCODE = 'check_violation';
    END IF;

    -- Draft edit: content may change, the row version advances by one.
    IF OLD.status = 'draft' AND NEW.status = 'draft' THEN
        IF NEW.row_version <> OLD.row_version + 1 THEN
            RAISE EXCEPTION 'draft edits must advance the row version' USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM ml_feature_mapping_violations(NEW.dataset_version_id, NEW.mapping_document, NEW.target_column)) THEN
            RAISE EXCEPTION 'feature mapping violates the mapping policy' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;

    -- Every other transition keeps the content frozen.
    IF NEW.mapping_document IS DISTINCT FROM OLD.mapping_document
       OR NEW.mapping_checksum IS DISTINCT FROM OLD.mapping_checksum
       OR NEW.profile_checksum IS DISTINCT FROM OLD.profile_checksum
       OR NEW.feature_schema_version IS DISTINCT FROM OLD.feature_schema_version
       OR NEW.split_strategy IS DISTINCT FROM OLD.split_strategy
       OR NEW.target_column IS DISTINCT FROM OLD.target_column
       OR NEW.target_kind IS DISTINCT FROM OLD.target_kind
       OR NEW.positive_label IS DISTINCT FROM OLD.positive_label THEN
        RAISE EXCEPTION 'submitted feature mappings are immutable' USING ERRCODE = 'check_violation';
    END IF;

    IF OLD.status = 'draft' AND NEW.status = 'submitted' THEN
        IF NEW.row_version <> OLD.row_version + 1 OR NEW.submitted_by IS DISTINCT FROM OLD.created_by THEN
            RAISE EXCEPTION 'only the mapping author can submit it' USING ERRCODE = 'check_violation';
        END IF;
        IF v_holder AND NOT dataset_use_allowed(NEW.created_by, NEW.organization_id, 'experimental_ml') THEN
            RAISE EXCEPTION 'the account has no right to use datasets for experimental_ml' USING ERRCODE = 'insufficient_privilege';
        END IF;
        IF EXISTS (SELECT 1 FROM ml_mode_training_blockers(NEW.dataset_version_id, NEW.organization_id, NEW.approval_mode)) THEN
            RAISE EXCEPTION 'dataset version is not eligible for external training' USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM ml_feature_mapping_violations(NEW.dataset_version_id, NEW.mapping_document, NEW.target_column)) THEN
            RAISE EXCEPTION 'feature mapping violates the mapping policy' USING ERRCODE = 'check_violation';
        END IF;
        IF NEW.profile_checksum <> (SELECT checksum FROM ml_dataset_profile WHERE dataset_version_id = NEW.dataset_version_id) THEN
            RAISE EXCEPTION 'mapping must reference the current profile checksum' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;

    -- Snapshot and submission metadata are frozen after submission.
    IF NEW.policy_snapshot IS DISTINCT FROM OLD.policy_snapshot
       OR NEW.policy_snapshot_checksum IS DISTINCT FROM OLD.policy_snapshot_checksum
       OR NEW.provenance_checksum IS DISTINCT FROM OLD.provenance_checksum
       OR NEW.submitted_by IS DISTINCT FROM OLD.submitted_by
       OR NEW.submitted_at IS DISTINCT FROM OLD.submitted_at THEN
        RAISE EXCEPTION 'submitted feature mappings are immutable' USING ERRCODE = 'check_violation';
    END IF;

    -- Sole holder: the holder of experimental_ml approves alone; no votes, no rejection by vote.
    IF v_holder AND OLD.status = 'submitted' AND NEW.status = 'approved' THEN
        IF NEW.holder_approved_by IS DISTINCT FROM NEW.created_by OR NEW.decided_at IS NULL THEN
            RAISE EXCEPTION 'a sole-holder mapping is approved by its author' USING ERRCODE = 'check_violation';
        END IF;
        IF NOT dataset_use_allowed(NEW.created_by, NEW.organization_id, 'experimental_ml') THEN
            RAISE EXCEPTION 'the account has no right to use datasets for experimental_ml' USING ERRCODE = 'insufficient_privilege';
        END IF;
        IF EXISTS (SELECT 1 FROM ml_mode_training_blockers(NEW.dataset_version_id, NEW.organization_id, NEW.approval_mode)) THEN
            RAISE EXCEPTION 'dataset version is not eligible for external training' USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM ml_feature_mapping_decision d WHERE d.mapping_id = NEW.id) THEN
            RAISE EXCEPTION 'a sole-holder mapping has no votes' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF v_holder AND OLD.status = 'submitted' AND NEW.status = 'rejected' THEN
        RAISE EXCEPTION 'a sole-holder mapping is not decided by votes' USING ERRCODE = 'check_violation';
    END IF;

    SELECT count(DISTINCT voter_id) FILTER (WHERE decision = 'approve'),
           count(*) FILTER (WHERE decision = 'reject')
      INTO v_approvals, v_rejects
      FROM ml_feature_mapping_decision
     WHERE mapping_id = NEW.id AND mapping_checksum = OLD.mapping_checksum
       AND policy_snapshot_checksum = OLD.policy_snapshot_checksum;

    IF OLD.status = 'submitted' AND NEW.status = 'approved' THEN
        IF v_approvals < 2 OR v_rejects > 0 OR NEW.decided_at IS NULL THEN
            RAISE EXCEPTION 'two independent approvals are required' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status = 'submitted' AND NEW.status = 'rejected' THEN
        IF v_rejects = 0 OR NEW.decided_at IS NULL THEN
            RAISE EXCEPTION 'a recorded rejection is required' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status = 'approved' AND NEW.status = 'superseded' THEN
        -- Only a newly two-person approved mapping can supersede (unchanged from 0009).
        IF NEW.superseded_by IS NULL OR NEW.superseded_at IS NULL OR NOT EXISTS (
            SELECT 1 FROM ml_feature_mapping m
             WHERE m.id = NEW.superseded_by AND m.organization_id = NEW.organization_id
               AND m.dataset_version_id = NEW.dataset_version_id
               AND m.version_no > NEW.version_no AND m.status = 'submitted'
               AND m.approval_mode = 'two_person'
               AND (SELECT count(DISTINCT d.voter_id) FROM ml_feature_mapping_decision d
                     WHERE d.mapping_id = m.id AND d.decision = 'approve'
                       AND d.mapping_checksum = m.mapping_checksum) >= 2
               AND NOT EXISTS (SELECT 1 FROM ml_feature_mapping_decision d
                                WHERE d.mapping_id = m.id AND d.decision = 'reject')
        ) THEN
            RAISE EXCEPTION 'only a newly approved mapping can supersede' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status IN ('submitted', 'approved') AND NEW.status = 'revoked' THEN
        -- Only the administrative procedure (SECURITY DEFINER) may revoke.
        IF current_user = 'aegis_app' THEN
            RAISE EXCEPTION 'feature mappings are revoked only by the administrative procedure'
                USING ERRCODE = 'insufficient_privilege';
        END IF;
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'feature mapping transition % -> % is not allowed', OLD.status, NEW.status
        USING ERRCODE = 'check_violation';
END;
$$;

CREATE OR REPLACE FUNCTION ml_feature_mapping_decision_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    m record;
BEGIN
    SELECT fm.status::text AS status, fm.organization_id, fm.created_by, fm.submitted_by, fm.approval_mode,
           fm.mapping_checksum, fm.policy_snapshot_checksum, fm.dataset_version_id,
           d.created_by AS version_creator, a.uploaded_by
      INTO m
      FROM ml_feature_mapping fm
      JOIN ml_external_dataset_version d ON d.id = fm.dataset_version_id
      JOIN ml_dataset_asset a ON a.id = d.asset_id
     WHERE fm.id = NEW.mapping_id
       FOR UPDATE OF fm;
    IF NOT FOUND OR m.organization_id <> NEW.organization_id THEN
        RAISE EXCEPTION 'feature mapping not found in organization' USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF m.approval_mode = 'sole_holder' THEN
        RAISE EXCEPTION 'a sole-holder mapping takes no votes' USING ERRCODE = 'check_violation';
    END IF;
    IF m.status <> 'submitted' THEN
        RAISE EXCEPTION 'feature mapping is not awaiting decisions' USING ERRCODE = 'serialization_failure';
    END IF;
    IF NEW.voter_id IN (m.created_by, m.submitted_by, m.version_creator, m.uploaded_by) THEN
        RAISE EXCEPTION 'mapping author and dataset creator cannot decide' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM app_user u WHERE u.id = NEW.voter_id
                     AND u.organization_id = m.organization_id AND u.status = 'active') THEN
        RAISE EXCEPTION 'voter must be active in the mapping organization' USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF NEW.mapping_checksum <> m.mapping_checksum OR NEW.policy_snapshot_checksum <> m.policy_snapshot_checksum THEN
        RAISE EXCEPTION 'decision must reference the submitted mapping and policy snapshot' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.decision = 'approve' AND EXISTS (
        SELECT 1 FROM ml_external_training_blockers(m.dataset_version_id, m.organization_id)) THEN
        RAISE EXCEPTION 'dataset version is not eligible for external training' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

-- ------------------------------------------------- 5. the prepare path honours the mode
CREATE OR REPLACE FUNCTION ml_training_prep_job_insert_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_mode text;
BEGIN
    IF NEW.status <> 'queued' OR NEW.attempt <> 0 OR NEW.lease_token IS NOT NULL
       OR NEW.result IS NOT NULL OR NEW.started_at IS NOT NULL OR NEW.finished_at IS NOT NULL THEN
        RAISE EXCEPTION 'a prepare job starts queued and empty' USING ERRCODE = 'check_violation';
    END IF;
    SELECT m.approval_mode INTO v_mode FROM ml_feature_mapping m
     WHERE m.id = NEW.mapping_id AND m.organization_id = NEW.organization_id
       AND m.dataset_version_id = NEW.dataset_version_id AND m.status = 'approved'
       AND m.mapping_checksum = NEW.mapping_checksum
       AND m.policy_snapshot_checksum = NEW.policy_snapshot_checksum
       AND m.profile_checksum = NEW.profile_checksum;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'prepare jobs need the approved mapping and its checksums' USING ERRCODE = 'check_violation';
    END IF;
    IF v_mode = 'sole_holder' AND NOT dataset_use_allowed(NEW.requested_by, NEW.organization_id, 'experimental_ml') THEN
        RAISE EXCEPTION 'the account has no right to use datasets for experimental_ml' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF EXISTS (SELECT 1 FROM ml_mode_training_blockers(NEW.dataset_version_id, NEW.organization_id, v_mode)) THEN
        RAISE EXCEPTION 'dataset version is not eligible' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION ml_prep_job_enqueue(
    p_organization_id uuid, p_version_id uuid, p_mapping_id uuid, p_actor_id uuid,
    p_policy_snapshot_checksum text, p_config jsonb, p_config_checksum text, p_correlation_id text
) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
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
    SELECT id, status::text AS status, approval_mode, mapping_checksum, profile_checksum, policy_snapshot_checksum
      INTO m FROM ml_feature_mapping
     WHERE id = p_mapping_id AND organization_id = p_organization_id AND dataset_version_id = p_version_id
       FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'feature mapping not found' USING ERRCODE = 'no_data_found';
    END IF;
    IF m.approval_mode = 'sole_holder' AND NOT dataset_use_allowed(p_actor_id, p_organization_id, 'experimental_ml') THEN
        RAISE EXCEPTION 'the account has no right to use datasets for experimental_ml' USING ERRCODE = 'insufficient_privilege';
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

-- Before a prepare job of a sole-holder mapping is handed to the worker, the right of the account that
-- requested it is checked again; a revoked right ends the job as policy.blocked (audited as denied).
CREATE OR REPLACE FUNCTION ml_prep_job_claim(p_worker text, p_lease_seconds integer)
RETURNS TABLE (job_id uuid, lease_token uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    job ml_training_prep_job;
    v_mode text;
BEGIN
    IF p_lease_seconds NOT BETWEEN 10 AND 900 OR char_length(coalesce(p_worker, '')) NOT BETWEEN 1 AND 128 THEN
        RAISE EXCEPTION 'invalid claim parameters' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    LOOP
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
        SELECT m.approval_mode INTO v_mode FROM ml_feature_mapping m WHERE m.id = job.mapping_id;
        IF v_mode = 'sole_holder' AND NOT dataset_use_allowed(job.requested_by, job.organization_id, 'experimental_ml') THEN
            UPDATE ml_training_prep_job
               SET status = 'failed', failure_code = 'policy.blocked', lease_owner = NULL, lease_token = NULL,
                   lease_expires_at = NULL, finished_at = clock_timestamp(), updated_at = clock_timestamp()
             WHERE id = job.id RETURNING * INTO job;
            PERFORM ml_prep_job_audit(job, NULL, 'claim', 'denied', NULL, 'grant.revoked');
            CONTINUE;
        END IF;
        PERFORM ml_prep_job_audit(job, NULL, 'claim', 'success', NULL);
        job_id := job.id;
        lease_token := job.lease_token;
        RETURN NEXT;
        RETURN;
    END LOOP;
END;
$$;

-- Same document as 0012; the blockers follow the approval mode of the mapping (and so does the policy
-- snapshot the worker recomputes from them).
CREATE OR REPLACE FUNCTION ml_prep_job_input(p_job_id uuid, p_lease_token uuid)
RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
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
               'policy', ml_policy_input(d.id, d.organization_id, m.approval_mode))
      INTO v_doc
      FROM ml_feature_mapping m
      JOIN ml_external_dataset_version d
        ON d.id = job.dataset_version_id AND d.organization_id = job.organization_id
      JOIN ml_dataset_asset a ON a.id = d.asset_id
      JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
     WHERE m.id = job.mapping_id AND m.organization_id = job.organization_id;
    RETURN v_doc;
END;
$$;

-- ------------------------------------------------------ 6. ml_training_run as queue and result
ALTER TABLE ml_training_run
    ADD COLUMN validation_status varchar(32) NOT NULL DEFAULT 'experimental_external'
        CHECK (validation_status = 'experimental_external'),
    ADD COLUMN mapping_id uuid NOT NULL,
    ADD COLUMN prep_job_id uuid NOT NULL REFERENCES ml_training_prep_job (id),
    ADD COLUMN mapping_checksum char(64) NOT NULL CHECK (mapping_checksum ~ '^[0-9a-f]{64}$'),
    ADD COLUMN profile_checksum char(64) NOT NULL CHECK (profile_checksum ~ '^[0-9a-f]{64}$'),
    ADD COLUMN policy_snapshot_checksum char(64) NOT NULL CHECK (policy_snapshot_checksum ~ '^[0-9a-f]{64}$'),
    ADD COLUMN asset_sha256 char(64) NOT NULL CHECK (asset_sha256 ~ '^[0-9a-f]{64}$'),
    ADD COLUMN prep_config_checksum char(64) NOT NULL CHECK (prep_config_checksum ~ '^[0-9a-f]{64}$'),
    ADD COLUMN prep_result_checksum char(64) NOT NULL CHECK (prep_result_checksum ~ '^[0-9a-f]{64}$'),
    ADD COLUMN config jsonb NOT NULL CHECK (jsonb_typeof(config) = 'object' AND octet_length(config::text) <= 4096),
    ADD COLUMN config_checksum char(64) NOT NULL CHECK (config_checksum ~ '^[0-9a-f]{64}$'),
    ADD COLUMN attempt integer NOT NULL DEFAULT 0 CHECK (attempt >= 0),
    ADD COLUMN max_attempts integer NOT NULL DEFAULT 3 CHECK (max_attempts BETWEEN 1 AND 3),
    ADD COLUMN lease_owner varchar(128),
    ADD COLUMN lease_token uuid,
    ADD COLUMN lease_expires_at timestamptz,
    ADD COLUMN heartbeat_at timestamptz,
    ADD COLUMN failure_code varchar(64) CHECK (failure_code IS NULL OR failure_code IN (
        'checksum_drift.mapping', 'checksum_drift.profile', 'checksum_drift.policy_snapshot',
        'checksum_drift.asset', 'checksum_drift.config', 'policy.blocked', 'mapping.not_approved',
        'mapping.unsupported', 'accounting.row_count_mismatch', 'accounting.sum_mismatch',
        'schema.header_mismatch', 'schema.type_mismatch', 'split.group_overlap', 'split.min_rows',
        'limits.rows_exceeded', 'limits.timeout', 'limits.memory', 'lease_expired', 'internal_error',
        'train.prep_mismatch', 'train.degenerate')),
    ADD COLUMN result jsonb CHECK (result IS NULL OR (jsonb_typeof(result) = 'object' AND octet_length(result::text) <= 16384)),
    ADD COLUMN result_checksum char(64) CHECK (result_checksum IS NULL OR result_checksum ~ '^[0-9a-f]{64}$'),
    ADD COLUMN updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    ADD CONSTRAINT ml_training_run_id_org_uq UNIQUE (id, organization_id),
    ADD CONSTRAINT ml_training_run_mapping_fk
        FOREIGN KEY (mapping_id, organization_id) REFERENCES ml_feature_mapping (id, organization_id),
    ADD CONSTRAINT ml_training_run_version_fk
        FOREIGN KEY (external_dataset_version_id, organization_id) REFERENCES ml_external_dataset_version (id, organization_id),
    ADD CONSTRAINT ml_training_run_creator_fk
        FOREIGN KEY (created_by, organization_id) REFERENCES app_user (id, organization_id),
    ADD CONSTRAINT ml_training_run_attempts_check CHECK (attempt <= max_attempts),
    ADD CONSTRAINT ml_training_run_succeeded_state_check CHECK (
        (status = 'succeeded') = (result IS NOT NULL AND result_checksum IS NOT NULL
                                  AND artifact_checksum IS NOT NULL AND metrics IS NOT NULL)),
    ADD CONSTRAINT ml_training_run_failed_state_check CHECK ((status = 'failed') = (failure_code IS NOT NULL)),
    ADD CONSTRAINT ml_training_run_running_state_check CHECK (
        (status = 'running') = (lease_token IS NOT NULL AND lease_owner IS NOT NULL AND lease_expires_at IS NOT NULL)),
    ADD CONSTRAINT ml_training_run_terminal_state_check CHECK (
        (status IN ('succeeded', 'failed', 'cancelled')) = (completed_at IS NOT NULL));

CREATE UNIQUE INDEX ux_ml_training_run_active ON ml_training_run (mapping_id) WHERE status IN ('queued', 'running');
CREATE INDEX ix_ml_training_run_queue ON ml_training_run (created_at, id) WHERE status = 'queued';
CREATE INDEX ix_ml_training_run_lease ON ml_training_run (lease_expires_at) WHERE status = 'running';
CREATE INDEX ix_ml_training_run_version ON ml_training_run (organization_id, external_dataset_version_id, created_at DESC);

-- Insert guard (replaces 0009): only the experimental path of the holder; everything else is refused.
CREATE OR REPLACE FUNCTION ml_training_run_eligibility_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT ml_external_training_enabled() THEN
        RAISE EXCEPTION 'external training is disabled' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.validation_status IS DISTINCT FROM 'experimental_external' OR NEW.status <> 'queued'
       OR NEW.attempt <> 0 OR NEW.lease_token IS NOT NULL OR NEW.lease_owner IS NOT NULL
       OR NEW.metrics IS NOT NULL OR NEW.artifact_checksum IS NOT NULL OR NEW.result IS NOT NULL
       OR NEW.result_checksum IS NOT NULL OR NEW.failure_code IS NOT NULL
       OR NEW.started_at IS NOT NULL OR NEW.completed_at IS NOT NULL THEN
        RAISE EXCEPTION 'an experimental training run starts queued and empty' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT dataset_use_allowed(NEW.created_by, NEW.organization_id, 'experimental_ml') THEN
        RAISE EXCEPTION 'the account has no right to use datasets for experimental_ml' USING ERRCODE = 'insufficient_privilege';
    END IF;
    IF NOT EXISTS (
        SELECT 1 FROM ml_feature_mapping m
         WHERE m.id = NEW.mapping_id AND m.organization_id = NEW.organization_id
           AND m.dataset_version_id = NEW.external_dataset_version_id
           AND m.approval_mode = 'sole_holder' AND m.status = 'approved' AND m.created_by = NEW.created_by
           AND m.mapping_checksum = NEW.mapping_checksum AND m.profile_checksum = NEW.profile_checksum
           AND m.policy_snapshot_checksum = NEW.policy_snapshot_checksum
    ) OR NOT EXISTS (
        SELECT 1 FROM ml_training_prep_job j
         WHERE j.id = NEW.prep_job_id AND j.organization_id = NEW.organization_id
           AND j.mapping_id = NEW.mapping_id AND j.dataset_version_id = NEW.external_dataset_version_id
           AND j.status = 'succeeded' AND j.mapping_checksum = NEW.mapping_checksum
           AND j.profile_checksum = NEW.profile_checksum
           AND j.policy_snapshot_checksum = NEW.policy_snapshot_checksum AND j.asset_sha256 = NEW.asset_sha256
           AND j.config_checksum = NEW.prep_config_checksum AND j.result_checksum = NEW.prep_result_checksum
    ) THEN
        RAISE EXCEPTION 'experimental training needs the approved sole-holder mapping and its succeeded preparation'
            USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM ml_experimental_training_blockers(NEW.external_dataset_version_id, NEW.organization_id)) THEN
        RAISE EXCEPTION 'external dataset version is not eligible for training' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

-- Update guard (replaces 0009): queue transitions of the experimental path only; pinned fields immutable.
CREATE OR REPLACE FUNCTION ml_training_run_update_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.status IN ('succeeded', 'failed', 'cancelled') THEN
        RAISE EXCEPTION 'a finished training run is immutable' USING ERRCODE = 'check_violation';
    END IF;
    IF (to_jsonb(NEW) - ARRAY['status', 'metrics', 'artifact_checksum', 'started_at', 'completed_at', 'attempt',
                              'lease_owner', 'lease_token', 'lease_expires_at', 'heartbeat_at', 'failure_code',
                              'result', 'result_checksum', 'updated_at'])
       IS DISTINCT FROM
       (to_jsonb(OLD) - ARRAY['status', 'metrics', 'artifact_checksum', 'started_at', 'completed_at', 'attempt',
                              'lease_owner', 'lease_token', 'lease_expires_at', 'heartbeat_at', 'failure_code',
                              'result', 'result_checksum', 'updated_at']) THEN
        RAISE EXCEPTION 'training run identity and pinned checksums are immutable' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT (
        (OLD.status = 'queued' AND NEW.status IN ('running', 'cancelled'))
        OR (OLD.status = 'running' AND NEW.status IN ('running', 'succeeded', 'failed', 'queued'))
    ) THEN
        RAISE EXCEPTION 'invalid training run transition % -> %', OLD.status, NEW.status USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.attempt < OLD.attempt OR NEW.attempt > OLD.attempt + 1 THEN
        RAISE EXCEPTION 'attempt only grows by one on claim' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = 'succeeded' AND (NOT ml_external_training_enabled()
        OR NOT dataset_use_allowed(NEW.created_by, NEW.organization_id, 'experimental_ml')) THEN
        RAISE EXCEPTION 'experimental training result refused: switch or right' USING ERRCODE = 'insufficient_privilege';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION ml_training_run_no_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'training runs are never deleted' USING ERRCODE = 'check_violation';
END $$;
CREATE TRIGGER trg_ml_training_run_no_delete BEFORE DELETE ON ml_training_run
    FOR EACH ROW EXECUTE FUNCTION ml_training_run_no_delete();

-- ------------------------------------------------------- 7. governance input and audit
-- The governance metadata a policy snapshot is recomputed from (same keys as ml_prep_job_input of 0012),
-- with the blockers of the approval mode. Invoker function: called from SECURITY DEFINER bodies.
CREATE FUNCTION ml_policy_input(p_version_id uuid, p_organization_id uuid, p_mode text) RETURNS jsonb
LANGUAGE sql STABLE AS $$
    SELECT jsonb_build_object(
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
                     FROM ml_mode_training_blockers(d.id, d.organization_id, p_mode) b), '[]'::jsonb),
               'provenance', (
                   SELECT jsonb_build_object(
                              'source_owner', pv.source_owner, 'source_uri', pv.source_uri,
                              'lawful_basis', pv.lawful_basis, 'permitted_purpose', pv.permitted_purpose,
                              'license_or_terms', pv.license_or_terms,
                              'contains_personal_data', pv.contains_personal_data,
                              'retention_until', pv.retention_until, 'recorded_by', pv.recorded_by,
                              'recorded_at', pv.recorded_at)
                     FROM ml_dataset_provenance pv WHERE pv.dataset_version_id = d.id))
      FROM ml_external_dataset_version d
      JOIN ml_dataset_asset a ON a.id = d.asset_id
      JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
      LEFT JOIN ml_dataset_review_submission s ON s.dataset_version_id = d.id
     WHERE d.id = p_version_id AND d.organization_id = p_organization_id
$$;

CREATE FUNCTION ml_train_job_audit(
    p_run ml_training_run, p_actor uuid, p_action text, p_result text, p_correlation_id text,
    p_code text DEFAULT NULL, p_checksum text DEFAULT NULL
) RETURNS void
LANGUAGE sql AS $$
    INSERT INTO audit_event (id, organization_id, actor_user_id, actor_role, action, object_type,
                             object_id, result, correlation_id, after_hash, details)
    VALUES (gen_random_uuid(), p_run.organization_id, p_actor,
            CASE WHEN p_actor IS NULL THEN NULL ELSE 'Admin'::app_role END,
            'ml.external_training.run.' || p_action, 'ml_training_run', p_run.id, p_result,
            CASE WHEN char_length(coalesce(p_correlation_id, '')) BETWEEN 8 AND 128
                 THEN p_correlation_id ELSE 'worker:' || p_run.id::text END,
            p_checksum,
            jsonb_strip_nulls(jsonb_build_object(
                'run_id', p_run.id::text, 'mapping_id', p_run.mapping_id::text,
                'prep_job_id', p_run.prep_job_id::text,
                'dataset_version_id', p_run.external_dataset_version_id::text,
                'status', p_run.status::text, 'attempt', p_run.attempt,
                'validation_status', p_run.validation_status, 'code', p_code)));
$$;

-- ---------------------------------------------------------- 8. training queue functions
CREATE FUNCTION ml_train_job_enqueue(
    p_organization_id uuid, p_version_id uuid, p_mapping_id uuid, p_prep_job_id uuid, p_actor_id uuid,
    p_seed bigint, p_hyperparameters jsonb, p_config jsonb, p_config_checksum text, p_correlation_id text
) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    m record;
    j record;
    run ml_training_run;
BEGIN
    IF NOT ml_external_training_enabled() THEN
        RAISE EXCEPTION 'external training is disabled in the database' USING ERRCODE = 'object_not_in_prerequisite_state';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM app_user u JOIN user_role r ON r.user_id = u.id
                    WHERE u.id = p_actor_id AND u.organization_id = p_organization_id
                      AND u.status = 'active' AND r.role = 'Admin')
       OR NOT dataset_use_allowed(p_actor_id, p_organization_id, 'experimental_ml') THEN
        RAISE EXCEPTION 'the account has no right to use datasets for experimental_ml' USING ERRCODE = 'insufficient_privilege';
    END IF;
    SELECT id, feature_schema_version, split_strategy, mapping_checksum, profile_checksum, policy_snapshot_checksum
      INTO m FROM ml_feature_mapping
     WHERE id = p_mapping_id AND organization_id = p_organization_id AND dataset_version_id = p_version_id
       AND approval_mode = 'sole_holder' AND status = 'approved' AND created_by = p_actor_id
       FOR SHARE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'approved sole-holder mapping not found' USING ERRCODE = 'no_data_found';
    END IF;
    SELECT id, asset_sha256, config_checksum, result_checksum INTO j FROM ml_training_prep_job
     WHERE id = p_prep_job_id AND organization_id = p_organization_id AND mapping_id = p_mapping_id
       AND status = 'succeeded';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'succeeded preparation not found' USING ERRCODE = 'no_data_found';
    END IF;
    INSERT INTO ml_training_run (id, organization_id, external_dataset_version_id, algorithm, feature_schema_version,
                                 random_seed, split_strategy, hyperparameters, created_by, mapping_id, prep_job_id,
                                 mapping_checksum, profile_checksum, policy_snapshot_checksum, asset_sha256,
                                 prep_config_checksum, prep_result_checksum, config, config_checksum)
    VALUES (gen_random_uuid(), p_organization_id, p_version_id, coalesce(p_config->>'algorithm', 'unknown'),
            m.feature_schema_version, p_seed, m.split_strategy, p_hyperparameters, p_actor_id, p_mapping_id,
            p_prep_job_id, m.mapping_checksum, m.profile_checksum, m.policy_snapshot_checksum, j.asset_sha256,
            j.config_checksum, j.result_checksum, p_config, p_config_checksum)
    RETURNING * INTO run;
    PERFORM ml_train_job_audit(run, p_actor_id, 'enqueue', 'success', p_correlation_id, NULL, run.config_checksum);
    RETURN run.id;
END;
$$;

-- Hands out the oldest queued run. The switch, the right of the holder, the mapping and the blockers are
-- checked again first; a run that no longer qualifies ends as policy.blocked (audited as denied).
CREATE FUNCTION ml_train_job_claim(p_worker text, p_lease_seconds integer)
RETURNS TABLE (run_id uuid, lease_token uuid)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    run ml_training_run;
    v_code text;
BEGIN
    IF p_lease_seconds NOT BETWEEN 10 AND 900 OR char_length(coalesce(p_worker, '')) NOT BETWEEN 1 AND 128 THEN
        RAISE EXCEPTION 'invalid claim parameters' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    IF NOT ml_external_training_enabled() THEN
        RETURN;  -- queued runs stay queued while the switch is off
    END IF;
    LOOP
        UPDATE ml_training_run r
           SET status = 'running', lease_owner = p_worker, lease_token = gen_random_uuid(),
               lease_expires_at = clock_timestamp() + make_interval(secs => p_lease_seconds),
               heartbeat_at = clock_timestamp(), started_at = coalesce(r.started_at, clock_timestamp()),
               attempt = r.attempt + 1, updated_at = clock_timestamp()
         WHERE r.id = (SELECT q.id FROM ml_training_run q
                        WHERE q.status = 'queued' AND q.attempt < q.max_attempts
                        ORDER BY q.created_at, q.id FOR UPDATE SKIP LOCKED LIMIT 1)
        RETURNING r.* INTO run;
        IF NOT FOUND THEN
            RETURN;
        END IF;
        v_code := NULL;
        IF NOT dataset_use_allowed(run.created_by, run.organization_id, 'experimental_ml') THEN
            v_code := 'grant.revoked';
        ELSIF NOT EXISTS (SELECT 1 FROM ml_feature_mapping m
                           WHERE m.id = run.mapping_id AND m.status = 'approved'
                             AND m.mapping_checksum = run.mapping_checksum) THEN
            v_code := 'mapping.not_approved';
        ELSIF EXISTS (SELECT 1 FROM ml_experimental_training_blockers(run.external_dataset_version_id, run.organization_id)) THEN
            v_code := 'policy.blocked';
        END IF;
        IF v_code IS NOT NULL THEN
            UPDATE ml_training_run
               SET status = 'failed', failure_code = CASE WHEN v_code = 'mapping.not_approved'
                                                          THEN 'mapping.not_approved' ELSE 'policy.blocked' END,
                   lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
                   completed_at = clock_timestamp(), updated_at = clock_timestamp()
             WHERE id = run.id RETURNING * INTO run;
            PERFORM ml_train_job_audit(run, NULL, 'claim', 'denied', NULL, v_code);
            CONTINUE;
        END IF;
        PERFORM ml_train_job_audit(run, NULL, 'claim', 'success', NULL);
        run_id := run.id;
        lease_token := run.lease_token;
        RETURN NEXT;
        RETURN;
    END LOOP;
END;
$$;

CREATE FUNCTION ml_train_job_heartbeat(p_run_id uuid, p_lease_token uuid, p_lease_seconds integer)
RETURNS boolean
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
BEGIN
    IF p_lease_seconds NOT BETWEEN 10 AND 900 THEN
        RAISE EXCEPTION 'invalid lease' USING ERRCODE = 'invalid_parameter_value';
    END IF;
    UPDATE ml_training_run
       SET lease_expires_at = clock_timestamp() + make_interval(secs => p_lease_seconds),
           heartbeat_at = clock_timestamp(), updated_at = clock_timestamp()
     WHERE id = p_run_id AND status = 'running' AND lease_token = p_lease_token
       AND lease_expires_at > clock_timestamp();
    RETURN FOUND;
END;
$$;

-- The only read interface of the worker for a training run: the inputs of the run it holds (as the prepare
-- input of 0012, plus the pinned preparation result and the training configuration). No cell values.
CREATE FUNCTION ml_train_job_input(p_run_id uuid, p_lease_token uuid)
RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    run ml_training_run;
    v_doc jsonb;
BEGIN
    IF p_run_id IS NULL OR p_lease_token IS NULL THEN
        RETURN NULL;
    END IF;
    SELECT * INTO run FROM ml_training_run
     WHERE id = p_run_id AND status = 'running' AND lease_token = p_lease_token
       AND lease_expires_at > clock_timestamp();
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    SELECT jsonb_build_object(
               'run_id', run.id,
               'job_id', run.prep_job_id,
               'organization_id', run.organization_id,
               'dataset_version_id', run.external_dataset_version_id,
               'mapping_id', run.mapping_id,
               'pinned', jsonb_build_object(
                   'mapping', run.mapping_checksum, 'profile', run.profile_checksum,
                   'policy_snapshot', run.policy_snapshot_checksum, 'asset', run.asset_sha256,
                   'config', run.prep_config_checksum, 'prep_result', run.prep_result_checksum,
                   'training_config', run.config_checksum),
               'current', jsonb_build_object(
                   'mapping', m.mapping_checksum, 'profile', p.checksum, 'asset', a.sha256),
               'mapping_status', m.status::text,
               'mapping_document', m.mapping_document,
               'target_kind', m.target_kind,
               'row_count', d.row_count,
               'storage_key', a.storage_key,
               'asset_format', a.asset_format::text,
               'profile_columns', coalesce((
                   SELECT jsonb_agg(c.normalized_name ORDER BY c.ordinal_no)
                     FROM ml_dataset_column c WHERE c.dataset_version_id = d.id), '[]'::jsonb),
               'policy', ml_policy_input(d.id, d.organization_id, m.approval_mode),
               'prep_result', j.result,
               'config', run.config,
               'seed', run.random_seed,
               'hyperparameters', run.hyperparameters)
      INTO v_doc
      FROM ml_feature_mapping m
      JOIN ml_external_dataset_version d
        ON d.id = run.external_dataset_version_id AND d.organization_id = run.organization_id
      JOIN ml_dataset_asset a ON a.id = d.asset_id
      JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
      JOIN ml_training_prep_job j ON j.id = run.prep_job_id
     WHERE m.id = run.mapping_id AND m.organization_id = run.organization_id;
    RETURN v_doc;
END;
$$;

-- Accepts the result of the lease holder. The switch and the right are checked once more: a revoked right
-- or a switched-off training discards the result and ends the run as policy.blocked (audited as denied).
-- Returns the final status, or NULL when the lease is no longer held.
CREATE FUNCTION ml_train_job_complete(
    p_run_id uuid, p_lease_token uuid, p_result jsonb, p_result_checksum text
) RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    run ml_training_run;
    prep jsonb;
    v_allowed text[] := ARRAY['algorithm', 'artifact_checksum', 'config_checksum', 'design_width', 'metrics',
                              'preprocessing_checksum', 'rows', 'split_checksum', 'result_checksum'];
BEGIN
    SELECT * INTO run FROM ml_training_run
     WHERE id = p_run_id AND status = 'running' AND lease_token = p_lease_token
       AND lease_expires_at > clock_timestamp()
       FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    SELECT j.result INTO prep FROM ml_training_prep_job j WHERE j.id = run.prep_job_id;
    IF jsonb_typeof(p_result) <> 'object' OR NOT (p_result ?& v_allowed)
       OR EXISTS (SELECT 1 FROM jsonb_object_keys(p_result) k WHERE k <> ALL (v_allowed))
       OR jsonb_typeof(p_result->'metrics') <> 'object'
       OR p_result->>'result_checksum' IS DISTINCT FROM p_result_checksum
       OR p_result->>'config_checksum' IS DISTINCT FROM btrim(run.config_checksum)
       OR p_result->>'split_checksum' IS DISTINCT FROM prep->>'split_checksum'
       OR p_result->>'preprocessing_checksum' IS DISTINCT FROM prep->>'preprocessing_checksum'
       OR (p_result->>'artifact_checksum') !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'training result does not satisfy the result contract' USING ERRCODE = 'check_violation';
    END IF;
    IF NOT ml_external_training_enabled() OR NOT dataset_use_allowed(run.created_by, run.organization_id, 'experimental_ml') THEN
        UPDATE ml_training_run
           SET status = 'failed', failure_code = 'policy.blocked', lease_owner = NULL, lease_token = NULL,
               lease_expires_at = NULL, completed_at = clock_timestamp(), updated_at = clock_timestamp()
         WHERE id = p_run_id RETURNING * INTO run;
        PERFORM ml_train_job_audit(run, NULL, 'complete', 'denied', NULL,
            CASE WHEN ml_external_training_enabled() THEN 'grant.revoked' ELSE 'switch.disabled' END);
        RETURN 'failed';
    END IF;
    UPDATE ml_training_run
       SET status = 'succeeded', metrics = p_result->'metrics', artifact_checksum = p_result->>'artifact_checksum',
           result = p_result, result_checksum = p_result_checksum,
           lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
           completed_at = clock_timestamp(), updated_at = clock_timestamp()
     WHERE id = p_run_id RETURNING * INTO run;
    PERFORM ml_train_job_audit(run, NULL, 'complete', 'success', NULL, NULL, p_result_checksum);
    RETURN 'succeeded';
END;
$$;

CREATE FUNCTION ml_train_job_fail(p_run_id uuid, p_lease_token uuid, p_code text)
RETURNS text
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    run ml_training_run;
    v_retry boolean := p_code IN ('lease_expired', 'limits.memory', 'internal_error');
BEGIN
    SELECT * INTO run FROM ml_training_run
     WHERE id = p_run_id AND status = 'running' AND lease_token = p_lease_token FOR UPDATE;
    IF NOT FOUND THEN
        RETURN NULL;
    END IF;
    IF v_retry AND run.attempt < run.max_attempts THEN
        UPDATE ml_training_run
           SET status = 'queued', lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
               updated_at = clock_timestamp()
         WHERE id = p_run_id RETURNING * INTO run;
    ELSE
        UPDATE ml_training_run
           SET status = 'failed', failure_code = p_code, lease_owner = NULL, lease_token = NULL,
               lease_expires_at = NULL, completed_at = clock_timestamp(), updated_at = clock_timestamp()
         WHERE id = p_run_id RETURNING * INTO run;
    END IF;
    PERFORM ml_train_job_audit(run, NULL, 'fail', 'failed', NULL, p_code);
    RETURN run.status::text;
END;
$$;

CREATE FUNCTION ml_train_job_reap() RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
    run ml_training_run;
    reaped integer := 0;
BEGIN
    FOR run IN SELECT * FROM ml_training_run
                WHERE status = 'running' AND lease_expires_at <= clock_timestamp()
                FOR UPDATE SKIP LOCKED LOOP
        IF run.attempt < run.max_attempts THEN
            UPDATE ml_training_run
               SET status = 'queued', lease_owner = NULL, lease_token = NULL, lease_expires_at = NULL,
                   updated_at = clock_timestamp()
             WHERE id = run.id RETURNING * INTO run;
        ELSE
            UPDATE ml_training_run
               SET status = 'failed', failure_code = 'lease_expired', lease_owner = NULL, lease_token = NULL,
                   lease_expires_at = NULL, completed_at = clock_timestamp(), updated_at = clock_timestamp()
             WHERE id = run.id RETURNING * INTO run;
        END IF;
        PERFORM ml_train_job_audit(run, NULL, 'lease_expired', 'failed', NULL, 'lease_expired');
        reaped := reaped + 1;
    END LOOP;
    RETURN reaped;
END;
$$;

-- ------------------------------------------------------------------ 9. ownership and grants
ALTER FUNCTION ml_train_job_enqueue(uuid, uuid, uuid, uuid, uuid, bigint, jsonb, jsonb, text, text) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_train_job_claim(text, integer) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_train_job_heartbeat(uuid, uuid, integer) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_train_job_input(uuid, uuid) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_train_job_complete(uuid, uuid, jsonb, text) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_train_job_fail(uuid, uuid, text) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_train_job_reap() OWNER TO aegis_function_owner;

REVOKE ALL ON ml_external_training_switch FROM PUBLIC;
REVOKE ALL ON FUNCTION
    ml_external_training_enabled(), aegis_set_external_training(boolean, text),
    ml_experimental_training_blockers(uuid, uuid), ml_mode_training_blockers(uuid, uuid, text),
    ml_policy_input(uuid, uuid, text),
    ml_train_job_audit(ml_training_run, uuid, text, text, text, text, text),
    ml_train_job_enqueue(uuid, uuid, uuid, uuid, uuid, bigint, jsonb, jsonb, text, text),
    ml_train_job_claim(text, integer), ml_train_job_heartbeat(uuid, uuid, integer),
    ml_train_job_input(uuid, uuid), ml_train_job_complete(uuid, uuid, jsonb, text),
    ml_train_job_fail(uuid, uuid, text), ml_train_job_reap()
FROM PUBLIC;

-- Application: reads the switch and the blockers, writes the holder approval, enqueues and reaps runs.
GRANT SELECT ON ml_external_training_switch TO aegis_app;
GRANT EXECUTE ON FUNCTION
    ml_external_training_enabled(), ml_experimental_training_blockers(uuid, uuid),
    ml_mode_training_blockers(uuid, uuid, text),
    ml_train_job_enqueue(uuid, uuid, uuid, uuid, uuid, bigint, jsonb, jsonb, text, text),
    ml_train_job_reap()
TO aegis_app;
GRANT UPDATE (holder_approved_by) ON ml_feature_mapping TO aegis_app;

-- Worker: still no table privilege; the training lease functions only.
GRANT EXECUTE ON FUNCTION
    ml_train_job_claim(text, integer), ml_train_job_heartbeat(uuid, uuid, integer),
    ml_train_job_input(uuid, uuid), ml_train_job_complete(uuid, uuid, jsonb, text),
    ml_train_job_fail(uuid, uuid, text), ml_train_job_reap()
TO aegis_worker;

-- Function owner: exactly what the bodies and the triggers they fire read and write.
GRANT SELECT ON ml_training_run, dataset_use_grant, ml_external_training_switch TO aegis_function_owner;
GRANT SELECT (id, status) ON organization TO aegis_function_owner;
GRANT SELECT (approval_mode, created_by, holder_approved_by, feature_schema_version, split_strategy, target_kind)
    ON ml_feature_mapping TO aegis_function_owner;
GRANT INSERT (id, organization_id, external_dataset_version_id, algorithm, feature_schema_version, random_seed,
              split_strategy, hyperparameters, created_by, mapping_id, prep_job_id, mapping_checksum,
              profile_checksum, policy_snapshot_checksum, asset_sha256, prep_config_checksum,
              prep_result_checksum, config, config_checksum)
    ON ml_training_run TO aegis_function_owner;
GRANT UPDATE (status, metrics, artifact_checksum, started_at, completed_at, attempt, lease_owner, lease_token,
              lease_expires_at, heartbeat_at, failure_code, result, result_checksum, updated_at)
    ON ml_training_run TO aegis_function_owner;
GRANT EXECUTE ON FUNCTION
    dataset_use_allowed(uuid, uuid, text), ml_external_training_enabled(),
    ml_experimental_training_blockers(uuid, uuid), ml_mode_training_blockers(uuid, uuid, text),
    ml_policy_input(uuid, uuid, text),
    ml_train_job_audit(ml_training_run, uuid, text, text, text, text, text)
TO aegis_function_owner;

-- ------------------------------------------------------------------ 10. self-check
DO $$
DECLARE
    fo oid := (SELECT oid FROM pg_roles WHERE rolname = 'aegis_function_owner');
    n integer;
BEGIN
    SELECT count(*) INTO n FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace
     WHERE p.prosecdef AND ns.nspname NOT IN ('pg_catalog', 'information_schema') AND ns.nspname NOT LIKE 'pg\_%';
    IF n <> 17 THEN
        RAISE EXCEPTION 'expected 17 AEGIS SECURITY DEFINER functions after 0017, found %', n;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace
                WHERE p.prosecdef AND ns.nspname = 'public'
                  AND (p.proowner <> fo OR p.proacl IS NULL
                       OR p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, public, pg_temp'])) THEN
        RAISE EXCEPTION 'a SECURITY DEFINER function has an unsafe owner, ACL or search_path after 0017';
    END IF;
    IF has_table_privilege('aegis_app', 'ml_training_run', 'INSERT,UPDATE,DELETE')
       OR has_table_privilege('aegis_app', 'ml_external_training_switch', 'INSERT,UPDATE,DELETE')
       OR has_function_privilege('aegis_app', 'aegis_set_external_training(boolean, text)', 'EXECUTE') THEN
        RAISE EXCEPTION 'aegis_app may write the training queue or the switch';
    END IF;
END $$;

INSERT INTO schema_migrations (version, description)
VALUES ('0017', 'Issue #93: experimental external training under one granted account (experimental_ml), sole-holder mapping, training queue, validation_status experimental_external')
ON CONFLICT (version) DO NOTHING;
COMMIT;
