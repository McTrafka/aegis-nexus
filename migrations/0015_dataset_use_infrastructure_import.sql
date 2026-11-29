-- Issue #83 (Project Lead decision 2026-11-29): an external dataset version is used for the
-- infrastructure model under the sole control of one stable account (aegisadmin for the first pilot).
--
-- * dataset_use_grant: a separate server-side right, bound to the user id (never to a username or to a
--   role). Other administrators do not get it. At most one active holder per organization and purpose.
--   Granted and revoked only by the operator (database owner) through aegis_grant_dataset_use /
--   aegis_revoke_dataset_use; the application role can read grants, never write them.
-- * infrastructure_dataset_blockers: the data checks of a version (organization, status, profile, file
--   sha256, provenance, purpose and rights of use, retention, open privacy and quality findings).
-- * import_job: the dataset source (version, sha256) and committed_by; a guard re-checks the right and the
--   data state at insert and again at commit.
-- Forward-only; 0001-0014 are unchanged. The ML review of 0008 is not used and not changed.
BEGIN;

CREATE TABLE dataset_use_grant (
 id uuid PRIMARY KEY,
 organization_id uuid NOT NULL REFERENCES organization(id),
 user_id uuid NOT NULL,
 purpose varchar(32) NOT NULL CHECK (purpose IN ('infrastructure_model')),
 granted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 grant_note text NOT NULL CHECK (char_length(btrim(grant_note)) BETWEEN 10 AND 500),
 revoked_at timestamptz,
 revoke_note text CHECK (revoke_note IS NULL OR char_length(btrim(revoke_note)) BETWEEN 10 AND 500),
 FOREIGN KEY (user_id, organization_id) REFERENCES app_user(id, organization_id),
 CHECK ((revoked_at IS NULL) = (revoke_note IS NULL))
);
CREATE UNIQUE INDEX dataset_use_grant_single_holder_uq
 ON dataset_use_grant(organization_id, purpose) WHERE revoked_at IS NULL;

CREATE FUNCTION dataset_use_grant_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP = 'DELETE' THEN
  RAISE EXCEPTION 'dataset use grants are append-only' USING ERRCODE = 'check_violation';
 END IF;
 IF OLD.revoked_at IS NOT NULL
    OR (NEW.id, NEW.organization_id, NEW.user_id, NEW.purpose, NEW.granted_at, NEW.grant_note)
       IS DISTINCT FROM (OLD.id, OLD.organization_id, OLD.user_id, OLD.purpose, OLD.granted_at, OLD.grant_note)
    OR NEW.revoked_at IS NULL THEN
  RAISE EXCEPTION 'a dataset use grant can only be revoked once' USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER trg_dataset_use_grant_guard BEFORE UPDATE OR DELETE ON dataset_use_grant
 FOR EACH ROW EXECUTE FUNCTION dataset_use_grant_guard();

-- The holder must be an active Admin of an active organization, also at the moment of use.
CREATE FUNCTION dataset_use_allowed(p_user_id uuid, p_organization_id uuid, p_purpose text) RETURNS boolean
LANGUAGE sql STABLE AS $$
 SELECT EXISTS (
  SELECT 1 FROM dataset_use_grant g
    JOIN app_user u ON u.id = g.user_id AND u.organization_id = g.organization_id
    JOIN organization o ON o.id = g.organization_id
   WHERE g.user_id = p_user_id AND g.organization_id = p_organization_id AND g.purpose = p_purpose
     AND g.revoked_at IS NULL AND u.status = 'active' AND o.status = 'active'
     AND EXISTS (SELECT 1 FROM user_role r WHERE r.user_id = u.id AND r.role = 'Admin'))
$$;

-- Operator only (database owner): bind the right to one stable account by its id.
CREATE FUNCTION aegis_grant_dataset_use(p_user_id uuid, p_purpose text, p_note text) RETURNS uuid
LANGUAGE plpgsql AS $$
DECLARE v_org uuid; v_id uuid := gen_random_uuid();
BEGIN
 SELECT u.organization_id INTO v_org FROM app_user u
  WHERE u.id = p_user_id AND u.status = 'active'
    AND EXISTS (SELECT 1 FROM user_role r WHERE r.user_id = u.id AND r.role = 'Admin');
 IF v_org IS NULL THEN
  RAISE EXCEPTION 'the account must be an active Admin' USING ERRCODE = 'check_violation';
 END IF;
 INSERT INTO dataset_use_grant(id, organization_id, user_id, purpose, grant_note)
 VALUES (v_id, v_org, p_user_id, p_purpose, p_note);
 RETURN v_id;
END $$;

CREATE FUNCTION aegis_revoke_dataset_use(p_user_id uuid, p_purpose text, p_note text) RETURNS integer
LANGUAGE plpgsql AS $$
DECLARE v_count integer;
BEGIN
 UPDATE dataset_use_grant SET revoked_at = clock_timestamp(), revoke_note = p_note
  WHERE user_id = p_user_id AND purpose = p_purpose AND revoked_at IS NULL;
 GET DIAGNOSTICS v_count = ROW_COUNT;
 RETURN v_count;
