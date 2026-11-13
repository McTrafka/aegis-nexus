-- V14.6a.1: re-profiling an existing external dataset asset into a new version.
-- Forward-only; 0001-0010 are not modified.
--
-- A re-profiling job reads the already quarantined bytes of an asset again (no
-- new upload) with an explicit target column and creates a NEW dataset version
-- (next version_no). The base version is never changed: an approved base stays
-- approved and immutable. The new version starts without provenance, finding
-- resolutions, review submission or approvals; nothing is copied.
--
-- Why a migration is needed: 0006 allows only ONE queued/running/completed job
-- per (asset, profiler version) (ux_ml_validation_job_effective). That rule now
-- applies to the initial validation only; re-profiling jobs are keyed by their
-- base version and target column, and at most one job per asset may be active.
BEGIN;

ALTER TABLE ml_dataset_validation_job
    ADD COLUMN based_on_version_id uuid,
    ADD CONSTRAINT ml_validation_job_based_on_fk
        FOREIGN KEY (based_on_version_id, organization_id)
        REFERENCES ml_external_dataset_version (id, organization_id),
    ADD CONSTRAINT ml_validation_job_reprofile_target_check
        CHECK (based_on_version_id IS NULL OR target_column IS NOT NULL);

-- Initial validation: unchanged semantics (idempotent per asset and profiler).
DROP INDEX ux_ml_validation_job_effective;
CREATE UNIQUE INDEX ux_ml_validation_job_initial
    ON ml_dataset_validation_job (asset_id, profiler_version)
    WHERE status IN ('queued', 'running', 'completed') AND based_on_version_id IS NULL;
-- Re-profiling: one effective job per base version, profiler and target column.
CREATE UNIQUE INDEX ux_ml_validation_job_reprofile
    ON ml_dataset_validation_job (based_on_version_id, profiler_version, target_column)
    WHERE status IN ('queued', 'running', 'completed') AND based_on_version_id IS NOT NULL;
-- Never two active jobs on the same quarantined file.
CREATE UNIQUE INDEX ux_ml_validation_job_one_active_per_asset
    ON ml_dataset_validation_job (asset_id)
    WHERE status IN ('queued', 'running');

-- A re-profiling job must reference a profiled version of the SAME asset.
CREATE OR REPLACE FUNCTION ml_validation_job_reprofile_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
    v record;
BEGIN
    IF NEW.based_on_version_id IS NULL THEN
        RETURN NEW;
    END IF;
    SELECT d.asset_id, d.organization_id, d.status::text AS status
      INTO v
      FROM ml_external_dataset_version d
     WHERE d.id = NEW.based_on_version_id;
    IF NOT FOUND OR v.organization_id <> NEW.organization_id OR v.asset_id <> NEW.asset_id THEN
        RAISE EXCEPTION 'base version does not belong to the asset' USING ERRCODE = 'foreign_key_violation';
    END IF;
    IF v.status NOT IN ('profiled', 'review_required', 'approved', 'rejected') THEN
        RAISE EXCEPTION 'base version % cannot be re-profiled', v.status USING ERRCODE = 'check_violation';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM ml_dataset_column c
                    WHERE c.dataset_version_id = NEW.based_on_version_id
                      AND NEW.target_column IN (c.source_name, c.normalized_name)) THEN
        RAISE EXCEPTION 'target column is not a profiled column of the base version' USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_ml_validation_job_reprofile ON ml_dataset_validation_job;
CREATE TRIGGER trg_ml_validation_job_reprofile
    BEFORE INSERT ON ml_dataset_validation_job
    FOR EACH ROW EXECUTE FUNCTION ml_validation_job_reprofile_guard();

INSERT INTO schema_migrations (version, description)
VALUES ('0011', 'V14.6a.1 external dataset re-profiling into a new version')
ON CONFLICT (version) DO NOTHING;

COMMIT;
