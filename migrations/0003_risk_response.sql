BEGIN;

CREATE TABLE IF NOT EXISTS risk_register_entry (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    code varchar(32) NOT NULL,
    title varchar(240) NOT NULL,
    description text,
    category varchar(32) NOT NULL CHECK (category IN (
        'cyber', 'availability', 'confidentiality', 'integrity',
        'third_party', 'compliance', 'operational'
    )),
    status varchar(32) NOT NULL DEFAULT 'identified' CHECK (status IN (
        'identified', 'assessed', 'treatment_planned', 'accepted', 'closed'
    )),
    owner_user_id uuid REFERENCES app_user(id),
    model_id uuid REFERENCES infrastructure_model(id),
    source_run_id uuid REFERENCES simulation_run(id),
    version_no integer NOT NULL DEFAULT 1 CHECK (version_no > 0),
    created_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    UNIQUE (organization_id, code)
);

CREATE TABLE IF NOT EXISTS risk_asset_link (
    risk_id uuid NOT NULL REFERENCES risk_register_entry(id) ON DELETE CASCADE,
    component_id uuid NOT NULL REFERENCES technical_component(id),
    relationship varchar(32) NOT NULL DEFAULT 'affected' CHECK (
        relationship IN ('source', 'affected', 'dependency')
    ),
    PRIMARY KEY (risk_id, component_id)
);

CREATE TABLE IF NOT EXISTS risk_assessment (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    risk_id uuid NOT NULL REFERENCES risk_register_entry(id) ON DELETE CASCADE,
    method_version varchar(64) NOT NULL,
    likelihood smallint NOT NULL CHECK (likelihood BETWEEN 1 AND 5),
    impact smallint NOT NULL CHECK (impact BETWEEN 1 AND 5),
    inherent_score smallint NOT NULL CHECK (inherent_score BETWEEN 1 AND 25),
    inherent_band varchar(16) NOT NULL CHECK (
        inherent_band IN ('low', 'medium', 'high', 'critical')
    ),
    residual_likelihood smallint CHECK (residual_likelihood BETWEEN 1 AND 5),
    residual_impact smallint CHECK (residual_impact BETWEEN 1 AND 5),
    residual_score smallint CHECK (residual_score BETWEEN 1 AND 25),
    residual_band varchar(16) CHECK (
        residual_band IN ('low', 'medium', 'high', 'critical')
    ),
    rationale text,
    checksum char(64) NOT NULL,
    assessed_by uuid NOT NULL REFERENCES app_user(id),
    assessed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    CHECK (
        (residual_likelihood IS NULL AND residual_impact IS NULL
         AND residual_score IS NULL AND residual_band IS NULL)
        OR
        (residual_likelihood IS NOT NULL AND residual_impact IS NOT NULL
         AND residual_score IS NOT NULL AND residual_band IS NOT NULL)
    )
);

CREATE TABLE IF NOT EXISTS risk_response_action (
    id uuid PRIMARY KEY,
    organization_id uuid NOT NULL REFERENCES organization(id),
    risk_id uuid NOT NULL REFERENCES risk_register_entry(id) ON DELETE CASCADE,
    action_type varchar(16) NOT NULL CHECK (
        action_type IN ('mitigate', 'transfer', 'accept', 'avoid')
    ),
    title varchar(240) NOT NULL,
    description text,
    owner_user_id uuid REFERENCES app_user(id),
    due_date date,
    status varchar(24) NOT NULL DEFAULT 'planned' CHECK (
        status IN ('planned', 'in_progress', 'completed', 'cancelled')
    ),
    evidence text,
    version_no integer NOT NULL DEFAULT 1 CHECK (version_no > 0),
    created_by uuid NOT NULL REFERENCES app_user(id),
    created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    completed_at timestamptz,
    CHECK (status <> 'completed' OR completed_at IS NOT NULL)
);

CREATE INDEX IF NOT EXISTS ix_risk_register_org_status
    ON risk_register_entry (organization_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS ix_risk_assessment_risk_time
    ON risk_assessment (risk_id, assessed_at DESC);
CREATE INDEX IF NOT EXISTS ix_risk_action_org_status_due
    ON risk_response_action (organization_id, status, due_date);

GRANT SELECT, INSERT, UPDATE ON risk_register_entry TO aegis_app;
GRANT SELECT, INSERT, DELETE ON risk_asset_link TO aegis_app;
GRANT SELECT, INSERT ON risk_assessment TO aegis_app;
GRANT SELECT, INSERT, UPDATE ON risk_response_action TO aegis_app;

COMMIT;

