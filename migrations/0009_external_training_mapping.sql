-- V14.6a: external training eligibility and governed feature mapping.
-- Forward-only. Adds the training blocker policy, the versioned feature mapping
-- with two-person approval, and closes direct application access to
-- ml_training_run. External training stays disabled: no worker, job or model
-- objects are created here.
BEGIN;

-- Composite keys so that every new foreign key carries organization_id.
CREATE UNIQUE INDEX IF NOT EXISTS ux_ml_external_dataset_version_id_org
    ON ml_external_dataset_version (id, organization_id);

-- --------------------------------------------------------------- asset identity
-- The quarantined file identity (sha256, storage key, size) is the anchor of every
-- later checksum. aegis_app has no UPDATE grant on these columns; the trigger also
-- protects them from privileged sessions.
CREATE OR REPLACE FUNCTION ml_dataset_asset_identity_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.sha256 IS DISTINCT FROM OLD.sha256
       OR NEW.storage_key IS DISTINCT FROM OLD.storage_key
       OR NEW.byte_size IS DISTINCT FROM OLD.byte_size
       OR NEW.organization_id IS DISTINCT FROM OLD.organization_id THEN
        RAISE EXCEPTION 'dataset asset identity is immutable' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;
DROP TRIGGER IF EXISTS trg_ml_dataset_asset_identity ON ml_dataset_asset;
CREATE TRIGGER trg_ml_dataset_asset_identity
    BEFORE UPDATE ON ml_dataset_asset
    FOR EACH ROW EXECUTE FUNCTION ml_dataset_asset_identity_guard();

-- ------------------------------------------------------- column training classes
-- A finding counts unless it is a verified false positive: resolution recorded
-- with reviewer and rationale (0007 constraints) and its audit event present.
CREATE OR REPLACE FUNCTION ml_finding_verified_false_positive(p_finding_id uuid)
RETURNS boolean LANGUAGE sql STABLE AS $$
    SELECT EXISTS (
        SELECT 1
          FROM ml_data_finding f
          JOIN ml_data_finding_resolution r ON r.finding_id = f.id
         WHERE f.id = p_finding_id
           AND f.status = 'false_positive'
           AND r.decision = 'false_positive'
           AND r.decided_by IS NOT NULL
           AND char_length(btrim(r.rationale)) >= 10
           AND EXISTS (
               SELECT 1 FROM audit_event e
                WHERE e.object_id = f.id
                  AND e.action = 'ml.external_datasets.finding.resolve'
                  AND e.result = 'success'
                  AND e.organization_id = r.organization_id
           )
    );
$$;

-- Training sensitivity class of one profiled column:
-- secret > restricted > personal > leakage > none.
-- 'accepted' resolutions do not lower the class; only verified false positives do.
CREATE OR REPLACE FUNCTION ml_column_training_class(p_version_id uuid, p_normalized_name text)
RETURNS text LANGUAGE sql STABLE AS $$
    WITH col AS (
        SELECT source_name, normalized_name FROM ml_dataset_column
         WHERE dataset_version_id = p_version_id AND normalized_name = p_normalized_name
    ),
    hits AS (
        SELECT CASE
                   WHEN f.finding_type = 'secret' THEN 4
                   WHEN f.location_document->>'code' = 'pii.payment_card' THEN 3
                   WHEN f.finding_type = 'personal_data' THEN 2
                   WHEN f.finding_type = 'target_leakage' THEN 1
                   ELSE 0
               END AS rank
          FROM ml_data_finding f, col
         WHERE f.dataset_version_id = p_version_id
           AND f.column_name IN (col.source_name, col.normalized_name)
           AND NOT ml_finding_verified_false_positive(f.id)
    )
    SELECT CASE coalesce(max(rank), 0)
               WHEN 4 THEN 'secret' WHEN 3 THEN 'restricted'
               WHEN 2 THEN 'personal' WHEN 1 THEN 'leakage' ELSE 'none'
           END
      FROM hits;
$$;

-- ----------------------------------------------------------- training blockers
-- Single source of truth for external training eligibility. Used by the API
-- (training eligibility, mapping create/submit/decide) and by the guards below.
-- An empty result means eligible. Reason codes carry no data values.
CREATE OR REPLACE FUNCTION ml_external_training_blockers(p_version_id uuid, p_organization_id uuid)
RETURNS TABLE (reason text)
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v record;
    v_submission record;
    v_prov record;
