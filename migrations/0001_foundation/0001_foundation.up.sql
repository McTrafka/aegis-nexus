BEGIN;

CREATE TABLE schema_migrations (
  version text PRIMARY KEY,
  description text NOT NULL,
  applied_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE TYPE model_status AS ENUM ('draft', 'validating', 'published', 'archived');
CREATE TYPE verification_status AS ENUM ('unverified', 'reviewed', 'approved', 'rejected');
CREATE TYPE source_type AS ENUM ('manual', 'csv', 'json', 'synthetic', 'document', 'derived');
CREATE TYPE app_role AS ENUM ('Admin', 'Modeler', 'Analyst', 'Viewer');
CREATE TYPE import_status AS ENUM ('uploaded', 'validating', 'valid', 'invalid', 'committing', 'committed', 'failed');

CREATE TABLE organization (
  id uuid PRIMARY KEY,
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  organization_type text NOT NULL CHECK (char_length(organization_type) BETWEEN 1 AND 100),
  timezone text NOT NULL CHECK (char_length(timezone) BETWEEN 1 AND 100),
  status text NOT NULL CHECK (status IN ('active', 'inactive')),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE UNIQUE INDEX organization_single_active_uq
  ON organization ((status))
  WHERE status = 'active';

CREATE TABLE app_user (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organization(id),
  username text NOT NULL CHECK (char_length(username) BETWEEN 1 AND 128),
  password_hash text NOT NULL CHECK (char_length(password_hash) BETWEEN 20 AND 1024),
  status text NOT NULL CHECK (status IN ('active', 'disabled', 'locked')),
  failed_login_count integer NOT NULL DEFAULT 0 CHECK (failed_login_count >= 0),
  locked_until timestamptz,
  last_login_at timestamptz,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (organization_id, username),
  UNIQUE (id, organization_id)
);

CREATE TABLE user_role (
  user_id uuid NOT NULL REFERENCES app_user(id),
  role app_role NOT NULL,
  assigned_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  assigned_by uuid REFERENCES app_user(id),
  PRIMARY KEY (user_id, role)
);

CREATE TABLE auth_session (
  id uuid PRIMARY KEY,
  user_id uuid NOT NULL REFERENCES app_user(id),
  token_hash text NOT NULL CHECK (char_length(token_hash) >= 32),
  csrf_token_hash text NOT NULL CHECK (char_length(csrf_token_hash) >= 32),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  expires_at timestamptz NOT NULL,
  revoked_at timestamptz,
  client_ip inet,
  user_agent text,
  CHECK (expires_at > created_at),
  UNIQUE (token_hash)
);

CREATE INDEX auth_session_user_active_idx
  ON auth_session (user_id, expires_at)
  WHERE revoked_at IS NULL;

CREATE TABLE infrastructure_model (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organization(id),
  version_no integer NOT NULL CHECK (version_no > 0),
  status model_status NOT NULL DEFAULT 'draft',
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  description text CHECK (description IS NULL OR char_length(description) <= 2000),
  checksum text CHECK (checksum IS NULL OR char_length(checksum) >= 32),
  created_by uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  published_at timestamptz,
  archived_at timestamptz,
  UNIQUE (organization_id, version_no),
  UNIQUE (id, organization_id),
  FOREIGN KEY (created_by, organization_id) REFERENCES app_user(id, organization_id),
  CHECK ((status <> 'published') OR (checksum IS NOT NULL AND published_at IS NOT NULL)),
  CHECK ((status <> 'archived') OR archived_at IS NOT NULL)
);

CREATE TABLE business_service (
  id uuid PRIMARY KEY,
  model_id uuid NOT NULL REFERENCES infrastructure_model(id),
  external_key text NOT NULL CHECK (external_key ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'),
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  criticality text NOT NULL CHECK (criticality IN ('low', 'medium', 'high', 'critical')),
  rto_target_minutes integer CHECK (rto_target_minutes BETWEEN 0 AND 525600),
  rpo_target_minutes integer CHECK (rpo_target_minutes BETWEEN 0 AND 525600),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (model_id, external_key),
  UNIQUE (id, model_id)
);

CREATE TABLE technical_component (
  id uuid PRIMARY KEY,
  model_id uuid NOT NULL REFERENCES infrastructure_model(id),
  external_key text NOT NULL CHECK (external_key ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'),
  name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
  component_type text NOT NULL CHECK (char_length(component_type) BETWEEN 1 AND 64),
  criticality text NOT NULL CHECK (criticality IN ('low', 'medium', 'high', 'critical')),
  capacity numeric CHECK (capacity >= 0),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (model_id, external_key),
  UNIQUE (id, model_id)
);

CREATE TABLE dependency (
  id uuid PRIMARY KEY,
  model_id uuid NOT NULL REFERENCES infrastructure_model(id),
  provider_id uuid NOT NULL,
  dependent_id uuid NOT NULL,
  dependency_type text NOT NULL CHECK (dependency_type IN ('hard', 'soft', 'capacity', 'data', 'control')),
  weight numeric NOT NULL CHECK (weight BETWEEN 0 AND 1),
  propagation_probability numeric CHECK (propagation_probability BETWEEN 0 AND 1),
  delay_steps integer NOT NULL CHECK (delay_steps BETWEEN 0 AND 100),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  CHECK (provider_id <> dependent_id),
  UNIQUE (model_id, provider_id, dependent_id, dependency_type),
  UNIQUE (id, model_id),
  FOREIGN KEY (provider_id, model_id) REFERENCES technical_component(id, model_id),
  FOREIGN KEY (dependent_id, model_id) REFERENCES technical_component(id, model_id)
);

CREATE INDEX dependency_provider_idx ON dependency (model_id, provider_id);
CREATE INDEX dependency_dependent_idx ON dependency (model_id, dependent_id);

CREATE TABLE redundancy_group (
  id uuid PRIMARY KEY,
  model_id uuid NOT NULL REFERENCES infrastructure_model(id),
  external_key text NOT NULL CHECK (external_key ~ '^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$'),
  mode text NOT NULL CHECK (mode IN ('active_passive', 'active_active', 'k_of_n')),
  min_required integer CHECK (min_required >= 1),
  failover_delay_steps integer NOT NULL CHECK (failover_delay_steps BETWEEN 0 AND 100),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (model_id, external_key),
  UNIQUE (id, model_id),
  CHECK ((mode = 'k_of_n' AND min_required IS NOT NULL) OR (mode <> 'k_of_n'))
);

CREATE TABLE redundancy_group_member (
  redundancy_group_id uuid NOT NULL,
  component_id uuid NOT NULL,
  model_id uuid NOT NULL,
  member_role text CHECK (member_role IS NULL OR member_role IN ('primary', 'reserve', 'member')),
  priority integer CHECK (priority IS NULL OR priority >= 0),
  PRIMARY KEY (redundancy_group_id, component_id),
  FOREIGN KEY (redundancy_group_id, model_id) REFERENCES redundancy_group(id, model_id),
  FOREIGN KEY (component_id, model_id) REFERENCES technical_component(id, model_id)
);

CREATE TABLE service_component (
  service_id uuid NOT NULL,
  component_id uuid NOT NULL,
  model_id uuid NOT NULL,
  mandatory boolean NOT NULL,
  weight numeric NOT NULL CHECK (weight BETWEEN 0 AND 1),
  redundancy_group_id uuid,
  PRIMARY KEY (service_id, component_id),
  FOREIGN KEY (service_id, model_id) REFERENCES business_service(id, model_id),
  FOREIGN KEY (component_id, model_id) REFERENCES technical_component(id, model_id),
  FOREIGN KEY (redundancy_group_id, model_id) REFERENCES redundancy_group(id, model_id)
);

CREATE TABLE data_provenance (
  id uuid PRIMARY KEY,
  model_id uuid NOT NULL REFERENCES infrastructure_model(id),
  source_type source_type NOT NULL,
  source_ref text CHECK (source_ref IS NULL OR char_length(source_ref) <= 500),
  observed_at timestamptz NOT NULL,
  confidence numeric NOT NULL CHECK (confidence BETWEEN 0 AND 1),
  verified_by_user_id uuid REFERENCES app_user(id),
  verified_by_role app_role,
  verification_status verification_status NOT NULL DEFAULT 'unverified',
  note text CHECK (note IS NULL OR char_length(note) <= 2000),
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  UNIQUE (id, model_id)
);

CREATE TABLE component_provenance (
  id uuid PRIMARY KEY,
  model_id uuid NOT NULL,
  component_id uuid NOT NULL,
  field_name text,
  provenance_id uuid NOT NULL,
  FOREIGN KEY (component_id, model_id) REFERENCES technical_component(id, model_id),
  FOREIGN KEY (provenance_id, model_id) REFERENCES data_provenance(id, model_id)
);

CREATE UNIQUE INDEX component_provenance_record_uq
  ON component_provenance (component_id, provenance_id)
  WHERE field_name IS NULL;

CREATE UNIQUE INDEX component_provenance_field_uq
  ON component_provenance (component_id, provenance_id, field_name)
  WHERE field_name IS NOT NULL;

CREATE TABLE dependency_provenance (
  id uuid PRIMARY KEY,
  model_id uuid NOT NULL,
  dependency_id uuid NOT NULL,
  field_name text,
  provenance_id uuid NOT NULL,
  FOREIGN KEY (dependency_id, model_id) REFERENCES dependency(id, model_id),
  FOREIGN KEY (provenance_id, model_id) REFERENCES data_provenance(id, model_id)
);

CREATE UNIQUE INDEX dependency_provenance_record_uq
  ON dependency_provenance (dependency_id, provenance_id)
  WHERE field_name IS NULL;

CREATE UNIQUE INDEX dependency_provenance_field_uq
  ON dependency_provenance (dependency_id, provenance_id, field_name)
  WHERE field_name IS NOT NULL;

CREATE TABLE business_service_provenance (
  id uuid PRIMARY KEY,
  model_id uuid NOT NULL,
  service_id uuid NOT NULL,
  field_name text,
  provenance_id uuid NOT NULL,
  FOREIGN KEY (service_id, model_id) REFERENCES business_service(id, model_id),
  FOREIGN KEY (provenance_id, model_id) REFERENCES data_provenance(id, model_id)
);

CREATE UNIQUE INDEX business_service_provenance_record_uq
  ON business_service_provenance (service_id, provenance_id)
  WHERE field_name IS NULL;

CREATE UNIQUE INDEX business_service_provenance_field_uq
  ON business_service_provenance (service_id, provenance_id, field_name)
  WHERE field_name IS NOT NULL;

CREATE TABLE import_job (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organization(id),
  requested_by uuid NOT NULL,
  target_model_id uuid,
  format text NOT NULL CHECK (format IN ('csv', 'json')),
  original_filename text NOT NULL CHECK (char_length(original_filename) BETWEEN 1 AND 255),
  stored_object_ref text NOT NULL CHECK (char_length(stored_object_ref) BETWEEN 1 AND 500),
  content_sha256 text NOT NULL CHECK (content_sha256 ~ '^[0-9a-f]{64}$'),
  size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 26214400),
  status import_status NOT NULL DEFAULT 'uploaded',
  validation_report jsonb,
  committed_model_id uuid,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  updated_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  committed_at timestamptz,
  FOREIGN KEY (requested_by, organization_id) REFERENCES app_user(id, organization_id),
  FOREIGN KEY (target_model_id, organization_id) REFERENCES infrastructure_model(id, organization_id),
  FOREIGN KEY (committed_model_id, organization_id) REFERENCES infrastructure_model(id, organization_id),
  CHECK ((status <> 'committed') OR (committed_model_id IS NOT NULL AND committed_at IS NOT NULL))
);

CREATE TABLE import_issue (
  id uuid PRIMARY KEY,
  import_id uuid NOT NULL REFERENCES import_job(id),
  code text NOT NULL,
  severity text NOT NULL CHECK (severity IN ('error', 'warning')),
  message text NOT NULL,
  entity_type text,
  entity_key text,
  field_name text,
  node_ids jsonb,
  dependency_ids jsonb,
  cycle_path jsonb,
  created_at timestamptz NOT NULL DEFAULT clock_timestamp()
);

CREATE INDEX import_issue_import_idx ON import_issue (import_id, severity);

CREATE TABLE audit_event (
  id uuid PRIMARY KEY,
  organization_id uuid NOT NULL REFERENCES organization(id),
  actor_user_id uuid REFERENCES app_user(id),
  actor_role app_role,
  action text NOT NULL,
  object_type text NOT NULL,
  object_id uuid,
  result text NOT NULL CHECK (result IN ('success', 'denied', 'failed')),
  correlation_id text NOT NULL CHECK (char_length(correlation_id) BETWEEN 8 AND 128),
  occurred_at timestamptz NOT NULL DEFAULT clock_timestamp(),
  before_hash text,
  after_hash text,
  details jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX audit_event_org_time_idx ON audit_event (organization_id, occurred_at DESC);
CREATE INDEX audit_event_actor_time_idx ON audit_event (actor_user_id, occurred_at DESC);
CREATE INDEX audit_event_correlation_idx ON audit_event (correlation_id);

CREATE FUNCTION set_updated_at() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  NEW.updated_at := clock_timestamp();
  RETURN NEW;
END;
$$;

CREATE FUNCTION require_mutable_model() RETURNS trigger
LANGUAGE plpgsql AS $$
DECLARE
  target_model_id uuid;
  target_status model_status;
BEGIN
  IF TG_OP = 'DELETE' THEN
    target_model_id := OLD.model_id;
  ELSE
    target_model_id := NEW.model_id;
  END IF;

  IF TG_OP = 'UPDATE' AND OLD.model_id <> NEW.model_id THEN
    RAISE EXCEPTION 'moving an entity between model versions is forbidden'
      USING ERRCODE = '55000';
  END IF;

  SELECT status INTO target_status
  FROM infrastructure_model
  WHERE id = target_model_id
  FOR UPDATE;

  IF target_status NOT IN ('draft', 'validating') THEN
    RAISE EXCEPTION 'model % is immutable in status %', target_model_id, target_status
      USING ERRCODE = '55000';
  END IF;

  IF TG_OP = 'DELETE' THEN
    RETURN OLD;
  END IF;
  RETURN NEW;
END;
$$;

CREATE FUNCTION protect_published_model() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' THEN
    IF OLD.status = 'published' THEN
      RAISE EXCEPTION 'published model % is immutable', OLD.id
        USING ERRCODE = '55000';
    END IF;
    RETURN OLD;
  END IF;

  IF OLD.status = 'published' THEN
    IF NEW.status = 'archived'
       AND (to_jsonb(NEW) - ARRAY['status', 'updated_at', 'archived_at'])
           = (to_jsonb(OLD) - ARRAY['status', 'updated_at', 'archived_at']) THEN
      RETURN NEW;
    END IF;

    RAISE EXCEPTION 'published model % is immutable', OLD.id
      USING ERRCODE = '55000';
  END IF;
  RETURN NEW;
END;
$$;

CREATE FUNCTION prevent_audit_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'audit_event is append-only'
    USING ERRCODE = '55000';
END;
$$;

CREATE TRIGGER organization_set_updated_at
BEFORE UPDATE ON organization
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER app_user_set_updated_at
BEFORE UPDATE ON app_user
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER infrastructure_model_set_updated_at
BEFORE UPDATE ON infrastructure_model
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER infrastructure_model_protect_published
BEFORE UPDATE OR DELETE ON infrastructure_model
FOR EACH ROW EXECUTE FUNCTION protect_published_model();

CREATE TRIGGER business_service_set_updated_at
BEFORE UPDATE ON business_service
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER technical_component_set_updated_at
BEFORE UPDATE ON technical_component
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER dependency_set_updated_at
BEFORE UPDATE ON dependency
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER redundancy_group_set_updated_at
BEFORE UPDATE ON redundancy_group
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER import_job_set_updated_at
BEFORE UPDATE ON import_job
FOR EACH ROW EXECUTE FUNCTION set_updated_at();

CREATE TRIGGER business_service_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON business_service
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER technical_component_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON technical_component
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER dependency_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON dependency
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER redundancy_group_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON redundancy_group
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER redundancy_group_member_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON redundancy_group_member
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER service_component_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON service_component
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER data_provenance_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON data_provenance
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER component_provenance_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON component_provenance
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER dependency_provenance_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON dependency_provenance
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER business_service_provenance_require_mutable_model
BEFORE INSERT OR UPDATE OR DELETE ON business_service_provenance
FOR EACH ROW EXECUTE FUNCTION require_mutable_model();

CREATE TRIGGER audit_event_append_only
BEFORE UPDATE OR DELETE ON audit_event
FOR EACH ROW EXECUTE FUNCTION prevent_audit_mutation();

GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO aegis_app;
GRANT USAGE ON ALL SEQUENCES IN SCHEMA public TO aegis_app;
REVOKE ALL ON schema_migrations FROM aegis_app;

INSERT INTO schema_migrations (version, description)
VALUES ('0001', 'AEGIS NEXUS R05 working foundation');

COMMIT;
