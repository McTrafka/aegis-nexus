BEGIN;

DO $$ BEGIN
    CREATE TYPE ml_dataset_mode AS ENUM ('synthetic', 'external');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE ml_asset_format AS ENUM ('csv', 'json', 'ndjson', 'parquet', 'xlsx');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE ml_ingestion_status AS ENUM (
        'uploaded', 'quarantined', 'validating', 'profiled',
        'review_required', 'approved', 'rejected', 'failed',
        'expired', 'revoked'
    );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE ml_finding_severity AS ENUM ('info', 'warning', 'critical');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE ml_approval_decision AS ENUM ('approved', 'rejected', 'revoked');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

DO $$ BEGIN
    CREATE TYPE ml_training_status AS ENUM (
        'queued', 'running', 'succeeded', 'failed', 'cancelled'
    );
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS ml_dataset_asset (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    original_filename varchar(255) NOT NULL,
    storage_key varchar(512) NOT NULL UNIQUE,
    asset_format ml_asset_format NOT NULL,
    declared_media_type varchar(128),
    detected_media_type varchar(128) NOT NULL,
    byte_size bigint NOT NULL CHECK (byte_size > 0 AND byte_size <= 1073741824),
    sha256 char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    status ml_ingestion_status NOT NULL DEFAULT 'uploaded',
    uploaded_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    scanned_at timestamptz,
    CHECK (position('/' in original_filename) = 0),
    CHECK (position(chr(92) in original_filename) = 0),
    UNIQUE (organization_id, sha256)
);

CREATE TABLE IF NOT EXISTS ml_external_dataset_version (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    asset_id uuid NOT NULL REFERENCES ml_dataset_asset(id),
    name varchar(200) NOT NULL,
    version_no integer NOT NULL CHECK (version_no > 0),
    dataset_mode ml_dataset_mode NOT NULL DEFAULT 'external'
        CHECK (dataset_mode = 'external'),
    status ml_ingestion_status NOT NULL DEFAULT 'quarantined',
    schema_version varchar(64),
    target_column varchar(255),
    row_count bigint CHECK (row_count IS NULL OR row_count > 0),
    column_count integer CHECK (column_count IS NULL OR column_count > 0),
    normalized_checksum char(64)
        CHECK (normalized_checksum IS NULL OR normalized_checksum ~ '^[0-9a-f]{64}$'),
    mapping_document jsonb NOT NULL DEFAULT '{}'::jsonb,
    created_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    approved_at timestamptz,
    UNIQUE (organization_id, name, version_no)
);

CREATE TABLE IF NOT EXISTS ml_dataset_column (
    id uuid PRIMARY KEY,
    dataset_version_id uuid NOT NULL REFERENCES ml_external_dataset_version(id) ON DELETE CASCADE,
    ordinal_no integer NOT NULL CHECK (ordinal_no >= 0),
    source_name varchar(255) NOT NULL,
    normalized_name varchar(255) NOT NULL,
    inferred_type varchar(32) NOT NULL CHECK (
        inferred_type IN ('string', 'integer', 'number', 'boolean', 'date', 'datetime')
    ),
    column_role varchar(24) NOT NULL CHECK (
        column_role IN ('feature', 'target', 'identifier', 'group', 'ignored')
    ),
    nullable boolean NOT NULL,
    sensitivity varchar(24) NOT NULL DEFAULT 'none' CHECK (
        sensitivity IN ('none', 'personal', 'secret', 'restricted')
    ),
    UNIQUE (dataset_version_id, ordinal_no),
    UNIQUE (dataset_version_id, normalized_name)
);

CREATE TABLE IF NOT EXISTS ml_dataset_profile (
    id uuid PRIMARY KEY,
    dataset_version_id uuid NOT NULL UNIQUE
        REFERENCES ml_external_dataset_version(id) ON DELETE CASCADE,
    profiler_version varchar(64) NOT NULL,
    summary jsonb NOT NULL,
    missing_cell_count bigint NOT NULL CHECK (missing_cell_count >= 0),
    duplicate_row_count bigint NOT NULL CHECK (duplicate_row_count >= 0),
    profiled_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    checksum char(64) NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$')
);

