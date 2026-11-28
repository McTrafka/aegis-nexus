-- V14.7 (issue #83): approval of an external dataset version for the purpose infrastructure_model,
-- independent of the ML review of 0008, which is unchanged. Forward-only.
--
-- * ml_dataset_infrastructure_review: one submission per version and purpose run (pending/approved
--   may exist only once per version; a rejected or revoked review allows a new submission).
-- * ml_dataset_infrastructure_decision: four-eyes votes; reviewers are never the uploader, the
--   version creator or the submitter, and must be active in the dataset's organization.
-- * ml_dataset_infrastructure_approval(version, org): the active approval (approved, not revoked, >= 2
--   distinct current approvals, profile and file unchanged, no blocking condition) or NULL.
-- * import_job.source_*: an import created from a dataset version carries the version, the review and
--   the file sha256; inserting it and moving it to 'committing' both require the active approval, so a
--   revocation blocks every new import and every not yet committed one.
-- The CSV records schema itself (infrastructure-records-1.0) is checked by the API on submission and
-- on every import (aegis_nexus.infrastructure_dataset); the database cannot parse the file.
BEGIN;

CREATE TABLE ml_dataset_infrastructure_review (
 id uuid PRIMARY KEY,
 organization_id uuid NOT NULL REFERENCES organization(id),
 dataset_version_id uuid NOT NULL REFERENCES ml_external_dataset_version(id),
 submitted_by uuid NOT NULL,
 profile_checksum char(64) NOT NULL CHECK (profile_checksum ~ '^[0-9a-f]{64}$'),
 source_sha256 char(64) NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
 records_schema varchar(64) NOT NULL CHECK (records_schema = 'infrastructure-records-1.0'),
 summary jsonb NOT NULL DEFAULT '{}'::jsonb,
 status varchar(16) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected','revoked')),
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 decided_at timestamptz,
 revoked_at timestamptz,
 revoked_by uuid,
 revoke_reason text CHECK (revoke_reason IS NULL OR char_length(btrim(revoke_reason)) BETWEEN 10 AND 2000),
 FOREIGN KEY (submitted_by, organization_id) REFERENCES app_user(id, organization_id),
 FOREIGN KEY (revoked_by, organization_id) REFERENCES app_user(id, organization_id),
 UNIQUE (id, dataset_version_id),
 UNIQUE (id, organization_id),
 CHECK ((status = 'revoked') = (revoked_at IS NOT NULL AND revoked_by IS NOT NULL AND revoke_reason IS NOT NULL))
);
CREATE UNIQUE INDEX ux_ml_infra_review_open
 ON ml_dataset_infrastructure_review(dataset_version_id) WHERE status IN ('pending','approved');
CREATE INDEX ix_ml_infra_review_org_time ON ml_dataset_infrastructure_review(organization_id, submitted_at DESC);

CREATE TABLE ml_dataset_infrastructure_decision (
 id uuid PRIMARY KEY,
 organization_id uuid NOT NULL REFERENCES organization(id),
 review_id uuid NOT NULL,
 dataset_version_id uuid NOT NULL,
 decided_by uuid NOT NULL,
 decision varchar(16) NOT NULL CHECK (decision IN ('approved','rejected')),
 rationale text NOT NULL CHECK (char_length(rationale) <= 2000),
 profile_checksum char(64) NOT NULL CHECK (profile_checksum ~ '^[0-9a-f]{64}$'),
 decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 FOREIGN KEY (review_id, dataset_version_id) REFERENCES ml_dataset_infrastructure_review(id, dataset_version_id),
 FOREIGN KEY (review_id, organization_id) REFERENCES ml_dataset_infrastructure_review(id, organization_id),
 FOREIGN KEY (decided_by, organization_id) REFERENCES app_user(id, organization_id),
 UNIQUE (review_id, decided_by)
);

CREATE FUNCTION ml_dataset_infrastructure_approval(p_version_id uuid, p_organization_id uuid) RETURNS uuid
LANGUAGE sql STABLE AS $$
 SELECT r.id
   FROM ml_dataset_infrastructure_review r
   JOIN ml_external_dataset_version v ON v.id = r.dataset_version_id
   JOIN ml_dataset_profile p ON p.dataset_version_id = v.id
   JOIN ml_dataset_asset a ON a.id = v.asset_id
  WHERE r.dataset_version_id = p_version_id AND r.organization_id = p_organization_id
    AND v.organization_id = p_organization_id AND r.status = 'approved'
    AND p.checksum = r.profile_checksum AND v.normalized_checksum = r.profile_checksum
    AND a.sha256 = r.source_sha256
    AND (SELECT count(DISTINCT d.decided_by) FROM ml_dataset_infrastructure_decision d
          WHERE d.review_id = r.id AND d.decision = 'approved' AND d.profile_checksum = r.profile_checksum) >= 2
    AND NOT EXISTS (SELECT 1 FROM ml_dataset_infrastructure_decision d WHERE d.review_id = r.id AND d.decision = 'rejected')
    AND NOT EXISTS (SELECT 1 FROM ml_dataset_version_blockers(p_version_id))
$$;

CREATE FUNCTION ml_dataset_infrastructure_review_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v record;
BEGIN
 SELECT d.organization_id, d.created_by, d.status::text AS status, d.normalized_checksum,
        p.checksum AS profile_checksum, a.sha256 AS file_sha256
   INTO v FROM ml_external_dataset_version d
   JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
   JOIN ml_dataset_asset a ON a.id = d.asset_id
  WHERE d.id = NEW.dataset_version_id FOR UPDATE OF d;
 IF NOT FOUND OR v.organization_id <> NEW.organization_id THEN
  RAISE EXCEPTION 'dataset version not found in organization' USING ERRCODE = 'foreign_key_violation';
 END IF;
 IF NEW.status <> 'pending' OR NEW.decided_at IS NOT NULL OR NEW.revoked_at IS NOT NULL THEN
  RAISE EXCEPTION 'an infrastructure review starts pending' USING ERRCODE = 'check_violation';
 END IF;
 IF NEW.submitted_by <> v.created_by THEN
  RAISE EXCEPTION 'only the dataset version creator can submit it for infrastructure_model' USING ERRCODE = 'check_violation';
 END IF;
 IF v.status NOT IN ('profiled', 'review_required', 'approved') THEN
  RAISE EXCEPTION 'only a profiled dataset version can be submitted for infrastructure_model' USING ERRCODE = 'check_violation';
 END IF;
 IF v.normalized_checksum IS NULL OR v.normalized_checksum <> v.profile_checksum OR NEW.profile_checksum <> v.profile_checksum THEN
  RAISE EXCEPTION 'submission must reference the current profile checksum' USING ERRCODE = 'check_violation';
 END IF;
 IF NEW.source_sha256 <> v.file_sha256 THEN
  RAISE EXCEPTION 'submission must reference the stored dataset file' USING ERRCODE = 'check_violation';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM ml_dataset_provenance pr WHERE pr.dataset_version_id = NEW.dataset_version_id
                 AND 'cyber_risk_modelling' = ANY (string_to_array(pr.permitted_purpose, ','))) THEN
  RAISE EXCEPTION 'provenance must permit the purpose cyber_risk_modelling' USING ERRCODE = 'check_violation';
 END IF;
 IF EXISTS (SELECT 1 FROM ml_dataset_version_blockers(NEW.dataset_version_id)) THEN
  RAISE EXCEPTION 'dataset version has unresolved blocking conditions' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER trg_ml_dataset_infrastructure_review_insert BEFORE INSERT ON ml_dataset_infrastructure_review
 FOR EACH ROW EXECUTE FUNCTION ml_dataset_infrastructure_review_insert_guard();

