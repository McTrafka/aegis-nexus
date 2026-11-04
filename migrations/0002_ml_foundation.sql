BEGIN;

DO $$ BEGIN
    CREATE TYPE ml_model_status AS ENUM ('draft', 'published', 'archived');
EXCEPTION WHEN duplicate_object THEN NULL;
END $$;

CREATE TABLE IF NOT EXISTS ml_dataset (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    name varchar(200) NOT NULL,
    version_no integer NOT NULL CHECK (version_no > 0),
    feature_schema_version varchar(64) NOT NULL,
    row_count integer NOT NULL CHECK (row_count >= 4),
    source_run_ids jsonb NOT NULL,
    dataset_document jsonb NOT NULL,
    checksum char(64) NOT NULL,
    validation_status varchar(32) NOT NULL DEFAULT 'synthetic_only'
        CHECK (validation_status = 'synthetic_only'),
    created_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (organization_id, name, version_no)
);

CREATE TABLE IF NOT EXISTS ml_model_version (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    dataset_id uuid NOT NULL REFERENCES ml_dataset(id),
    name varchar(200) NOT NULL,
    version_no integer NOT NULL CHECK (version_no > 0),
    status ml_model_status NOT NULL DEFAULT 'draft',
    algorithm varchar(100) NOT NULL,
    feature_schema_version varchar(64) NOT NULL,
    hyperparameters jsonb NOT NULL,
    metrics jsonb NOT NULL,
    model_document jsonb NOT NULL,
    checksum char(64) NOT NULL,
    validation_status varchar(32) NOT NULL DEFAULT 'synthetic_only'
        CHECK (validation_status = 'synthetic_only'),
    created_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    published_at timestamptz,
    UNIQUE (organization_id, name, version_no)
);

CREATE TABLE IF NOT EXISTS ml_prediction (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    model_id uuid NOT NULL REFERENCES ml_model_version(id),
    run_id uuid NOT NULL REFERENCES simulation_run(id),
    features jsonb NOT NULL,
    predicted_impact_score numeric(12,6) NOT NULL CHECK (
        predicted_impact_score >= 0 AND predicted_impact_score <= 100
    ),
    risk_band varchar(16) NOT NULL CHECK (risk_band IN ('low', 'medium', 'high', 'critical')),
    feature_checksum char(64) NOT NULL,
    prediction_checksum char(64) NOT NULL,
    validation_status varchar(32) NOT NULL DEFAULT 'synthetic_only'
        CHECK (validation_status = 'synthetic_only'),
    created_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (model_id, run_id)
);

CREATE INDEX IF NOT EXISTS ix_ml_dataset_org_created
    ON ml_dataset (organization_id, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ml_model_org_status
    ON ml_model_version (organization_id, status, created_at DESC);
CREATE INDEX IF NOT EXISTS ix_ml_prediction_org_created
    ON ml_prediction (organization_id, created_at DESC);

GRANT SELECT, INSERT ON ml_dataset, ml_model_version, ml_prediction TO aegis_app;
GRANT UPDATE (status, published_at) ON ml_model_version TO aegis_app;
GRANT UPDATE (prediction_checksum) ON ml_prediction TO aegis_app;

COMMIT;
