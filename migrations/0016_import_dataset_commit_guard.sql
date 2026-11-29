-- Follow-up of issue #83 (review of PR #92): protect an import created from a dataset version against
-- direct SQL. The 0015 guard re-checks the right and the data state when the import enters 'committing'.
-- A session of the application role could skip that step (valid -> committed) or change the row in other
-- ways. This migration adds a second guard for imports with a dataset source only:
--
-- * the status follows the transitions the API performs; every other transition is refused
--   (in particular valid -> committed);
-- * a committed import from a dataset version cannot be updated at all;
-- * on every update only the fields the API changes for that transition may change:
--     any transition or a same-status update  status, updated_at
--     validating -> valid | invalid           + validation_report
--     valid -> committing                     + committed_by (set once, from NULL)
--     committing -> committed                 + committed_model_id, committed_at
--   everything else (stored_object_ref, original_filename, content_sha256, size_bytes, format,
--   requested_by, the dataset source, ...) stays as it is;
-- * on every entry into 'committed' the right of committed_by (dataset_use_allowed) and the data state
--   (infrastructure_dataset_blockers) are checked again;
-- * an import with a dataset source starts as 'uploaded', never committed.
--
-- Limit: the guard checks the state and the ids stored in the row. The shared database role aegis_app
-- does not by itself prove which person acts; the user check of the API stays mandatory.
-- Imports without a dataset source are not touched. Forward-only; 0001-0015 are unchanged.
BEGIN;

CREATE FUNCTION import_job_dataset_commit_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_reason text; v_from text; v_to text; v_allowed text[] := ARRAY['status', 'updated_at'];
BEGIN
 IF TG_OP = 'INSERT' THEN
  IF NEW.source_dataset_version_id IS NULL THEN
   RETURN NEW;
  END IF;
  IF NEW.status::text <> 'uploaded' OR NEW.committed_by IS NOT NULL OR NEW.validation_report IS NOT NULL
     OR NEW.committed_model_id IS NOT NULL OR NEW.committed_at IS NOT NULL THEN
   RAISE EXCEPTION 'an import from a dataset version starts as uploaded' USING ERRCODE = 'check_violation';
  END IF;
  RETURN NEW;
 END IF;

 -- UPDATE; a change of the dataset source itself is refused by the 0015 guard
 IF OLD.source_dataset_version_id IS NULL AND NEW.source_dataset_version_id IS NULL THEN
  RETURN NEW;
 END IF;

 v_from := OLD.status::text;
 v_to := NEW.status::text;

 IF v_from = 'committed' THEN
  RAISE EXCEPTION 'a committed import from a dataset version cannot be updated' USING ERRCODE = 'check_violation';
 END IF;

 IF v_from <> v_to AND (v_from, v_to) NOT IN (
      ('uploaded', 'validating'), ('valid', 'validating'), ('invalid', 'validating'),
      ('validating', 'valid'), ('validating', 'invalid'),
      ('valid', 'committing'), ('committing', 'committed')) THEN
  RAISE EXCEPTION 'import status transition % -> % is not allowed for an import from a dataset version', v_from, v_to
   USING ERRCODE = 'check_violation';
 END IF;

 IF v_from = 'validating' AND v_to IN ('valid', 'invalid') THEN
  v_allowed := v_allowed || ARRAY['validation_report'];
 ELSIF v_from = 'valid' AND v_to = 'committing' THEN
  IF OLD.committed_by IS NOT NULL OR NEW.committed_by IS NULL THEN
   RAISE EXCEPTION 'committed_by of an import from a dataset version is set once, when committing' USING ERRCODE = 'check_violation';
  END IF;
  v_allowed := v_allowed || ARRAY['committed_by'];
 ELSIF v_from = 'committing' AND v_to = 'committed' THEN
  v_allowed := v_allowed || ARRAY['committed_model_id', 'committed_at'];
 END IF;
 IF (to_jsonb(NEW) - v_allowed) IS DISTINCT FROM (to_jsonb(OLD) - v_allowed) THEN
  RAISE EXCEPTION 'only the fields the API changes may change on % -> % of an import from a dataset version', v_from, v_to
   USING ERRCODE = 'check_violation';
 END IF;

 IF v_to = 'committed' THEN
  IF NEW.committed_by IS NULL OR NOT dataset_use_allowed(NEW.committed_by, NEW.organization_id, 'infrastructure_model') THEN
   RAISE EXCEPTION 'the account has no right to use datasets for infrastructure_model' USING ERRCODE = 'insufficient_privilege';
  END IF;
  SELECT b INTO v_reason FROM infrastructure_dataset_blockers(NEW.source_dataset_version_id, NEW.organization_id, NEW.source_sha256) b LIMIT 1;
  IF v_reason IS NOT NULL THEN
   RAISE EXCEPTION 'dataset version is not ready for infrastructure_model: %', v_reason USING ERRCODE = 'check_violation';
  END IF;
 END IF;
 RETURN NEW;
END $$;

CREATE TRIGGER trg_import_job_dataset_commit BEFORE INSERT OR UPDATE ON import_job
 FOR EACH ROW EXECUTE FUNCTION import_job_dataset_commit_guard();

REVOKE ALL ON FUNCTION import_job_dataset_commit_guard() FROM PUBLIC;

INSERT INTO schema_migrations(version, description)
 VALUES ('0016', 'Issue #83 follow-up: dataset-sourced imports re-check the right and data state on every entry into committed')
 ON CONFLICT (version) DO NOTHING;
COMMIT;