BEGIN
    SELECT d.id, d.status::text AS status, d.normalized_checksum, d.target_column,
           d.created_by, a.sha256, a.uploaded_by, p.checksum AS profile_checksum
      INTO v
      FROM ml_external_dataset_version d
      JOIN ml_dataset_asset a ON a.id = d.asset_id AND a.organization_id = d.organization_id
      LEFT JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
     WHERE d.id = p_version_id AND d.organization_id = p_organization_id;
    IF NOT FOUND THEN
        reason := 'policy.version_not_found'; RETURN NEXT; RETURN;
    END IF;

    -- Validation and profiling completed successfully, and the completed job attested
    -- the same quarantined file checksum the asset still carries.
    IF v.profile_checksum IS NULL OR NOT EXISTS (
        SELECT 1 FROM ml_dataset_validation_job j
         WHERE j.dataset_version_id = v.id AND j.organization_id = p_organization_id
           AND j.status = 'completed' AND j.outcome IN ('profiled', 'review_required')
    ) THEN
        reason := 'policy.validation_incomplete'; RETURN NEXT;
    ELSIF NOT EXISTS (
        SELECT 1 FROM ml_dataset_validation_job j
          JOIN audit_event e ON e.object_id = j.id
                            AND e.action = 'ml.external_datasets.validation_job.complete'
                            AND e.result = 'success'
         WHERE j.dataset_version_id = v.id AND j.organization_id = p_organization_id
           AND j.status = 'completed'
           AND e.before_hash = btrim(v.sha256)
           AND e.after_hash = v.profile_checksum
    ) THEN
        reason := 'policy.asset_checksum_mismatch'; RETURN NEXT;
    END IF;

    IF v.status <> 'approved' THEN
        reason := 'policy.version_not_approved'; RETURN NEXT;
    END IF;

    SELECT s.id, s.status, s.profile_checksum INTO v_submission
      FROM ml_dataset_review_submission s
     WHERE s.dataset_version_id = v.id AND s.organization_id = p_organization_id;
    IF NOT FOUND OR v_submission.status <> 'approved' THEN
        reason := 'policy.approval_insufficient'; RETURN NEXT;
    ELSE
        IF v.profile_checksum IS NULL OR v.normalized_checksum IS NULL
           OR v_submission.profile_checksum <> v.profile_checksum
           OR v.normalized_checksum <> v.profile_checksum THEN
            reason := 'policy.review_checksum_mismatch'; RETURN NEXT;
        END IF;
        IF (SELECT count(DISTINCT a.decided_by) FROM ml_dataset_approval a
             WHERE a.review_submission_id = v_submission.id AND a.decision = 'approved'
               AND a.profile_checksum = v_submission.profile_checksum
               AND a.decided_by NOT IN (v.created_by, v.uploaded_by)) < 2 THEN
            reason := 'policy.approval_insufficient'; RETURN NEXT;
        END IF;
        IF EXISTS (SELECT 1 FROM ml_dataset_approval a
                    WHERE a.review_submission_id = v_submission.id
                      AND a.decision IN ('rejected', 'revoked')) THEN
            reason := 'policy.review_rejected_or_revoked'; RETURN NEXT;
        END IF;
    END IF;

    SELECT * INTO v_prov FROM ml_dataset_provenance WHERE dataset_version_id = v.id;
    IF NOT FOUND THEN
        reason := 'policy.provenance_missing'; RETURN NEXT;
    ELSE
        IF NOT ('model_training' = ANY (string_to_array(v_prov.permitted_purpose, ','))) THEN
            reason := 'policy.purpose_not_permitted'; RETURN NEXT;
        END IF;
        IF v_prov.retention_until IS NULL THEN
            reason := 'policy.retention_missing'; RETURN NEXT;
        ELSIF v_prov.retention_until <= current_date THEN
            reason := 'policy.retention_expired'; RETURN NEXT;
        END IF;
    END IF;

    -- Open blocker findings and the rest of the V14.4 approval policy.
    RETURN QUERY
        SELECT DISTINCT b.reason FROM ml_dataset_version_blockers(v.id) b
         WHERE b.reason NOT IN ('policy.provenance_missing', 'policy.retention_expired');

    IF v.target_column IS NULL
       OR NOT EXISTS (SELECT 1 FROM ml_dataset_column c
                       WHERE c.dataset_version_id = v.id
                         AND v.target_column IN (c.source_name, c.normalized_name))
       OR EXISTS (SELECT 1 FROM ml_data_finding f
                   WHERE f.dataset_version_id = v.id
                     AND f.location_document->>'code' = 'leakage.target_missing'
                     AND NOT ml_finding_verified_false_positive(f.id)) THEN
        reason := 'policy.target_not_profiled'; RETURN NEXT;
    END IF;
    RETURN;