CREATE FUNCTION ml_dataset_infrastructure_decision_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v record;
BEGIN
 SELECT r.status, r.submitted_by, r.profile_checksum AS review_checksum, d.created_by, a.uploaded_by,
        p.checksum AS current_checksum, d.organization_id
   INTO v FROM ml_dataset_infrastructure_review r
   JOIN ml_external_dataset_version d ON d.id = r.dataset_version_id
   JOIN ml_dataset_asset a ON a.id = d.asset_id
   JOIN ml_dataset_profile p ON p.dataset_version_id = d.id
  WHERE r.id = NEW.review_id AND r.dataset_version_id = NEW.dataset_version_id FOR UPDATE OF r;
 IF NOT FOUND OR v.organization_id <> NEW.organization_id THEN
  RAISE EXCEPTION 'infrastructure review not found in organization' USING ERRCODE = 'foreign_key_violation';
 END IF;
 IF v.status <> 'pending' THEN
  RAISE EXCEPTION 'infrastructure review is no longer pending' USING ERRCODE = 'serialization_failure';
 END IF;
 IF NEW.decided_by IN (v.created_by, v.uploaded_by, v.submitted_by) THEN
  RAISE EXCEPTION 'the dataset uploader, creator or submitter cannot review it' USING ERRCODE = 'check_violation';
 END IF;
 IF NOT EXISTS (SELECT 1 FROM app_user u WHERE u.id = NEW.decided_by AND u.organization_id = v.organization_id AND u.status = 'active') THEN
  RAISE EXCEPTION 'reviewer must be active in the dataset organization' USING ERRCODE = 'foreign_key_violation';
 END IF;
 IF NEW.profile_checksum <> v.review_checksum OR v.current_checksum <> v.review_checksum THEN
  RAISE EXCEPTION 'dataset profile checksum changed after submission' USING ERRCODE = 'check_violation';
 END IF;
 IF NEW.decision = 'approved' AND EXISTS (SELECT 1 FROM ml_dataset_version_blockers(NEW.dataset_version_id)) THEN
  RAISE EXCEPTION 'dataset version has unresolved blocking conditions' USING ERRCODE = 'check_violation';
 END IF;
 IF NEW.decision = 'rejected' AND char_length(btrim(NEW.rationale)) < 10 THEN
  RAISE EXCEPTION 'rejection rationale must contain at least 10 characters' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER trg_ml_dataset_infrastructure_decision BEFORE INSERT ON ml_dataset_infrastructure_decision
 FOR EACH ROW EXECUTE FUNCTION ml_dataset_infrastructure_decision_guard();

