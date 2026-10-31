BEGIN;

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0001') THEN
    RAISE EXCEPTION 'migration 0001 is required';
  END IF;
  IF EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0002') THEN
    RAISE EXCEPTION 'migration 0002 is already applied';
  END IF;
END;
$$;

CREATE TYPE run_status AS ENUM ('queued', 'running', 'completed', 'failed', 'cancel_requested', 'cancelled');
CREATE TYPE run_phase AS ENUM ('queued', 'cascade', 'monte_carlo', 'recovery', 'finalizing', 'terminal');
CREATE TYPE publication_status AS ENUM ('not_approved', 'approved', 'revoked');
CREATE TYPE validation_status AS ENUM ('unvalidated', 'synthetic_only', 'reviewed', 'validated', 'rejected');
CREATE TYPE component_state AS ENUM ('operational', 'degraded', 'failed', 'recovering', 'recovered');

CREATE TABLE scenario (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organization(id),
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  description text CHECK (description IS NULL OR char_length(description) <= 2000),
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (organization_id, name),
  UNIQUE (id, organization_id),
  FOREIGN KEY (created_by, organization_id) REFERENCES app_user(id, organization_id)
);

CREATE TABLE scenario_version (
  id uuid PRIMARY KEY,
  scenario_id uuid NOT NULL,
  organization_id uuid NOT NULL,
  model_id uuid NOT NULL,
  version_no integer NOT NULL CHECK (version_no > 0),
  status model_status NOT NULL DEFAULT 'draft',
  validation_status validation_status NOT NULL DEFAULT 'unvalidated',
  checksum text CHECK (checksum IS NULL OR char_length(checksum) >= 32),
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  published_at timestamptz,
  archived_at timestamptz,
  UNIQUE (scenario_id, version_no),
  UNIQUE (id, model_id),
  UNIQUE (id, organization_id),
  FOREIGN KEY (scenario_id, organization_id) REFERENCES scenario(id, organization_id),
  FOREIGN KEY (model_id, organization_id) REFERENCES infrastructure_model(id, organization_id),
  FOREIGN KEY (created_by, organization_id) REFERENCES app_user(id, organization_id),
  CHECK ((status <> 'published') OR (checksum IS NOT NULL AND published_at IS NOT NULL)),
  CHECK ((status <> 'archived') OR archived_at IS NOT NULL)
);

CREATE TABLE scenario_seed (
  scenario_version_id uuid NOT NULL,
  model_id uuid NOT NULL,
  component_id uuid NOT NULL,
  initial_state component_state NOT NULL,
  start_step integer NOT NULL CHECK (start_step BETWEEN 0 AND 100),
  initial_failure_probability numeric CHECK (initial_failure_probability BETWEEN 0 AND 1),
  PRIMARY KEY (scenario_version_id, component_id, start_step),
  FOREIGN KEY (scenario_version_id, model_id) REFERENCES scenario_version(id, model_id),
  FOREIGN KEY (component_id, model_id) REFERENCES technical_component(id, model_id),
  CHECK (initial_state IN ('operational', 'degraded', 'failed'))
);

CREATE TABLE scenario_recovery (
  scenario_version_id uuid NOT NULL,
  model_id uuid NOT NULL,
  component_id uuid NOT NULL,
  recovery_start_delay_steps integer NOT NULL CHECK (recovery_start_delay_steps BETWEEN 0 AND 100),
  recovery_time_steps integer NOT NULL CHECK (recovery_time_steps BETWEEN 0 AND 100),
  PRIMARY KEY (scenario_version_id, component_id),
  FOREIGN KEY (scenario_version_id, model_id) REFERENCES scenario_version(id, model_id),
  FOREIGN KEY (component_id, model_id) REFERENCES technical_component(id, model_id)
);

