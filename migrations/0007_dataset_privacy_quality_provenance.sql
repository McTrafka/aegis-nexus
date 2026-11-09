-- V14.4: privacy, data quality and provenance governance for external datasets.
-- Forward-only. Replaces the 0006 version approval guard function body and adds
-- finding resolutions, provenance validation and the approval blocking policy.
BEGIN;

ALTER TABLE ml_dataset_validation_job
    ADD COLUMN IF NOT EXISTS target_column varchar(255);

-- Rule acceptability. Must match external_dataset_detectors.RULES[*].acceptable:
-- secrets, schema failures and payment card numbers can only be marked false positive.
CREATE OR REPLACE FUNCTION ml_finding_acceptable(p_finding_type text, p_code text)
RETURNS boolean LANGUAGE sql IMMUTABLE AS $$
    SELECT NOT (p_finding_type IN ('secret', 'schema') OR p_code = 'pii.payment_card');
$$;

CREATE TABLE IF NOT EXISTS ml_data_finding_resolution (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    finding_id uuid NOT NULL REFERENCES ml_data_finding(id) ON DELETE CASCADE,
    decision varchar(24) NOT NULL CHECK (decision IN ('accepted', 'false_positive')),
    rationale text NOT NULL CHECK (char_length(btrim(rationale)) BETWEEN 10 AND 2000),
    decided_by uuid NOT NULL,
    decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    FOREIGN KEY (decided_by, organization_id) REFERENCES app_user (id, organization_id),
    UNIQUE (finding_id)
);

CREATE OR REPLACE FUNCTION ml_data_finding_resolution_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_finding record;
BEGIN
    SELECT f.status, f.finding_type, f.location_document->>'code' AS code,
           v.organization_id, v.status::text AS version_status
      INTO v_finding
      FROM ml_data_finding f
      JOIN ml_external_dataset_version v ON v.id = f.dataset_version_id
     WHERE f.id = NEW.finding_id
       FOR UPDATE OF f;
    IF NOT FOUND OR v_finding.organization_id <> NEW.organization_id THEN
        RAISE EXCEPTION 'finding not found in organization' USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v_finding.version_status NOT IN ('profiled', 'review_required') THEN
        RAISE EXCEPTION 'findings of a % dataset version cannot be resolved', v_finding.version_status
            USING ERRCODE = 'check_violation';
    END IF;
    IF v_finding.status <> 'open' THEN
        RAISE EXCEPTION 'finding is already resolved' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.decision = 'accepted' AND NOT ml_finding_acceptable(v_finding.finding_type, v_finding.code) THEN
        RAISE EXCEPTION 'finding % can only be marked false positive', v_finding.code
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE OR REPLACE FUNCTION ml_data_finding_resolution_apply() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    UPDATE ml_data_finding SET status = NEW.decision WHERE id = NEW.finding_id;
    RETURN NULL;
END;
$$;

DROP TRIGGER IF EXISTS trg_ml_data_finding_resolution_guard ON ml_data_finding_resolution;
CREATE TRIGGER trg_ml_data_finding_resolution_guard
    BEFORE INSERT ON ml_data_finding_resolution
    FOR EACH ROW EXECUTE FUNCTION ml_data_finding_resolution_guard();
DROP TRIGGER IF EXISTS trg_ml_data_finding_resolution_apply ON ml_data_finding_resolution;
CREATE TRIGGER trg_ml_data_finding_resolution_apply
    AFTER INSERT ON ml_data_finding_resolution
    FOR EACH ROW EXECUTE FUNCTION ml_data_finding_resolution_apply();

-- Finding status changes only through a recorded resolution.
CREATE OR REPLACE FUNCTION ml_data_finding_status_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = OLD.status THEN
        RETURN NEW;
    END IF;
    IF OLD.status = 'open' AND EXISTS (
        SELECT 1 FROM ml_data_finding_resolution r
        WHERE r.finding_id = NEW.id AND r.decision = NEW.status
    ) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'finding status % -> % requires a recorded resolution', OLD.status, NEW.status
        USING ERRCODE = 'check_violation';
END;
$$;