CREATE FUNCTION ml_dataset_infrastructure_review_update_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF (NEW.id, NEW.organization_id, NEW.dataset_version_id, NEW.submitted_by, NEW.profile_checksum,
     NEW.source_sha256, NEW.records_schema, NEW.summary, NEW.submitted_at)
    IS DISTINCT FROM
    (OLD.id, OLD.organization_id, OLD.dataset_version_id, OLD.submitted_by, OLD.profile_checksum,
     OLD.source_sha256, OLD.records_schema, OLD.summary, OLD.submitted_at) THEN
  RAISE EXCEPTION 'an infrastructure review is immutable except for its decision' USING ERRCODE = 'check_violation';
 END IF;
 IF OLD.status = 'pending' AND NEW.status = 'approved' THEN
  IF NEW.decided_at IS NULL OR (SELECT count(DISTINCT d.decided_by) FROM ml_dataset_infrastructure_decision d
       WHERE d.review_id = NEW.id AND d.decision = 'approved' AND d.profile_checksum = NEW.profile_checksum) < 2
     OR EXISTS (SELECT 1 FROM ml_dataset_version_blockers(NEW.dataset_version_id)) THEN
   RAISE EXCEPTION 'two current approvals by different reviewers are required' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
 END IF;
 IF OLD.status = 'pending' AND NEW.status = 'rejected' THEN
  IF NEW.decided_at IS NULL OR NOT EXISTS (SELECT 1 FROM ml_dataset_infrastructure_decision d
       WHERE d.review_id = NEW.id AND d.decision = 'rejected' AND char_length(btrim(d.rationale)) >= 10) THEN
   RAISE EXCEPTION 'a reasoned rejection decision is required' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
 END IF;
 IF OLD.status = 'approved' AND NEW.status = 'revoked' THEN
  IF NOT EXISTS (SELECT 1 FROM app_user u WHERE u.id = NEW.revoked_by AND u.organization_id = NEW.organization_id
                  AND u.status = 'active') THEN
   RAISE EXCEPTION 'the revoking user must be active in the dataset organization' USING ERRCODE = 'foreign_key_violation';
  END IF;
  RETURN NEW;
 END IF;
 IF NEW IS DISTINCT FROM OLD THEN
  RAISE EXCEPTION 'infrastructure review transition % -> % is not allowed', OLD.status, NEW.status USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER trg_ml_dataset_infrastructure_review_update BEFORE UPDATE ON ml_dataset_infrastructure_review
 FOR EACH ROW EXECUTE FUNCTION ml_dataset_infrastructure_review_update_guard();