CREATE TABLE common_cause_event (
  id uuid PRIMARY KEY,
  scenario_version_id uuid NOT NULL,
  model_id uuid NOT NULL,
  external_key text NOT NULL CHECK (external_key ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'),
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  start_step integer NOT NULL CHECK (start_step BETWEEN 0 AND 100),
  conditional_probability numeric CHECK (conditional_probability BETWEEN 0 AND 1),
  shock_strength numeric NOT NULL CHECK (shock_strength BETWEEN 0 AND 1),
  UNIQUE (scenario_version_id, external_key),
  UNIQUE (id, model_id),
  FOREIGN KEY (scenario_version_id, model_id) REFERENCES scenario_version(id, model_id)
);

CREATE TABLE common_cause_target (
  common_cause_event_id uuid NOT NULL,
  component_id uuid NOT NULL,
  model_id uuid NOT NULL,
  PRIMARY KEY (common_cause_event_id, component_id),
  FOREIGN KEY (common_cause_event_id, model_id) REFERENCES common_cause_event(id, model_id),
  FOREIGN KEY (component_id, model_id) REFERENCES technical_component(id, model_id)
);

CREATE TABLE simulation_parameter_set (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL,
  model_id uuid NOT NULL,
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  version_no integer NOT NULL CHECK (version_no > 0),
  mode text NOT NULL CHECK (mode IN ('deterministic', 'probabilistic', 'monte_carlo')),
  max_steps integer NOT NULL DEFAULT 100 CHECK (max_steps BETWEEN 1 AND 100),
  step_duration_minutes numeric NOT NULL DEFAULT 1 CHECK (step_duration_minutes > 0),
  monte_carlo_iterations integer CHECK (monte_carlo_iterations BETWEEN 1 AND 5000),
  parameters jsonb NOT NULL DEFAULT '{}'::jsonb,
  checksum text CHECK (checksum IS NULL OR char_length(checksum) >= 32),
  status model_status NOT NULL DEFAULT 'draft',
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  published_at timestamptz,
  archived_at timestamptz,
  UNIQUE (organization_id, model_id, name, version_no),
  UNIQUE (id, model_id),
  UNIQUE (id, organization_id),
  FOREIGN KEY (model_id, organization_id) REFERENCES infrastructure_model(id, organization_id),
  FOREIGN KEY (created_by, organization_id) REFERENCES app_user(id, organization_id),
  CHECK ((mode = 'monte_carlo' AND monte_carlo_iterations IS NOT NULL) OR (mode <> 'monte_carlo')),
  CHECK ((status <> 'published') OR (checksum IS NOT NULL AND published_at IS NOT NULL)),
  CHECK ((status <> 'archived') OR archived_at IS NOT NULL)
);

CREATE TABLE parameter_provenance (
  id uuid PRIMARY KEY,
  parameter_set_id uuid NOT NULL,
  model_id uuid NOT NULL,
  field_name text,
  provenance_id uuid NOT NULL,
  FOREIGN KEY (parameter_set_id, model_id) REFERENCES simulation_parameter_set(id, model_id),
  FOREIGN KEY (provenance_id, model_id) REFERENCES data_provenance(id, model_id)
);

CREATE UNIQUE INDEX parameter_provenance_record_uq
  ON parameter_provenance (parameter_set_id, provenance_id)
  WHERE field_name IS NULL;

CREATE UNIQUE INDEX parameter_provenance_field_uq
  ON parameter_provenance (parameter_set_id, provenance_id, field_name)
  WHERE field_name IS NOT NULL;

CREATE TABLE protective_control (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organization(id),
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  control_type text NOT NULL CHECK (char_length(control_type) BETWEEN 1 AND 100),
  version_no integer NOT NULL CHECK (version_no > 0),
  status model_status NOT NULL DEFAULT 'draft',
  description text CHECK (description IS NULL OR char_length(description) <= 2000),
  checksum text CHECK (checksum IS NULL OR char_length(checksum) >= 32),
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  published_at timestamptz,
  archived_at timestamptz,
  UNIQUE (organization_id, name, version_no),
  UNIQUE (id, organization_id),
  FOREIGN KEY (created_by, organization_id) REFERENCES app_user(id, organization_id),
  CHECK ((status <> 'published') OR (checksum IS NOT NULL AND published_at IS NOT NULL)),
  CHECK ((status <> 'archived') OR archived_at IS NOT NULL)
);

CREATE TABLE control_target (
  id uuid PRIMARY KEY,
  model_id uuid NOT NULL REFERENCES infrastructure_model(id),
  component_id uuid,
  dependency_id uuid,
  redundancy_group_id uuid,
  UNIQUE (id, model_id),
  FOREIGN KEY (component_id, model_id) REFERENCES technical_component(id, model_id),
  FOREIGN KEY (dependency_id, model_id) REFERENCES dependency(id, model_id),
  FOREIGN KEY (redundancy_group_id, model_id) REFERENCES redundancy_group(id, model_id),
  CHECK (
    ((component_id IS NOT NULL)::integer
     + (dependency_id IS NOT NULL)::integer
     + (redundancy_group_id IS NOT NULL)::integer) = 1
  )
);

CREATE TABLE control_set (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL,
  model_id uuid NOT NULL,
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  version_no integer NOT NULL CHECK (version_no > 0),
  status model_status NOT NULL DEFAULT 'draft',
  checksum text CHECK (checksum IS NULL OR char_length(checksum) >= 32),
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  published_at timestamptz,
  archived_at timestamptz,
  UNIQUE (organization_id, name, version_no),
  UNIQUE (id, model_id),
  UNIQUE (id, organization_id),
  FOREIGN KEY (model_id, organization_id) REFERENCES infrastructure_model(id, organization_id),
  FOREIGN KEY (created_by, organization_id) REFERENCES app_user(id, organization_id),
  CHECK ((status <> 'published') OR (checksum IS NOT NULL AND published_at IS NOT NULL)),
  CHECK ((status <> 'archived') OR archived_at IS NOT NULL)
);

CREATE TABLE control_set_item (
  id uuid PRIMARY KEY,
  control_set_id uuid NOT NULL,
  protective_control_id uuid NOT NULL,
  control_target_id uuid NOT NULL,
  organization_id uuid NOT NULL,
  model_id uuid NOT NULL,
  parameter_name text NOT NULL CHECK (char_length(parameter_name) BETWEEN 1 AND 128),
  override_value jsonb NOT NULL,
  UNIQUE (control_set_id, protective_control_id, control_target_id, parameter_name),
  FOREIGN KEY (control_set_id, model_id) REFERENCES control_set(id, model_id),
  FOREIGN KEY (control_set_id, organization_id) REFERENCES control_set(id, organization_id),
  FOREIGN KEY (protective_control_id, organization_id) REFERENCES protective_control(id, organization_id),
  FOREIGN KEY (control_target_id, model_id) REFERENCES control_target(id, model_id)
);

CREATE TABLE simulation_run (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL,
  model_id uuid NOT NULL,
  model_version integer NOT NULL CHECK (model_version > 0),
  scenario_version_id uuid NOT NULL,
  parameter_set_version_id uuid NOT NULL,
  control_set_id uuid,
  created_by uuid NOT NULL,
  status run_status NOT NULL DEFAULT 'queued',
  phase run_phase NOT NULL DEFAULT 'queued',
  progress_percent integer NOT NULL DEFAULT 0 CHECK (progress_percent BETWEEN 0 AND 100),
  current_step integer CHECK (current_step BETWEEN 0 AND 100),
  iterations_completed integer CHECK (iterations_completed BETWEEN 0 AND 5000),
  iteration_count integer CHECK (iteration_count BETWEEN 1 AND 5000),
  simulator_version text NOT NULL CHECK (char_length(simulator_version) BETWEEN 1 AND 100),
  impact_method_version text NOT NULL CHECK (impact_method_version = 'IMPACT-1.0'),
  master_seed numeric(20, 0) NOT NULL CHECK (master_seed BETWEEN 0 AND 18446744073709551615),
  input_fingerprint text NOT NULL CHECK (char_length(input_fingerprint) >= 32),
  input_snapshot jsonb NOT NULL,
  validation_status validation_status NOT NULL DEFAULT 'synthetic_only',
  error jsonb,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  started_at timestamptz,
  finished_at timestamptz,
  cancel_requested_at timestamptz,
  UNIQUE (id, model_id),
  UNIQUE (id, organization_id),
  FOREIGN KEY (model_id, organization_id) REFERENCES infrastructure_model(id, organization_id),
  FOREIGN KEY (scenario_version_id, model_id) REFERENCES scenario_version(id, model_id),
  FOREIGN KEY (parameter_set_version_id, model_id) REFERENCES simulation_parameter_set(id, model_id),
  FOREIGN KEY (control_set_id, model_id) REFERENCES control_set(id, model_id),
  FOREIGN KEY (created_by, organization_id) REFERENCES app_user(id, organization_id),
  CHECK ((status <> 'completed') OR (progress_percent = 100 AND finished_at IS NOT NULL)),
  CHECK ((status NOT IN ('failed', 'cancelled')) OR finished_at IS NOT NULL),
  CHECK ((status <> 'cancel_requested') OR cancel_requested_at IS NOT NULL),
  CHECK ((iterations_completed IS NULL) OR (iteration_count IS NOT NULL AND iterations_completed <= iteration_count))
);

CREATE INDEX simulation_run_status_created_idx ON simulation_run (status, created_at);
CREATE INDEX simulation_run_org_created_idx ON simulation_run (organization_id, created_at DESC);

CREATE TABLE cascade_trace_event (
  run_id uuid NOT NULL,
  sequence_no bigint NOT NULL CHECK (sequence_no >= 0),
  model_id uuid NOT NULL,
  phase text NOT NULL CHECK (phase IN ('cascade', 'recovery')),
  step integer NOT NULL CHECK (step BETWEEN 0 AND 100),
  component_id uuid NOT NULL,
  from_state component_state NOT NULL,
  to_state component_state NOT NULL,
  cause text NOT NULL CHECK (char_length(cause) BETWEEN 1 AND 500),
  provider_id uuid,
  details jsonb NOT NULL DEFAULT '{}'::jsonb,
  PRIMARY KEY (run_id, sequence_no),
  FOREIGN KEY (run_id, model_id) REFERENCES simulation_run(id, model_id),
  FOREIGN KEY (component_id, model_id) REFERENCES technical_component(id, model_id),
  FOREIGN KEY (provider_id, model_id) REFERENCES technical_component(id, model_id)
);

CREATE INDEX cascade_trace_run_step_idx ON cascade_trace_event (run_id, phase, step, sequence_no);

CREATE TABLE component_result (
  run_id uuid NOT NULL,
  model_id uuid NOT NULL,
  component_id uuid NOT NULL,
  final_state component_state NOT NULL,
  failure_frequency numeric NOT NULL CHECK (failure_frequency BETWEEN 0 AND 1),
  first_impact_step integer CHECK (first_impact_step BETWEEN 0 AND 100),
  first_recovery_step integer CHECK (first_recovery_step BETWEEN 0 AND 100),
  recovered_step integer CHECK (recovered_step BETWEEN 0 AND 100),
  contribution numeric CHECK (contribution >= 0),
  PRIMARY KEY (run_id, component_id),
  FOREIGN KEY (run_id, model_id) REFERENCES simulation_run(id, model_id),
  FOREIGN KEY (component_id, model_id) REFERENCES technical_component(id, model_id)
);

CREATE TABLE service_result (
  run_id uuid NOT NULL,
  model_id uuid NOT NULL,
  service_id uuid NOT NULL,
  availability numeric NOT NULL CHECK (availability BETWEEN 0 AND 1),
  simulated_recovery_minutes integer CHECK (simulated_recovery_minutes >= 0),
  simulated_data_loss_minutes integer CHECK (simulated_data_loss_minutes >= 0),
  first_recovery_step integer CHECK (first_recovery_step BETWEEN 0 AND 100),
  rto_target_minutes integer CHECK (rto_target_minutes BETWEEN 0 AND 525600),
  rpo_target_minutes integer CHECK (rpo_target_minutes BETWEEN 0 AND 525600),
  service_impact numeric NOT NULL CHECK (service_impact BETWEEN 0 AND 1),
  PRIMARY KEY (run_id, service_id),
  FOREIGN KEY (run_id, model_id) REFERENCES simulation_run(id, model_id),
  FOREIGN KEY (service_id, model_id) REFERENCES business_service(id, model_id)
);

CREATE TABLE simulation_result (
  run_id uuid PRIMARY KEY REFERENCES simulation_run(id),
  schema_version text NOT NULL CHECK (schema_version = '1.1'),
  impact_method_version text NOT NULL CHECK (impact_method_version = 'IMPACT-1.0'),
  validation_status validation_status NOT NULL DEFAULT 'synthetic_only',
  impact_score numeric NOT NULL CHECK (impact_score BETWEEN 0 AND 100),
  aggregates jsonb,
  quantiles jsonb,
  confidence_intervals jsonb,
  warnings jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(warnings) = 'array'),
  assumptions jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(assumptions) = 'array'),
  parameter_provenance_snapshot jsonb NOT NULL DEFAULT '[]'::jsonb
    CHECK (jsonb_typeof(parameter_provenance_snapshot) = 'array'),
  result_document jsonb NOT NULL CHECK (jsonb_typeof(result_document) = 'object'),
  result_checksum text NOT NULL CHECK (result_checksum ~ '^[0-9a-f]{64}$'),
  trace_checksum text CHECK (trace_checksum IS NULL OR trace_checksum ~ '^[0-9a-f]{64}$'),
  trace_event_count bigint NOT NULL DEFAULT 0 CHECK (trace_event_count >= 0),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (result_checksum)
);