CREATE TABLE IF NOT EXISTS ml_data_finding (
    id uuid PRIMARY KEY,
    dataset_version_id uuid NOT NULL
        REFERENCES ml_external_dataset_version(id) ON DELETE CASCADE,
    finding_type varchar(32) NOT NULL CHECK (
        finding_type IN (
            'personal_data', 'secret', 'duplicate', 'missing_value',
            'schema', 'quality', 'target_leakage'
        )
    ),
    severity ml_finding_severity NOT NULL,
    column_name varchar(255),
    location_document jsonb NOT NULL DEFAULT '{}'::jsonb,
    occurrence_count bigint NOT NULL DEFAULT 1 CHECK (occurrence_count > 0),
    value_fingerprint char(64)
        CHECK (value_fingerprint IS NULL OR value_fingerprint ~ '^[0-9a-f]{64}$'),
    status varchar(24) NOT NULL DEFAULT 'open' CHECK (
        status IN ('open', 'accepted', 'resolved', 'false_positive')
    ),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (location_document ? 'raw_value' = false)
);

CREATE TABLE IF NOT EXISTS ml_dataset_provenance (
    dataset_version_id uuid PRIMARY KEY
        REFERENCES ml_external_dataset_version(id) ON DELETE CASCADE,
    source_owner varchar(255) NOT NULL,
    source_uri text,
    lawful_basis text NOT NULL,
    permitted_purpose text NOT NULL,
    license_or_terms text NOT NULL,
    contains_personal_data boolean NOT NULL,
    retention_until date,
    recorded_by uuid NOT NULL REFERENCES app_user(id),
    recorded_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TABLE IF NOT EXISTS ml_dataset_approval (
    id uuid PRIMARY KEY,
    dataset_version_id uuid NOT NULL
        REFERENCES ml_external_dataset_version(id) ON DELETE CASCADE,
    decision ml_approval_decision NOT NULL,
    submitted_by uuid NOT NULL REFERENCES app_user(id),
    decided_by uuid NOT NULL REFERENCES app_user(id),
    rationale text NOT NULL,
    profile_checksum char(64) NOT NULL CHECK (profile_checksum ~ '^[0-9a-f]{64}$'),
    decided_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (submitted_by <> decided_by)
);

CREATE TABLE IF NOT EXISTS ml_training_run (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    external_dataset_version_id uuid NOT NULL
        REFERENCES ml_external_dataset_version(id),
    status ml_training_status NOT NULL DEFAULT 'queued',
    algorithm varchar(100) NOT NULL,
    feature_schema_version varchar(64) NOT NULL,
    random_seed bigint NOT NULL,
    split_strategy varchar(64) NOT NULL,
    hyperparameters jsonb NOT NULL,
    metrics jsonb,
    artifact_checksum char(64)
        CHECK (artifact_checksum IS NULL OR artifact_checksum ~ '^[0-9a-f]{64}$'),
    created_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    started_at timestamptz,
    completed_at timestamptz,
    CHECK (status <> 'succeeded' OR (metrics IS NOT NULL AND completed_at IS NOT NULL))
);

CREATE INDEX IF NOT EXISTS ix_ml_asset_org_status_created
    ON ml_dataset_asset (organization_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ml_external_dataset_org_status
    ON ml_external_dataset_version (organization_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ml_finding_dataset_severity
    ON ml_data_finding (dataset_version_id, severity, status);
CREATE INDEX IF NOT EXISTS ix_ml_approval_dataset_time
    ON ml_dataset_approval (dataset_version_id, decided_at DESC);
CREATE INDEX IF NOT EXISTS ix_ml_training_org_status
    ON ml_training_run (organization_id, status, created_at DESC);

GRANT SELECT, INSERT ON
    ml_dataset_asset,
    ml_external_dataset_version,
    ml_dataset_column,
    ml_dataset_profile,
    ml_data_finding,
    ml_dataset_provenance,
    ml_dataset_approval,
    ml_training_run
TO aegis_app;

GRANT UPDATE (status, scanned_at) ON ml_dataset_asset TO aegis_app;
GRANT UPDATE (
    status, schema_version, target_column, row_count, column_count,
    normalized_checksum, mapping_document, approved_at
) ON ml_external_dataset_version TO aegis_app;
GRANT UPDATE (status) ON ml_data_finding TO aegis_app;
GRANT UPDATE (
    status, metrics, artifact_checksum, started_at, completed_at
) ON ml_training_run TO aegis_app;

INSERT INTO schema_migrations (version, description)
VALUES ('0005', 'V14 governed external dataset and training foundation')
ON CONFLICT (version) DO NOTHING;

COMMIT;