END $$;

-- Data checks of a version for the infrastructure model; no row = ready. Codes only, never values.
CREATE FUNCTION infrastructure_dataset_blockers(p_version_id uuid, p_organization_id uuid, p_sha256 text)
RETURNS SETOF text LANGUAGE sql STABLE AS $$
 WITH v AS (
  SELECT d.id, d.status::text AS status, a.sha256 AS file_sha256, a.asset_format::text AS asset_format
    FROM ml_external_dataset_version d JOIN ml_dataset_asset a ON a.id = d.asset_id
   WHERE d.id = p_version_id AND d.organization_id = p_organization_id),
 prov AS (SELECT * FROM ml_dataset_provenance WHERE dataset_version_id = p_version_id)
 SELECT 'dataset.not_found' WHERE NOT EXISTS (SELECT 1 FROM v)
 UNION ALL SELECT 'dataset.format_not_csv' FROM v WHERE v.asset_format <> 'csv'
 UNION ALL SELECT 'dataset.file_changed' FROM v WHERE p_sha256 IS NOT NULL AND v.file_sha256 <> p_sha256
 UNION ALL SELECT 'usage.purpose_not_permitted' FROM prov
  WHERE NOT ('cyber_risk_modelling' = ANY (string_to_array(replace(prov.permitted_purpose, ' ', ''), ',')))
 UNION ALL SELECT 'usage.retention_missing' FROM prov WHERE prov.retention_until IS NULL
 UNION ALL SELECT DISTINCT b.reason FROM v, ml_dataset_version_blockers(p_version_id) b
$$;

-- Imports created from a dataset version.
ALTER TABLE import_job ADD COLUMN source_dataset_version_id uuid REFERENCES ml_external_dataset_version(id);
ALTER TABLE import_job ADD COLUMN source_sha256 char(64) CHECK (source_sha256 IS NULL OR source_sha256 ~ '^[0-9a-f]{64}$');
ALTER TABLE import_job ADD COLUMN committed_by uuid;
ALTER TABLE import_job ADD FOREIGN KEY (committed_by, organization_id) REFERENCES app_user(id, organization_id);
ALTER TABLE import_job ADD CONSTRAINT import_job_dataset_source_complete
 CHECK ((source_dataset_version_id IS NULL) = (source_sha256 IS NULL));

CREATE FUNCTION import_job_dataset_source_guard() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE v_actor uuid; v_reason text;
BEGIN
 IF TG_OP = 'UPDATE' THEN
  IF (NEW.source_dataset_version_id, NEW.source_sha256) IS DISTINCT FROM (OLD.source_dataset_version_id, OLD.source_sha256) THEN
   RAISE EXCEPTION 'the dataset source of an import is immutable' USING ERRCODE = 'check_violation';
  END IF;
  IF NEW.source_dataset_version_id IS NULL OR NEW.status IS NOT DISTINCT FROM OLD.status OR NEW.status::text <> 'committing' THEN
   RETURN NEW;
  END IF;
  v_actor := NEW.committed_by;
 ELSIF NEW.source_dataset_version_id IS NULL THEN
  RETURN NEW;
 ELSE
  v_actor := NEW.requested_by;
 END IF;
 IF v_actor IS NULL OR NOT dataset_use_allowed(v_actor, NEW.organization_id, 'infrastructure_model') THEN
  RAISE EXCEPTION 'the account has no right to use datasets for infrastructure_model' USING ERRCODE = 'insufficient_privilege';
 END IF;
 SELECT b INTO v_reason FROM infrastructure_dataset_blockers(NEW.source_dataset_version_id, NEW.organization_id, NEW.source_sha256) b LIMIT 1;
 IF v_reason IS NOT NULL THEN
  RAISE EXCEPTION 'dataset version is not ready for infrastructure_model: %', v_reason USING ERRCODE = 'check_violation';
 END IF;
 RETURN NEW;
END $$;
CREATE TRIGGER trg_import_job_dataset_source BEFORE INSERT OR UPDATE ON import_job
 FOR EACH ROW EXECUTE FUNCTION import_job_dataset_source_guard();

GRANT SELECT ON dataset_use_grant TO aegis_app;
REVOKE ALL ON FUNCTION aegis_grant_dataset_use(uuid, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION aegis_revoke_dataset_use(uuid, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION dataset_use_allowed(uuid, uuid, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION infrastructure_dataset_blockers(uuid, uuid, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION dataset_use_allowed(uuid, uuid, text) TO aegis_app;
GRANT EXECUTE ON FUNCTION infrastructure_dataset_blockers(uuid, uuid, text) TO aegis_app;

INSERT INTO schema_migrations(version, description)
 VALUES ('0015', 'Issue #83: dataset use for infrastructure_model under one granted account, import from a dataset version')
 ON CONFLICT (version) DO NOTHING;
COMMIT;