CREATE TABLE result_publication (
  run_id uuid PRIMARY KEY REFERENCES simulation_run(id),
  publication_status publication_status NOT NULL DEFAULT 'not_approved',
  approved_by_user_id uuid REFERENCES app_user(id),
  approved_at timestamptz,
  revoked_at timestamptz,
  decision_note text CHECK (decision_note IS NULL OR char_length(decision_note) <= 2000),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (
    (publication_status = 'not_approved' AND approved_by_user_id IS NULL AND approved_at IS NULL AND revoked_at IS NULL)
    OR (publication_status = 'approved' AND approved_by_user_id IS NOT NULL AND approved_at IS NOT NULL AND revoked_at IS NULL)
    OR (publication_status = 'revoked' AND approved_by_user_id IS NOT NULL AND approved_at IS NOT NULL AND revoked_at IS NOT NULL)
  )
);

CREATE FUNCTION protect_published_version() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status = 'published' THEN
      RAISE EXCEPTION 'published row in % is immutable', TG_TABLE_NAME USING ERRCODE = '55000';
    END IF;
    RETURN OLD;
  END IF;

  IF OLD.status = 'published' THEN
    IF NEW.status = 'archived'
       AND (to_jsonb(NEW) - ARRAY['status', 'updated_at', 'archived_at'])
           = (to_jsonb(OLD) - ARRAY['status', 'updated_at', 'archived_at']) THEN
      RETURN NEW;
    END IF;
    RAISE EXCEPTION 'published row in % is immutable', TG_TABLE_NAME USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END;