END;
$$;

-- ------------------------------------------------------------------ mapping types
DO $$ BEGIN
    CREATE TYPE ml_feature_mapping_status AS ENUM
        ('draft', 'submitted', 'approved', 'rejected', 'superseded', 'revoked');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE ml_feature_mapping_vote AS ENUM ('approve', 'reject');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE ml_feature_mapping (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    dataset_version_id uuid NOT NULL,
    version_no integer NOT NULL CHECK (version_no > 0),
    based_on_mapping_id uuid,
    status ml_feature_mapping_status NOT NULL DEFAULT 'draft',
    row_version integer NOT NULL DEFAULT 1 CHECK (row_version > 0),
    feature_schema_version varchar(64) NOT NULL CHECK (feature_schema_version ~ '^[a-z0-9][a-z0-9.-]{0,63}$'),
    split_strategy varchar(24) NOT NULL
        CHECK (split_strategy IN ('group_time', 'group', 'time', 'random_stratified')),
    target_column varchar(255) NOT NULL,
    target_kind varchar(16) NOT NULL CHECK (target_kind = 'binary'),
    positive_label varchar(16) NOT NULL CHECK (positive_label IN ('1', 'true')),
    mapping_document jsonb NOT NULL CHECK (
        jsonb_typeof(mapping_document) = 'object'
        AND jsonb_typeof(mapping_document->'columns') = 'array'
        AND octet_length(mapping_document::text) <= 65536
    ),
    mapping_checksum char(64) NOT NULL CHECK (mapping_checksum ~ '^[0-9a-f]{64}$'),
    profile_checksum char(64) NOT NULL CHECK (profile_checksum ~ '^[0-9a-f]{64}$'),
    provenance_checksum char(64) CHECK (provenance_checksum ~ '^[0-9a-f]{64}$'),
    policy_snapshot jsonb,
    policy_snapshot_checksum char(64) CHECK (policy_snapshot_checksum ~ '^[0-9a-f]{64}$'),
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    submitted_by uuid,
    submitted_at timestamptz,
    decided_at timestamptz,
    superseded_by uuid,
    superseded_at timestamptz,
    revoked_at timestamptz,
    revoked_by uuid,
    revoke_reason text CHECK (revoke_reason IS NULL OR char_length(btrim(revoke_reason)) BETWEEN 10 AND 2000),
    UNIQUE (id, organization_id),
    UNIQUE (organization_id, dataset_version_id, version_no),
    FOREIGN KEY (dataset_version_id, organization_id)
        REFERENCES ml_external_dataset_version (id, organization_id),
    FOREIGN KEY (created_by, organization_id) REFERENCES app_user (id, organization_id),
    FOREIGN KEY (submitted_by, organization_id) REFERENCES app_user (id, organization_id),
    FOREIGN KEY (revoked_by, organization_id) REFERENCES app_user (id, organization_id),
    FOREIGN KEY (based_on_mapping_id, organization_id) REFERENCES ml_feature_mapping (id, organization_id),
    FOREIGN KEY (superseded_by, organization_id) REFERENCES ml_feature_mapping (id, organization_id),
    CHECK (status = 'draft' OR (
        submitted_by = created_by AND submitted_at IS NOT NULL
        AND provenance_checksum IS NOT NULL
        AND policy_snapshot IS NOT NULL AND policy_snapshot_checksum IS NOT NULL)),
    CHECK (status NOT IN ('approved', 'rejected', 'superseded') OR decided_at IS NOT NULL),
    CHECK ((status = 'superseded') = (superseded_by IS NOT NULL AND superseded_at IS NOT NULL)),
    CHECK ((status = 'revoked') = (revoked_at IS NOT NULL AND revoked_by IS NOT NULL AND revoke_reason IS NOT NULL))
);

-- One approved and one submitted mapping per dataset version at a time.
CREATE UNIQUE INDEX ux_ml_feature_mapping_one_approved
    ON ml_feature_mapping (organization_id, dataset_version_id) WHERE status = 'approved';
