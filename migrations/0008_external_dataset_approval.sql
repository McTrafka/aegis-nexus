-- V14.5 governed external dataset review; forward-only.
BEGIN;

CREATE TABLE ml_dataset_review_submission (
 id uuid PRIMARY KEY,
 organization_id uuid NOT NULL REFERENCES organization(id),
 dataset_version_id uuid NOT NULL UNIQUE REFERENCES ml_external_dataset_version(id),
 submitted_by uuid NOT NULL,
 profile_checksum char(64) NOT NULL CHECK (profile_checksum ~ '^[0-9a-f]{64}$'),
 status varchar(24) NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','approved','rejected')),
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 decided_at timestamptz,
 FOREIGN KEY (submitted_by, organization_id) REFERENCES app_user(id, organization_id),
 UNIQUE(id,dataset_version_id)
);
ALTER TABLE ml_dataset_approval ADD COLUMN review_submission_id uuid;
ALTER TABLE ml_dataset_approval ADD COLUMN organization_id uuid;
ALTER TABLE ml_dataset_approval ADD FOREIGN KEY (review_submission_id,dataset_version_id)
 REFERENCES ml_dataset_review_submission(id,dataset_version_id);
ALTER TABLE ml_dataset_approval ADD FOREIGN KEY (organization_id) REFERENCES organization(id);
CREATE UNIQUE INDEX ux_ml_dataset_approval_reviewer
 ON ml_dataset_approval(dataset_version_id,decided_by) WHERE review_submission_id IS NOT NULL;
CREATE INDEX ix_ml_review_submission_org_status_time
 ON ml_dataset_review_submission(organization_id,status,submitted_at DESC);

CREATE OR REPLACE FUNCTION ml_dataset_review_submission_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v record;
BEGIN
 SELECT d.organization_id,d.created_by,d.status::text status,d.normalized_checksum,p.checksum profile_checksum
 INTO v FROM ml_external_dataset_version d JOIN ml_dataset_profile p ON p.dataset_version_id=d.id
 WHERE d.id=NEW.dataset_version_id FOR UPDATE OF d;
 IF NOT FOUND OR v.organization_id<>NEW.organization_id THEN
  RAISE EXCEPTION 'dataset version not found in organization' USING ERRCODE='foreign_key_violation';
 END IF;
 IF v.status NOT IN ('profiled','review_required') OR NEW.submitted_by<>v.created_by THEN
  RAISE EXCEPTION 'only the dataset creator can submit a profiled version' USING ERRCODE='check_violation';
 END IF;
 IF v.normalized_checksum IS NULL OR v.normalized_checksum<>v.profile_checksum OR NEW.profile_checksum<>v.profile_checksum THEN
  RAISE EXCEPTION 'submission must reference the current profile checksum' USING ERRCODE='check_violation';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM ml_dataset_provenance WHERE dataset_version_id=NEW.dataset_version_id) THEN
  RAISE EXCEPTION 'dataset provenance is required before review' USING ERRCODE='check_violation';
 END IF;
 IF EXISTS(SELECT 1 FROM ml_dataset_version_blockers(NEW.dataset_version_id)) THEN
  RAISE EXCEPTION 'dataset version has unresolved blocking conditions' USING ERRCODE='check_violation';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER trg_ml_dataset_review_submission_guard BEFORE INSERT ON ml_dataset_review_submission
 FOR EACH ROW EXECUTE FUNCTION ml_dataset_review_submission_guard();