$$;

CREATE FUNCTION require_mutable_scenario() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  version_id uuid;
  version_status model_status;
BEGIN
  version_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.scenario_version_id ELSE NEW.scenario_version_id END;
  IF TG_OP = 'UPDATE' AND OLD.scenario_version_id <> NEW.scenario_version_id THEN
    RAISE EXCEPTION 'moving scenario content between versions is forbidden' USING ERRCODE = '55000';
  END IF;
  SELECT status INTO version_status FROM scenario_version WHERE id = version_id FOR UPDATE;
  IF version_status NOT IN ('draft', 'validating') THEN
    RAISE EXCEPTION 'scenario version % is immutable in status %', version_id, version_status USING ERRCODE = '55000';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$;

CREATE FUNCTION require_mutable_common_cause_target() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  event_id uuid;
  version_status model_status;
BEGIN
  event_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.common_cause_event_id ELSE NEW.common_cause_event_id END;
  IF TG_OP = 'UPDATE' AND OLD.common_cause_event_id <> NEW.common_cause_event_id THEN
    RAISE EXCEPTION 'moving a common-cause target between events is forbidden' USING ERRCODE = '55000';
  END IF;
  SELECT sv.status INTO version_status
  FROM common_cause_event cce
  JOIN scenario_version sv ON sv.id = cce.scenario_version_id
  WHERE cce.id = event_id
  FOR UPDATE OF sv;
  IF version_status IS NULL THEN
    RAISE EXCEPTION 'common-cause event % does not exist', event_id USING ERRCODE = '23503';
  END IF;
  IF version_status NOT IN ('draft', 'validating') THEN
    RAISE EXCEPTION 'common-cause targets are immutable for scenario status %', version_status USING ERRCODE = '55000';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$;