DROP TRIGGER IF EXISTS trg_ml_data_finding_status ON ml_data_finding;
CREATE TRIGGER trg_ml_data_finding_status
    BEFORE UPDATE OF status ON ml_data_finding
    FOR EACH ROW EXECUTE FUNCTION ml_data_finding_status_guard();

-- Provenance: immutable (insert-only grant from 0005), validated on insert.
CREATE OR REPLACE FUNCTION ml_dataset_provenance_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_status text;
BEGIN
    SELECT status::text INTO v_status FROM ml_external_dataset_version WHERE id = NEW.dataset_version_id;
    IF v_status IS NULL OR v_status NOT IN ('profiled', 'review_required') THEN
        RAISE EXCEPTION 'provenance can only be recorded for a profiled dataset version'
            USING ERRCODE = 'check_violation';
    END IF;
    IF char_length(btrim(NEW.source_owner)) = 0
       OR char_length(btrim(NEW.permitted_purpose)) = 0
       OR char_length(btrim(NEW.license_or_terms)) = 0 THEN
        RAISE EXCEPTION 'provenance fields cannot be blank' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.lawful_basis NOT IN (
        'consent', 'contract', 'legal_obligation', 'vital_interests',
        'public_task', 'legitimate_interests', 'no_personal_data'
    ) THEN
        RAISE EXCEPTION 'unsupported lawful basis' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.contains_personal_data AND NEW.lawful_basis = 'no_personal_data' THEN
        RAISE EXCEPTION 'a dataset with personal data needs a lawful basis' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.retention_until IS NOT NULL AND NEW.retention_until <= current_date THEN
        RAISE EXCEPTION 'retention date must be in the future' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.source_uri IS NOT NULL AND NEW.source_uri ~* '^[a-z][a-z0-9+.-]*://[^/@]*@' THEN
        RAISE EXCEPTION 'source URI must not contain credentials' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_ml_dataset_provenance_guard ON ml_dataset_provenance;
CREATE TRIGGER trg_ml_dataset_provenance_guard
    BEFORE INSERT ON ml_dataset_provenance
    FOR EACH ROW EXECUTE FUNCTION ml_dataset_provenance_guard();

-- Approval blocking policy: the single source of truth for API readiness and
-- database enforcement. Returns one row per blocking reason.
CREATE OR REPLACE FUNCTION ml_dataset_version_blockers(p_version_id uuid)
RETURNS TABLE (reason text, finding_id uuid)
LANGUAGE sql STABLE AS $$
    WITH v AS (
        SELECT id, status::text AS status, normalized_checksum
        FROM ml_external_dataset_version WHERE id = p_version_id
    ),
    prov AS (
        SELECT * FROM ml_dataset_provenance WHERE dataset_version_id = p_version_id
    )
    SELECT 'policy.version_not_reviewable', NULL::uuid
      FROM v WHERE v.status NOT IN ('profiled', 'review_required', 'approved')
    UNION ALL
    SELECT 'policy.profile_missing', NULL
      FROM v WHERE NOT EXISTS (SELECT 1 FROM ml_dataset_profile p WHERE p.dataset_version_id = v.id)
    UNION ALL
    SELECT 'policy.provenance_missing', NULL
      FROM v WHERE NOT EXISTS (SELECT 1 FROM prov)
    UNION ALL
    SELECT 'policy.retention_expired', NULL
      FROM prov WHERE prov.retention_until IS NOT NULL AND prov.retention_until <= current_date
    UNION ALL
    SELECT 'policy.finding_unresolved', f.id
      FROM ml_data_finding f
     WHERE f.dataset_version_id = p_version_id
       AND f.status = 'open' AND f.severity IN ('warning', 'critical')
    UNION ALL
    SELECT 'policy.finding_not_acceptable', f.id
      FROM ml_data_finding f
     WHERE f.dataset_version_id = p_version_id
       AND f.status IN ('accepted', 'resolved')
       AND NOT ml_finding_acceptable(f.finding_type, f.location_document->>'code')
    UNION ALL
    SELECT 'policy.personal_data_undeclared', f.id
      FROM ml_data_finding f
     WHERE f.dataset_version_id = p_version_id
       AND f.finding_type = 'personal_data'
       AND f.severity IN ('warning', 'critical')
       AND f.status <> 'false_positive'
       AND NOT EXISTS (SELECT 1 FROM prov WHERE prov.contains_personal_data)
