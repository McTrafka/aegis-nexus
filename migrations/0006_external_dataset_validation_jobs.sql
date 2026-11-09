-- V14.3.2: validation jobs and governed state transitions for external datasets.
-- Forward-only. Does not modify 0005 objects except by adding constraints,
-- an index and triggers.
BEGIN;

CREATE UNIQUE INDEX IF NOT EXISTS ux_ml_dataset_asset_id_org
    ON ml_dataset_asset (id, organization_id);

CREATE TABLE IF NOT EXISTS ml_dataset_validation_job (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    asset_id uuid NOT NULL,
    dataset_name varchar(200) NOT NULL CHECK (char_length(btrim(dataset_name)) > 0),
    status varchar(16) NOT NULL DEFAULT 'queued'
        CHECK (status IN ('queued', 'running', 'completed', 'error')),
    profiler_version varchar(64) NOT NULL,
    max_rows integer NOT NULL CHECK (max_rows > 0),
    asset_status_before ml_ingestion_status NOT NULL,
    dataset_version_id uuid REFERENCES ml_external_dataset_version(id),
    outcome varchar(24)
        CHECK (outcome IS NULL OR outcome IN ('profiled', 'review_required', 'failed')),
    failure_code varchar(64),
    requested_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    completed_at timestamptz,
    FOREIGN KEY (asset_id, organization_id)
        REFERENCES ml_dataset_asset (id, organization_id),
    CHECK (
        status <> 'completed'
        OR (outcome IS NOT NULL AND dataset_version_id IS NOT NULL AND completed_at IS NOT NULL)
    ),
    CHECK (status <> 'error' OR (failure_code IS NOT NULL AND completed_at IS NOT NULL)),
    CHECK (status NOT IN ('queued', 'running') OR completed_at IS NULL)
);

-- At most one queued, running or completed job per asset and profiler version:
-- repeated requests are idempotent and concurrent requests cannot both run.
CREATE UNIQUE INDEX IF NOT EXISTS ux_ml_validation_job_effective
    ON ml_dataset_validation_job (asset_id, profiler_version)
    WHERE status IN ('queued', 'running', 'completed');
CREATE INDEX IF NOT EXISTS ix_ml_validation_job_asset_created
    ON ml_dataset_validation_job (asset_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ml_validation_job_active
    ON ml_dataset_validation_job (status, created_at)
    WHERE status IN ('queued', 'running');

-- Asset lifecycle. Approval, rejection, expiry and revocation are not reachable
-- until a governance migration replaces this function.
CREATE OR REPLACE FUNCTION ml_dataset_asset_transition_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status = OLD.status THEN
        RETURN NEW;
    END IF;
    IF (OLD.status, NEW.status) IN (
        ('uploaded'::ml_ingestion_status, 'quarantined'::ml_ingestion_status),
        ('quarantined', 'validating'),
        ('profiled', 'validating'),
        ('review_required', 'validating'),
        ('failed', 'validating'),
        ('validating', 'profiled'),
        ('validating', 'review_required'),
        ('validating', 'failed'),
        ('validating', 'quarantined')
    ) THEN
        RETURN NEW;
    END IF;
    RAISE EXCEPTION 'ml_dataset_asset transition % -> % is not allowed', OLD.status, NEW.status
        USING ERRCODE = 'check_violation';
END;
$$;

DROP TRIGGER IF EXISTS trg_ml_dataset_asset_transition ON ml_dataset_asset;
CREATE TRIGGER trg_ml_dataset_asset_transition
    BEFORE UPDATE OF status ON ml_dataset_asset
    FOR EACH ROW EXECUTE FUNCTION ml_dataset_asset_transition_guard();

-- No dataset version can be approved before the approval workflow exists.
CREATE OR REPLACE FUNCTION ml_external_dataset_version_approval_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.status IN ('approved', 'rejected', 'revoked', 'expired')
       OR NEW.approved_at IS NOT NULL THEN
        RAISE EXCEPTION 'external dataset approval workflow is not enabled'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_ml_external_dataset_version_approval ON ml_external_dataset_version;
CREATE TRIGGER trg_ml_external_dataset_version_approval
    BEFORE INSERT OR UPDATE ON ml_external_dataset_version
    FOR EACH ROW EXECUTE FUNCTION ml_external_dataset_version_approval_guard();

-- Training on an external dataset requires an approved version bound to an
-- approval of the same profile checksum. With the guard above this is
-- currently unreachable.
CREATE OR REPLACE FUNCTION ml_training_run_eligibility_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM ml_external_dataset_version v
        JOIN ml_dataset_approval a ON a.dataset_version_id = v.id
        WHERE v.id = NEW.external_dataset_version_id
          AND v.organization_id = NEW.organization_id
          AND v.status = 'approved'
          AND a.decision = 'approved'
          AND a.profile_checksum = v.normalized_checksum
          AND NOT EXISTS (
              SELECT 1 FROM ml_dataset_approval later
              WHERE later.dataset_version_id = v.id
                AND later.decided_at > a.decided_at
                AND later.decision <> 'approved'
          )
    ) THEN
        RAISE EXCEPTION 'external dataset version is not approved for training'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_ml_training_run_eligibility ON ml_training_run;
CREATE TRIGGER trg_ml_training_run_eligibility
    BEFORE INSERT ON ml_training_run
    FOR EACH ROW EXECUTE FUNCTION ml_training_run_eligibility_guard();

-- Findings may only carry an error code and a sanitized detail.
ALTER TABLE ml_data_finding DROP CONSTRAINT IF EXISTS ml_data_finding_location_keys;
ALTER TABLE ml_data_finding ADD CONSTRAINT ml_data_finding_location_keys
    CHECK ((location_document - 'code' - 'detail') = '{}'::jsonb);

GRANT SELECT, INSERT ON ml_dataset_validation_job TO aegis_app;
GRANT UPDATE (
    status, dataset_version_id, outcome, failure_code, started_at, completed_at
) ON ml_dataset_validation_job TO aegis_app;

INSERT INTO schema_migrations (version, description)
VALUES ('0006', 'V14.3.2 external dataset validation jobs and state guards')
ON CONFLICT (version) DO NOTHING;

COMMIT;