CREATE FUNCTION protect_control_target_references() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  target_id uuid;
BEGIN
  target_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.id ELSE NEW.id END;
  IF TG_OP = 'UPDATE' AND OLD.id <> NEW.id THEN
    RAISE EXCEPTION 'changing a control target identifier is forbidden' USING ERRCODE = '55000';
  END IF;
  IF EXISTS (
    SELECT 1
    FROM control_set_item csi
    JOIN control_set cs ON cs.id = csi.control_set_id
    WHERE csi.control_target_id = target_id
      AND cs.status NOT IN ('draft', 'validating')
  ) THEN
    RAISE EXCEPTION 'control target % is referenced by an immutable control set', target_id USING ERRCODE = '55000';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$;

CREATE FUNCTION require_mutable_parameter_set() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  set_id uuid;
  set_status model_status;
BEGIN
  set_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.parameter_set_id ELSE NEW.parameter_set_id END;
  SELECT status INTO set_status FROM simulation_parameter_set WHERE id = set_id FOR UPDATE;
  IF set_status NOT IN ('draft', 'validating') THEN
    RAISE EXCEPTION 'parameter set % is immutable in status %', set_id, set_status USING ERRCODE = '55000';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$;

CREATE FUNCTION require_mutable_control_set() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  set_id uuid;
  set_status model_status;