CREATE OR REPLACE FUNCTION ml_dataset_approval_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v record; blockers integer;
BEGIN
 IF NEW.review_submission_id IS NULL OR NEW.organization_id IS NULL THEN
  RAISE EXCEPTION 'a governed review submission is required' USING ERRCODE='check_violation';
 END IF;
 SELECT d.organization_id,d.created_by,a.uploaded_by,d.status::text version_status,d.normalized_checksum,
        p.checksum current_checksum,s.submitted_by,s.profile_checksum submitted_checksum,s.status submission_status
 INTO v FROM ml_external_dataset_version d
 JOIN ml_dataset_asset a ON a.id=d.asset_id
 JOIN ml_dataset_profile p ON p.dataset_version_id=d.id
 JOIN ml_dataset_review_submission s ON s.id=NEW.review_submission_id AND s.dataset_version_id=d.id
 WHERE d.id=NEW.dataset_version_id FOR UPDATE OF d,s;
 IF NOT FOUND OR v.organization_id<>NEW.organization_id THEN
  RAISE EXCEPTION 'dataset review not found in organization' USING ERRCODE='foreign_key_violation';
 END IF;
 IF v.submission_status<>'pending' OR v.version_status<>'review_required' THEN
  RAISE EXCEPTION 'dataset review is no longer pending' USING ERRCODE='serialization_failure';
 END IF;
 IF NEW.decided_by IN (v.created_by,v.uploaded_by,v.submitted_by) OR NEW.submitted_by<>v.submitted_by THEN
  RAISE EXCEPTION 'the dataset uploader or submitter cannot review their own version' USING ERRCODE='check_violation';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM app_user u WHERE u.id=NEW.decided_by AND u.organization_id=v.organization_id AND u.status='active') THEN
  RAISE EXCEPTION 'reviewer must be active in the dataset organization' USING ERRCODE='foreign_key_violation';
 END IF;
 IF v.normalized_checksum IS NULL OR v.current_checksum<>v.normalized_checksum
    OR v.submitted_checksum<>v.current_checksum OR NEW.profile_checksum<>v.current_checksum THEN
  RAISE EXCEPTION 'dataset profile checksum changed after submission' USING ERRCODE='check_violation';
 END IF;
 IF NOT EXISTS(SELECT 1 FROM ml_dataset_provenance WHERE dataset_version_id=NEW.dataset_version_id) THEN
  RAISE EXCEPTION 'dataset provenance is missing' USING ERRCODE='check_violation';
 END IF;
 SELECT count(*) INTO blockers FROM ml_dataset_version_blockers(NEW.dataset_version_id);
 IF NEW.decision='approved' AND blockers<>0 THEN
  RAISE EXCEPTION 'dataset version has unresolved blocking conditions' USING ERRCODE='check_violation';
 END IF;
 IF NEW.decision='rejected' AND char_length(btrim(NEW.rationale))<10 THEN
  RAISE EXCEPTION 'rejection rationale must contain at least 10 characters' USING ERRCODE='check_violation';
 END IF;
 IF NEW.decision NOT IN ('approved','rejected') THEN
  RAISE EXCEPTION 'only approve or reject decisions are accepted' USING ERRCODE='check_violation';
 END IF;
 RETURN NEW;
END $$;
DROP TRIGGER trg_ml_dataset_approval_guard ON ml_dataset_approval;
CREATE TRIGGER trg_ml_dataset_approval_guard BEFORE INSERT ON ml_dataset_approval
 FOR EACH ROW EXECUTE FUNCTION ml_dataset_approval_guard();