$$;

CREATE OR REPLACE FUNCTION ml_dataset_approval_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v_checksum text;
    v_org uuid;
BEGIN
    IF NEW.submitted_by = NEW.decided_by THEN
        RAISE EXCEPTION 'approval requires two different people' USING ERRCODE = 'check_violation';
    END IF;
    SELECT normalized_checksum, organization_id INTO v_checksum, v_org
      FROM ml_external_dataset_version WHERE id = NEW.dataset_version_id FOR UPDATE;
    IF NOT EXISTS (
        SELECT 1 FROM app_user u WHERE u.id IN (NEW.submitted_by, NEW.decided_by)
        GROUP BY u.organization_id HAVING count(*) = 2 AND u.organization_id = v_org
    ) THEN
        RAISE EXCEPTION 'approval actors must belong to the dataset organization'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.decision = 'approved' THEN
        IF v_checksum IS NULL OR NEW.profile_checksum <> v_checksum THEN
            RAISE EXCEPTION 'approval must reference the current profile checksum'
                USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM ml_dataset_version_blockers(NEW.dataset_version_id)) THEN
            RAISE EXCEPTION 'dataset version has unresolved blocking conditions'
                USING ERRCODE = 'check_violation';
        END IF;
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_ml_dataset_approval_guard ON ml_dataset_approval;
CREATE TRIGGER trg_ml_dataset_approval_guard
    BEFORE INSERT ON ml_dataset_approval
    FOR EACH ROW EXECUTE FUNCTION ml_dataset_approval_guard();

-- Replaces the 0006 body: approval becomes reachable only through a policy-clean
-- approval record; rejection, revocation and expiry stay disabled until V14.5.
CREATE OR REPLACE FUNCTION ml_external_dataset_version_approval_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'INSERT' THEN
        IF NEW.status IN ('approved', 'rejected', 'revoked', 'expired') OR NEW.approved_at IS NOT NULL THEN
            RAISE EXCEPTION 'dataset versions cannot be created in a decided state'
                USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF NEW.status IN ('rejected', 'revoked', 'expired') THEN
        RAISE EXCEPTION 'external dataset rejection workflow is not enabled'
            USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.status = 'approved' AND OLD.status IS DISTINCT FROM 'approved' THEN
        IF OLD.status NOT IN ('profiled', 'review_required') OR NEW.approved_at IS NULL THEN
            RAISE EXCEPTION 'only a profiled dataset version can be approved'
                USING ERRCODE = 'check_violation';
        END IF;
        IF EXISTS (SELECT 1 FROM ml_dataset_version_blockers(NEW.id)) THEN
            RAISE EXCEPTION 'dataset version has unresolved blocking conditions'
                USING ERRCODE = 'check_violation';
        END IF;
        IF NOT EXISTS (
            SELECT 1 FROM ml_dataset_approval a
            WHERE a.dataset_version_id = NEW.id AND a.decision = 'approved'
              AND a.profile_checksum = NEW.normalized_checksum
        ) THEN
            RAISE EXCEPTION 'approval record is required' USING ERRCODE = 'check_violation';
        END IF;
        RETURN NEW;
    END IF;
    IF OLD.status = 'approved' AND NEW IS DISTINCT FROM OLD THEN
        RAISE EXCEPTION 'approved dataset versions are immutable' USING ERRCODE = 'check_violation';
    END IF;
    IF NEW.approved_at IS NOT NULL AND NEW.status <> 'approved' THEN
        RAISE EXCEPTION 'approved_at requires approved status' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

GRANT SELECT, INSERT ON ml_data_finding_resolution TO aegis_app;
GRANT UPDATE (target_column) ON ml_dataset_validation_job TO aegis_app;

INSERT INTO schema_migrations (version, description)
VALUES ('0007', 'V14.4 privacy, data quality and provenance governance')
ON CONFLICT (version) DO NOTHING;

COMMIT;