BEGIN
  set_id := CASE WHEN TG_OP = 'DELETE' THEN OLD.control_set_id ELSE NEW.control_set_id END;
  SELECT status INTO set_status FROM control_set WHERE id = set_id FOR UPDATE;
  IF set_status NOT IN ('draft', 'validating') THEN
    RAISE EXCEPTION 'control set % is immutable in status %', set_id, set_status USING ERRCODE = '55000';
  END IF;
  RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END;
$$;

CREATE FUNCTION validate_run_transition() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF NEW.progress_percent < OLD.progress_percent THEN
    RAISE EXCEPTION 'run progress cannot decrease' USING ERRCODE = '55000';
  END IF;

  IF NEW.status <> OLD.status AND NOT (
       (OLD.status = 'queued' AND NEW.status IN ('running', 'cancel_requested', 'failed', 'cancelled'))
    OR (OLD.status = 'running' AND NEW.status IN ('completed', 'cancel_requested', 'failed', 'cancelled'))
    OR (OLD.status = 'cancel_requested' AND NEW.status IN ('completed', 'failed', 'cancelled'))
  ) THEN
    RAISE EXCEPTION 'invalid run transition % -> %', OLD.status, NEW.status USING ERRCODE = '55000';
  END IF;

  NEW.updated_at := clock_timestamp();
  RETURN NEW;
END;
$$;

CREATE FUNCTION validate_simulation_run_input() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  model_state model_status;
  scenario_state model_status;
  scenario_validation validation_status;
  parameter_state model_status;
  control_state model_status;
BEGIN
  SELECT status INTO model_state FROM infrastructure_model WHERE id = NEW.model_id;
  SELECT status, validation_status INTO scenario_state, scenario_validation
  FROM scenario_version WHERE id = NEW.scenario_version_id;
  SELECT status INTO parameter_state
  FROM simulation_parameter_set WHERE id = NEW.parameter_set_version_id;

  IF model_state <> 'published' THEN
    RAISE EXCEPTION 'simulation requires a published infrastructure model' USING ERRCODE = '55000';
  END IF;
  IF scenario_state <> 'published' OR scenario_validation IN ('unvalidated', 'rejected') THEN
    RAISE EXCEPTION 'simulation requires a published and accepted scenario version' USING ERRCODE = '55000';
  END IF;
  IF parameter_state <> 'published' THEN
    RAISE EXCEPTION 'simulation requires a published parameter set' USING ERRCODE = '55000';
  END IF;
  IF NEW.control_set_id IS NOT NULL THEN
    SELECT status INTO control_state FROM control_set WHERE id = NEW.control_set_id;
    IF control_state <> 'published' THEN
      RAISE EXCEPTION 'treated simulation requires a published control set' USING ERRCODE = '55000';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;

CREATE FUNCTION validate_result_publication() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  current_run_status run_status;
  is_admin boolean;
  result_exists boolean;