CREATE UNIQUE INDEX ux_ml_feature_mapping_one_submitted
    ON ml_feature_mapping (organization_id, dataset_version_id) WHERE status = 'submitted';
CREATE INDEX ix_ml_feature_mapping_version
    ON ml_feature_mapping (organization_id, dataset_version_id, version_no DESC);

CREATE TABLE ml_feature_mapping_decision (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    mapping_id uuid NOT NULL,
    voter_id uuid NOT NULL,
    decision ml_feature_mapping_vote NOT NULL,
    rationale text NOT NULL CHECK (char_length(btrim(rationale)) BETWEEN 10 AND 2000),
    mapping_checksum char(64) NOT NULL CHECK (mapping_checksum ~ '^[0-9a-f]{64}$'),
    policy_snapshot_checksum char(64) NOT NULL CHECK (policy_snapshot_checksum ~ '^[0-9a-f]{64}$'),
    decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (mapping_id, voter_id),
    FOREIGN KEY (mapping_id, organization_id) REFERENCES ml_feature_mapping (id, organization_id),
    FOREIGN KEY (voter_id, organization_id) REFERENCES app_user (id, organization_id)
);
CREATE INDEX ix_ml_feature_mapping_decision_mapping
    ON ml_feature_mapping_decision (mapping_id, decided_at);

-- ------------------------------------------------------------ mapping policy (DB)
-- Structural and privacy invariants of a mapping document, checked in the
-- database as the final authority. The API performs the same checks first and
-- reports JSON pointers; these codes contain no values.
CREATE OR REPLACE FUNCTION ml_feature_mapping_violations(
    p_version_id uuid, p_document jsonb, p_target_column text
) RETURNS TABLE (code text)
LANGUAGE plpgsql STABLE AS $$
DECLARE
    v_target text;
BEGIN
    SELECT CASE WHEN d.target_column IS NULL THEN NULL
                ELSE (SELECT c.normalized_name FROM ml_dataset_column c
                       WHERE c.dataset_version_id = d.id
                         AND d.target_column IN (c.source_name, c.normalized_name)
                       ORDER BY (c.normalized_name = d.target_column) DESC LIMIT 1)
           END
      INTO v_target
      FROM ml_external_dataset_version d WHERE d.id = p_version_id;

    RETURN QUERY
    WITH entries AS (
        SELECT e->>'column' AS col, e->>'role' AS role
          FROM jsonb_array_elements(p_document->'columns') e
    ),
    profiled AS (
        SELECT normalized_name FROM ml_dataset_column WHERE dataset_version_id = p_version_id
    ),
    classes AS (
        SELECT e.col, e.role, ml_column_training_class(p_version_id, e.col) AS class
          FROM entries e WHERE e.col IN (SELECT normalized_name FROM profiled)
    )
    SELECT 'mapping.column_unknown' WHERE EXISTS (
        SELECT 1 FROM entries WHERE col IS NULL OR col NOT IN (SELECT normalized_name FROM profiled))
    UNION ALL
    SELECT 'mapping.column_duplicate' WHERE EXISTS (
        SELECT 1 FROM entries GROUP BY col HAVING count(*) > 1)
    UNION ALL
    SELECT 'mapping.column_missing' WHERE EXISTS (
        SELECT 1 FROM profiled WHERE normalized_name NOT IN (SELECT col FROM entries WHERE col IS NOT NULL))
    UNION ALL
    SELECT 'mapping.role_invalid' WHERE EXISTS (
        SELECT 1 FROM entries
         WHERE role IS NULL OR role NOT IN ('feature', 'target', 'identifier', 'group', 'time', 'ignore'))
    UNION ALL
    SELECT 'mapping.target_count' WHERE (SELECT count(*) FROM entries WHERE role = 'target') <> 1
    UNION ALL
    SELECT 'mapping.feature_count' WHERE (SELECT count(*) FROM entries WHERE role = 'feature') NOT BETWEEN 1 AND 32
    UNION ALL
    SELECT 'mapping.group_count' WHERE (SELECT count(*) FROM entries WHERE role = 'group') > 1
    UNION ALL
    SELECT 'mapping.time_count' WHERE (SELECT count(*) FROM entries WHERE role = 'time') > 1
    UNION ALL
    SELECT 'mapping.target_mismatch' WHERE v_target IS NULL OR p_target_column IS DISTINCT FROM v_target
        OR EXISTS (SELECT 1 FROM entries WHERE role = 'target' AND col IS DISTINCT FROM v_target)
    UNION ALL
    SELECT 'mapping.sensitive_column_role' WHERE EXISTS (
        SELECT 1 FROM classes
         WHERE (class = 'secret' AND role <> 'ignore')
            OR (class = 'restricted' AND role NOT IN ('ignore', 'identifier', 'group'))
            OR (class IN ('personal', 'leakage') AND role NOT IN ('ignore', 'identifier', 'group'))
            OR (role = 'target' AND class <> 'none'));