CREATE FUNCTION ml_infrastructure_review_no_delete() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 RAISE EXCEPTION 'infrastructure reviews and decisions are append-only' USING ERRCODE = 'check_violation';
END $$;
CREATE TRIGGER trg_ml_dataset_infrastructure_review_no_delete BEFORE DELETE ON ml_dataset_infrastructure_review
 FOR EACH ROW EXECUTE FUNCTION ml_infrastructure_review_no_delete();
CREATE TRIGGER trg_ml_dataset_infrastructure_decision_no_change BEFORE UPDATE OR DELETE ON ml_dataset_infrastructure_decision
 FOR EACH ROW EXECUTE FUNCTION ml_infrastructure_review_no_delete();

-- Imports created from an approved dataset version.
ALTER TABLE import_job ADD COLUMN source_dataset_version_id uuid REFERENCES ml_external_dataset_version(id);
ALTER TABLE import_job ADD COLUMN source_infrastructure_review_id uuid;
ALTER TABLE import_job ADD COLUMN source_sha256 char(64) CHECK (source_sha256 IS NULL OR source_sha256 ~ '^[0-9a-f]{64}$');
ALTER TABLE import_job ADD FOREIGN KEY (source_infrastructure_review_id, organization_id)
 REFERENCES ml_dataset_infrastructure_review(id, organization_id);
ALTER TABLE import_job ADD CONSTRAINT import_job_dataset_source_complete CHECK (
 (source_dataset_version_id IS NULL AND source_infrastructure_review_id IS NULL AND source_sha256 IS NULL)
 OR (source_dataset_version_id IS NOT NULL AND source_infrastructure_review_id IS NOT NULL AND source_sha256 IS NOT NULL));

CREATE FUNCTION import_job_dataset_source_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE active uuid; file_sha char(64);
BEGIN
 IF TG_OP = 'UPDATE' THEN
  IF (NEW.source_dataset_version_id, NEW.source_infrastructure_review_id, NEW.source_sha256)
     IS DISTINCT FROM (OLD.source_dataset_version_id, OLD.source_infrastructure_review_id, OLD.source_sha256) THEN
   RAISE EXCEPTION 'the dataset source of an import is immutable' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.source_dataset_version_id IS NULL OR NEW.status IS NOT DISTINCT FROM OLD.status
     OR NEW.status::text <> 'committing' THEN
   RETURN NEW;
  END IF;
 ELSIF NEW.source_dataset_version_id IS NULL THEN
  RETURN NEW;
 END IF;
 active := ml_dataset_infrastructure_approval(NEW.source_dataset_version_id, NEW.organization_id);
 SELECT a.sha256 INTO file_sha FROM ml_external_dataset_version v JOIN ml_dataset_asset a ON a.id = v.asset_id
  WHERE v.id = NEW.source_dataset_version_id;
 IF active IS NULL OR active <> NEW.source_infrastructure_review_id OR file_sha IS DISTINCT FROM NEW.source_sha256 THEN
  RAISE EXCEPTION 'dataset version has no active approval for infrastructure_model' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER trg_import_job_dataset_source BEFORE INSERT OR UPDATE ON import_job
 FOR EACH ROW EXECUTE FUNCTION import_job_dataset_source_guard();

GRANT SELECT, INSERT ON ml_dataset_infrastructure_review, ml_dataset_infrastructure_decision TO aegis_app;
GRANT UPDATE (status, decided_at, revoked_at, revoked_by, revoke_reason) ON ml_dataset_infrastructure_review TO aegis_app;
REVOKE ALL ON FUNCTION ml_dataset_infrastructure_approval(uuid, uuid) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION ml_dataset_infrastructure_approval(uuid, uuid) TO aegis_app;

INSERT INTO schema_migrations(version, description)
 VALUES ('0015', 'V14.7 dataset approval for infrastructure_model, import from an approved dataset version')
 ON CONFLICT (version) DO NOTHING;
COMMIT;