BEGIN
  NEW.updated_at := clock_timestamp();
  IF NEW.publication_status IN ('approved', 'revoked') THEN
    SELECT status INTO current_run_status FROM simulation_run WHERE id = NEW.run_id;
    IF current_run_status <> 'completed' THEN
      RAISE EXCEPTION 'only a completed run can be approved or revoked' USING ERRCODE = '55000';
    END IF;

    SELECT EXISTS (SELECT 1 FROM simulation_result WHERE run_id = NEW.run_id)
      INTO result_exists;
    IF NOT result_exists THEN
      RAISE EXCEPTION 'a stored simulation result is required for publication' USING ERRCODE = '55000';
    END IF;

    SELECT EXISTS (
      SELECT 1
      FROM user_role ur
      JOIN app_user au ON au.id = ur.user_id
      JOIN simulation_run sr ON sr.id = NEW.run_id
      WHERE ur.user_id = NEW.approved_by_user_id
        AND ur.role = 'Admin'
        AND au.organization_id = sr.organization_id
        AND au.status = 'active'
    ) INTO is_admin;
    IF NOT is_admin THEN
      RAISE EXCEPTION 'result publication requires Admin role' USING ERRCODE = '42501';
    END IF;
  END IF;
  RETURN NEW;
END;
$$;

CREATE TRIGGER scenario_set_updated_at
BEFORE UPDATE ON scenario FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER scenario_version_set_updated_at
BEFORE UPDATE ON scenario_version FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER scenario_version_protect_published
BEFORE UPDATE OR DELETE ON scenario_version FOR EACH ROW EXECUTE FUNCTION protect_published_version();

CREATE TRIGGER simulation_parameter_set_set_updated_at
BEFORE UPDATE ON simulation_parameter_set FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER simulation_parameter_set_protect_published
BEFORE UPDATE OR DELETE ON simulation_parameter_set FOR EACH ROW EXECUTE FUNCTION protect_published_version();

CREATE TRIGGER protective_control_set_updated_at
BEFORE UPDATE ON protective_control FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER protective_control_protect_published
BEFORE UPDATE OR DELETE ON protective_control FOR EACH ROW EXECUTE FUNCTION protect_published_version();

CREATE TRIGGER control_set_set_updated_at
BEFORE UPDATE ON control_set FOR EACH ROW EXECUTE FUNCTION set_updated_at();
CREATE TRIGGER control_set_protect_published
BEFORE UPDATE OR DELETE ON control_set FOR EACH ROW EXECUTE FUNCTION protect_published_version();

CREATE TRIGGER scenario_seed_require_mutable
BEFORE INSERT OR UPDATE OR DELETE ON scenario_seed FOR EACH ROW EXECUTE FUNCTION require_mutable_scenario();
CREATE TRIGGER scenario_recovery_require_mutable
BEFORE INSERT OR UPDATE OR DELETE ON scenario_recovery FOR EACH ROW EXECUTE FUNCTION require_mutable_scenario();
CREATE TRIGGER common_cause_event_require_mutable
BEFORE INSERT OR UPDATE OR DELETE ON common_cause_event FOR EACH ROW EXECUTE FUNCTION require_mutable_scenario();
CREATE TRIGGER common_cause_target_require_mutable
BEFORE INSERT OR UPDATE OR DELETE ON common_cause_target FOR EACH ROW EXECUTE FUNCTION require_mutable_common_cause_target();

CREATE TRIGGER parameter_provenance_require_mutable
BEFORE INSERT OR UPDATE OR DELETE ON parameter_provenance FOR EACH ROW EXECUTE FUNCTION require_mutable_parameter_set();

CREATE TRIGGER control_set_item_require_mutable
BEFORE INSERT OR UPDATE OR DELETE ON control_set_item FOR EACH ROW EXECUTE FUNCTION require_mutable_control_set();
CREATE TRIGGER control_target_protect_references
BEFORE UPDATE OR DELETE ON control_target FOR EACH ROW EXECUTE FUNCTION protect_control_target_references();

CREATE TRIGGER simulation_run_validate_transition
BEFORE UPDATE ON simulation_run FOR EACH ROW EXECUTE FUNCTION validate_run_transition();
CREATE TRIGGER simulation_run_validate_input
BEFORE INSERT ON simulation_run FOR EACH ROW EXECUTE FUNCTION validate_simulation_run_input();

CREATE TRIGGER result_publication_validate
BEFORE INSERT OR UPDATE ON result_publication FOR EACH ROW EXECUTE FUNCTION validate_result_publication();

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO aegis_app;
REVOKE ALL ON schema_migrations FROM aegis_app;

INSERT INTO schema_migrations (version, description)
VALUES ('0002', 'AEGIS NEXUS R05 scenarios controls simulation and results');

COMMIT;