END;
$$;

-- ------------------------------------------------------------- mapping guards
CREATE OR REPLACE FUNCTION ml_feature_mapping_insert_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_next integer;
BEGIN
    IF NEW.status <> 'draft' OR NEW.row_version <> 1 OR NEW.submitted_by IS NOT NULL
       OR NEW.submitted_at IS NOT NULL OR NEW.decided_at IS NOT NULL
       OR NEW.policy_snapshot IS NOT NULL OR NEW.superseded_by IS NOT NULL
       OR NEW.revoked_at IS NOT NULL THEN
        RAISE EXCEPTION 'feature mappings are created as drafts' USING ERRCODE = 'check_violation';
    END IF;
    PERFORM pg_advisory_xact_lock(hashtextextended('ml_feature_mapping:' || NEW.dataset_version_id::text, 0));
    SELECT coalesce(max(version_no), 0) + 1 INTO v_next
      FROM ml_feature_mapping
     WHERE organization_id = NEW.organization_id AND dataset_version_id = NEW.dataset_version_id;
    IF NEW.version_no <> v_next THEN
        RAISE EXCEPTION 'mapping version number must be the next one' USING ERRCODE = 'check_violation';
    END IF;
    IF EXISTS (SELECT 1 FROM ml_external_training_blockers(NEW.dataset_version_id, NEW.organization_id)) THEN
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
BEGIN
    IF NEW.id <> OLD.id OR NEW.organization_id <> OLD.organization_id
       OR NEW.dataset_version_id <> OLD.dataset_version_id OR NEW.version_no <> OLD.version_no
       OR NEW.created_by <> OLD.created_by OR NEW.created_at <> OLD.created_at
       OR NEW.based_on_mapping_id IS DISTINCT FROM OLD.based_on_mapping_id THEN
        RAISE EXCEPTION 'feature mapping identity is immutable' USING ERRCODE = 'check_violation';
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
        IF EXISTS (SELECT 1 FROM ml_external_training_blockers(NEW.dataset_version_id, NEW.organization_id)) THEN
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
        IF NEW.superseded_by IS NULL OR NEW.superseded_at IS NULL OR NOT EXISTS (
            SELECT 1 FROM ml_feature_mapping m
             WHERE m.id = NEW.superseded_by AND m.organization_id = NEW.organization_id
               AND m.dataset_version_id = NEW.dataset_version_id
               AND m.version_no > NEW.version_no AND m.status = 'submitted'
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

CREATE OR REPLACE FUNCTION ml_feature_mapping_no_delete() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'feature mappings and their decisions are append-only' USING ERRCODE = 'check_violation';
END;
$$;

CREATE TRIGGER trg_ml_feature_mapping_insert BEFORE INSERT ON ml_feature_mapping
    FOR EACH ROW EXECUTE FUNCTION ml_feature_mapping_insert_guard();
CREATE TRIGGER trg_ml_feature_mapping_update BEFORE UPDATE ON ml_feature_mapping
    FOR EACH ROW EXECUTE FUNCTION ml_feature_mapping_update_guard();
CREATE TRIGGER trg_ml_feature_mapping_no_delete BEFORE DELETE ON ml_feature_mapping
    FOR EACH ROW EXECUTE FUNCTION ml_feature_mapping_no_delete();

CREATE OR REPLACE FUNCTION ml_feature_mapping_decision_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    m record;
BEGIN
    SELECT fm.status::text AS status, fm.organization_id, fm.created_by, fm.submitted_by,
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

CREATE TRIGGER trg_ml_feature_mapping_decision_guard BEFORE INSERT ON ml_feature_mapping_decision
    FOR EACH ROW EXECUTE FUNCTION ml_feature_mapping_decision_guard();
CREATE TRIGGER trg_ml_feature_mapping_decision_immutable BEFORE UPDATE OR DELETE ON ml_feature_mapping_decision
    FOR EACH ROW EXECUTE FUNCTION ml_feature_mapping_no_delete();

-- ---------------------------------------------- administrative revoke procedure
-- Separate procedure, not exposed through the HTTP API. The calling tool checks the
-- ml_external_mapping:revoke permission; the function writes its audit event.
CREATE OR REPLACE FUNCTION ml_feature_mapping_revoke(
    p_mapping_id uuid, p_actor_id uuid, p_reason text, p_correlation_id text
) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
    m record;
BEGIN
    SELECT id, organization_id, status::text AS status, version_no, mapping_checksum
      INTO m FROM ml_feature_mapping WHERE id = p_mapping_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'feature mapping not found' USING ERRCODE = 'no_data_found';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM app_user u JOIN user_role r ON r.user_id = u.id
                    WHERE u.id = p_actor_id AND u.organization_id = m.organization_id
                      AND u.status = 'active' AND r.role = 'Admin') THEN
        RAISE EXCEPTION 'revocation requires an active administrator of the organization'
            USING ERRCODE = 'insufficient_privilege';
    END IF;
    UPDATE ml_feature_mapping
       SET status = 'revoked', revoked_at = clock_timestamp(), revoked_by = p_actor_id,
           revoke_reason = btrim(p_reason), updated_at = clock_timestamp()
     WHERE id = p_mapping_id;
    INSERT INTO audit_event (id, organization_id, actor_user_id, actor_role, action, object_type,
                             object_id, result, correlation_id, after_hash, details)
    VALUES (gen_random_uuid(), m.organization_id, p_actor_id, 'Admin', 'ml.external_mapping.revoke',
            'ml_feature_mapping', m.id, 'success',
            CASE WHEN char_length(coalesce(p_correlation_id, '')) BETWEEN 8 AND 128
                 THEN p_correlation_id ELSE gen_random_uuid()::text END,
            m.mapping_checksum,
            jsonb_build_object('mapping_id', m.id::text, 'version_no', m.version_no,
                               'status_before', m.status, 'status', 'revoked'));