CREATE OR REPLACE FUNCTION ml_external_dataset_version_approval_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='INSERT' THEN
  IF NEW.status IN ('approved','rejected','revoked','expired') OR NEW.approved_at IS NOT NULL THEN
   RAISE EXCEPTION 'dataset versions cannot be created in a decided state' USING ERRCODE='check_violation';
  END IF; RETURN NEW;
 END IF;
 IF OLD.status='approved' AND NEW IS DISTINCT FROM OLD THEN
  RAISE EXCEPTION 'approved dataset versions are immutable' USING ERRCODE='check_violation';
 END IF;
 IF NEW.status='review_required' AND OLD.status IN ('profiled','review_required') THEN RETURN NEW; END IF;
 IF NEW.status='approved' AND OLD.status='review_required' THEN
  IF NEW.approved_at IS NULL OR EXISTS(SELECT 1 FROM ml_dataset_version_blockers(NEW.id))
   OR NOT EXISTS(
    SELECT 1 FROM ml_dataset_review_submission s JOIN ml_dataset_approval a ON a.review_submission_id=s.id
    WHERE s.dataset_version_id=NEW.id AND s.status='pending' AND a.decision='approved'
      AND a.profile_checksum=NEW.normalized_checksum GROUP BY s.id HAVING count(DISTINCT a.decided_by)>=2
   ) THEN RAISE EXCEPTION 'two current approvals are required' USING ERRCODE='check_violation'; END IF;
  RETURN NEW;
 END IF;
 IF NEW.status='rejected' AND OLD.status='review_required' THEN
  IF NEW.approved_at IS NOT NULL OR NOT EXISTS(
   SELECT 1 FROM ml_dataset_review_submission s JOIN ml_dataset_approval a ON a.review_submission_id=s.id
   WHERE s.dataset_version_id=NEW.id AND s.status='pending' AND a.decision='rejected'
     AND char_length(btrim(a.rationale))>=10
  ) THEN RAISE EXCEPTION 'a reasoned rejection decision is required' USING ERRCODE='check_violation'; END IF;
  RETURN NEW;
 END IF;
 IF NEW IS DISTINCT FROM OLD THEN
  RAISE EXCEPTION 'external dataset transition % -> % is not allowed',OLD.status,NEW.status USING ERRCODE='check_violation';
 END IF; RETURN NEW;
END $$;

CREATE OR REPLACE FUNCTION ml_approved_dataset_dependent_immutable() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE version_id uuid;
BEGIN
 version_id:=COALESCE(NEW.dataset_version_id,OLD.dataset_version_id);
 IF EXISTS(SELECT 1 FROM ml_external_dataset_version WHERE id=version_id AND status='approved') THEN
  RAISE EXCEPTION 'approved dataset versions are immutable' USING ERRCODE='check_violation';
 END IF; RETURN COALESCE(NEW,OLD);
END $$;
DO $$ DECLARE t text; BEGIN
 FOREACH t IN ARRAY ARRAY['ml_dataset_profile','ml_dataset_column','ml_data_finding','ml_dataset_provenance'] LOOP
  EXECUTE format('CREATE TRIGGER trg_%s_approved_immutable BEFORE INSERT OR UPDATE OR DELETE ON %I FOR EACH ROW EXECUTE FUNCTION ml_approved_dataset_dependent_immutable()',t,t);
 END LOOP;
END $$;

CREATE OR REPLACE FUNCTION ml_training_run_eligibility_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF NOT EXISTS(
  SELECT 1 FROM ml_external_dataset_version d
  JOIN ml_dataset_profile p ON p.dataset_version_id=d.id
  JOIN ml_dataset_review_submission s ON s.dataset_version_id=d.id AND s.status='approved'
  WHERE d.id=NEW.external_dataset_version_id AND d.organization_id=NEW.organization_id
   AND d.status='approved' AND d.approved_at IS NOT NULL
   AND p.checksum=d.normalized_checksum AND s.profile_checksum=p.checksum
   AND (SELECT count(DISTINCT a.decided_by) FROM ml_dataset_approval a
        WHERE a.review_submission_id=s.id AND a.decision='approved' AND a.profile_checksum=p.checksum)>=2
   AND NOT EXISTS(SELECT 1 FROM ml_dataset_approval r WHERE r.review_submission_id=s.id AND r.decision IN ('rejected','revoked'))
 ) THEN RAISE EXCEPTION 'external dataset version is not approved for training' USING ERRCODE='check_violation'; END IF;
 RETURN NEW;
END $$;

GRANT SELECT,INSERT ON ml_dataset_review_submission TO aegis_app;
GRANT UPDATE(status,decided_at) ON ml_dataset_review_submission TO aegis_app;
INSERT INTO schema_migrations(version,description) VALUES('0008','V14.5 governed external dataset four-eyes approval')
 ON CONFLICT(version) DO NOTHING;
COMMIT;