END;
$$;
REVOKE ALL ON FUNCTION ml_feature_mapping_revoke(uuid, uuid, text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ml_feature_mapping_revoke(uuid, uuid, text, text) TO aegis_app;

-- ---------------------------------------------------- B6: training stays disabled
-- No application path may create or advance ml_training_run in V14.6a. The guard
-- evaluates eligibility for a clear message and then refuses unconditionally.
CREATE OR REPLACE FUNCTION ml_training_run_eligibility_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM ml_external_training_blockers(NEW.external_dataset_version_id, NEW.organization_id)) THEN
        RAISE EXCEPTION 'external dataset version is not eligible for training' USING ERRCODE = 'check_violation';
    END IF;
    RAISE EXCEPTION 'external training is disabled until V14.6b' USING ERRCODE = 'check_violation';
END;
$$;

CREATE OR REPLACE FUNCTION ml_training_run_update_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'external training is disabled until V14.6b' USING ERRCODE = 'check_violation';
END;
$$;
DROP TRIGGER IF EXISTS trg_ml_training_run_update_disabled ON ml_training_run;
CREATE TRIGGER trg_ml_training_run_update_disabled BEFORE UPDATE ON ml_training_run
    FOR EACH ROW EXECUTE FUNCTION ml_training_run_update_guard();

REVOKE INSERT, UPDATE, DELETE ON ml_training_run FROM aegis_app;

-- ------------------------------------------------------------------------ grants
GRANT SELECT, INSERT ON ml_feature_mapping, ml_feature_mapping_decision TO aegis_app;
GRANT UPDATE (
    status, row_version, feature_schema_version, split_strategy, target_column,
    target_kind, positive_label, mapping_document, mapping_checksum, profile_checksum,
    provenance_checksum, policy_snapshot, policy_snapshot_checksum, updated_at,
    submitted_by, submitted_at, decided_at, superseded_by, superseded_at
) ON ml_feature_mapping TO aegis_app;
GRANT EXECUTE ON FUNCTION
    ml_external_training_blockers(uuid, uuid),
    ml_feature_mapping_violations(uuid, jsonb, text),
    ml_column_training_class(uuid, text),
    ml_finding_verified_false_positive(uuid)
TO aegis_app;

INSERT INTO schema_migrations (version, description)
VALUES ('0009', 'V14.6a external training eligibility and feature mapping')
ON CONFLICT (version) DO NOTHING;

COMMIT;
