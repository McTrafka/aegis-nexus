-- V14.6b.2 security hardening 0.16.2: SECURITY DEFINER owner hardening. Forward-only.
--
-- After 0013 the ten AEGIS SECURITY DEFINER functions are safe against search_path
-- shadowing, but they still run with the rights of their owner, aegis_db_owner, the
-- bootstrap superuser of the cluster (POSTGRES_USER of the postgres image). Any bug in
-- a function body therefore executes as superuser.
--
-- This migration moves the ownership of exactly these ten functions to a dedicated
-- role, aegis_function_owner, that is NOLOGIN, not a superuser, has no administrative
-- attribute, no membership in either direction, no TEMPORARY on the database, no
-- CREATE on schema public, owns no table, sequence, schema or database, and holds only
-- the table privileges the function bodies (and the row triggers they fire) need:
--
--   SELECT (whole row)  ml_training_prep_job, ml_dataset_provenance (read as SELECT * /
--                       RETURNING * / %ROWTYPE, so every column is needed)
--   SELECT (columns)    exactly the columns read on 12 more tables: app_user (id,
--                       organization_id, status: no password hash), user_role, audit_event
--                       (no details), and the dataset governance tables
--   INSERT (columns)    ml_training_prep_job (the 11 columns of ml_prep_job_enqueue),
--                       audit_event (the 11 columns of ml_prep_job_audit / ml_feature_mapping_revoke)
--   UPDATE (columns)    ml_training_prep_job (status, lease and result columns; never the
--                       identity or the pinned checksums), ml_feature_mapping (status,
--                       revoked_at, revoked_by, revoke_reason, updated_at)
--
-- No DELETE, TRUNCATE, REFERENCES, TRIGGER, sequence, schema, database or function
-- privilege. Each of the 114 column/table privileges is needed by an executed statement:
-- revoking any single one makes a happy path fail (V14_6B2_PRIVILEGE_AUDIT.md).
-- The justification of every privilege is in README_RELEASE_V14_6B2.md. Helper
-- functions called by the bodies (ml_external_training_blockers, ml_dataset_version_blockers,
-- ml_finding_verified_false_positive, ml_finding_acceptable, gen_random_uuid) keep their
-- default PUBLIC EXECUTE; nothing is granted on them.
--
-- Unchanged: function bodies, SECURITY DEFINER, search_path (pg_catalog, public, pg_temp),
-- the EXECUTE grants of aegis_app and aegis_worker (only the grantor follows the new
-- owner, as ALTER ... OWNER TO always does), every table, row, status, mapping, policy,
-- formula and training guard, and aegis_db_owner itself (it stays the bootstrap
-- superuser used for migrations, backup and restore).
--
-- Idempotent: a second run (for example after a restore from a --no-owner dump)
-- re-checks the role strictly, re-applies the same grants and ownership and verifies
-- the result; 0014 is registered once.
BEGIN;

-- --------------------------------------------------------------- preconditions
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0013') THEN
        RAISE EXCEPTION '0014 requires migration 0013';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_app')
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_worker') THEN
        RAISE EXCEPTION '0014 requires the roles aegis_app and aegis_worker';
    END IF;
    IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
        RAISE EXCEPTION '0014 must be applied by the migration superuser';
    END IF;
END $$;

-- ------------------------------------------------- 1. create or strictly check the role
DO $$
DECLARE
    r pg_authid%ROWTYPE;
BEGIN
    SELECT * INTO r FROM pg_authid WHERE rolname = 'aegis_function_owner';
    IF NOT FOUND THEN
        CREATE ROLE aegis_function_owner
            NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
        SELECT * INTO r FROM pg_authid WHERE rolname = 'aegis_function_owner';
    END IF;
    -- Facts from the catalog, not the name: an existing role with any other attribute
    -- (or a password, or a membership) stops the migration; nothing is altered silently.
    IF r.rolsuper OR r.rolcanlogin OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication
       OR r.rolbypassrls OR r.rolinherit OR r.rolpassword IS NOT NULL OR r.rolvaliduntil IS NOT NULL THEN
        RAISE EXCEPTION 'aegis_function_owner exists with unexpected attributes';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_auth_members WHERE roleid = r.oid OR member = r.oid) THEN
        RAISE EXCEPTION 'aegis_function_owner must have no role membership in either direction';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_db_role_setting WHERE setrole = r.oid) THEN
        RAISE EXCEPTION 'aegis_function_owner must have no per-role settings';
    END IF;
END $$;

-- ------------------------------------------------------ 2. minimal table privileges
-- Whole rows: the bodies read these with SELECT * / RETURNING * / %ROWTYPE.
GRANT SELECT ON ml_training_prep_job, ml_dataset_provenance TO aegis_function_owner;
-- Exactly the columns the bodies and the triggers they fire read (see README_RELEASE_V14_6B2.md).
GRANT SELECT (id, organization_id, status)
    ON app_user TO aegis_function_owner;
GRANT SELECT (user_id, role)
    ON user_role TO aegis_function_owner;
GRANT SELECT (organization_id, object_id, action, result, before_hash, after_hash)
    ON audit_event TO aegis_function_owner;
GRANT SELECT (id, organization_id, dataset_version_id, version_no, status, mapping_document,
              mapping_checksum, profile_checksum, policy_snapshot_checksum)
    ON ml_feature_mapping TO aegis_function_owner;
GRANT SELECT (mapping_id, voter_id, decision, mapping_checksum, policy_snapshot_checksum)
    ON ml_feature_mapping_decision TO aegis_function_owner;
GRANT SELECT (id, organization_id, asset_id, status, target_column, row_count, normalized_checksum,
              created_by)
    ON ml_external_dataset_version TO aegis_function_owner;
GRANT SELECT (id, organization_id, storage_key, asset_format, sha256, uploaded_by)
    ON ml_dataset_asset TO aegis_function_owner;
GRANT SELECT (dataset_version_id, summary, checksum)
    ON ml_dataset_profile TO aegis_function_owner;
GRANT SELECT (dataset_version_id, ordinal_no, source_name, normalized_name)
    ON ml_dataset_column TO aegis_function_owner;
GRANT SELECT (id, dataset_version_id, finding_type, severity, column_name, location_document,
              status)
    ON ml_data_finding TO aegis_function_owner;
GRANT SELECT (organization_id, finding_id, decision, rationale, decided_by)
    ON ml_data_finding_resolution TO aegis_function_owner;
GRANT SELECT (id, organization_id, status, dataset_version_id, outcome)
    ON ml_dataset_validation_job TO aegis_function_owner;
GRANT SELECT (id, organization_id, dataset_version_id, profile_checksum, status)
    ON ml_dataset_review_submission TO aegis_function_owner;
GRANT SELECT (id, decision, decided_by, profile_checksum, review_submission_id)
    ON ml_dataset_approval TO aegis_function_owner;
GRANT INSERT (id, organization_id, actor_user_id, actor_role, action, object_type, object_id,
              result, correlation_id, after_hash, details)
    ON audit_event TO aegis_function_owner;
GRANT INSERT (id, organization_id, dataset_version_id, mapping_id, mapping_checksum,
              profile_checksum, policy_snapshot_checksum, asset_sha256, config, config_checksum,
              requested_by)
    ON ml_training_prep_job TO aegis_function_owner;
GRANT UPDATE (status, attempt, lease_owner, lease_token, lease_expires_at, heartbeat_at, result,
              result_checksum, failure_code, started_at, finished_at, updated_at)
    ON ml_training_prep_job TO aegis_function_owner;
GRANT UPDATE (status, revoked_at, revoked_by, revoke_reason, updated_at)
    ON ml_feature_mapping TO aegis_function_owner;

-- ------------------------------------------- 3. ownership of exactly the ten functions
ALTER FUNCTION ml_feature_mapping_revoke(uuid, uuid, text, text) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_prep_job_audit(ml_training_prep_job, uuid, text, text, text, text, text) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_prep_job_enqueue(uuid, uuid, uuid, uuid, text, jsonb, text, text) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_prep_job_cancel(uuid, uuid, uuid, text) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_prep_job_claim(text, integer) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_prep_job_heartbeat(uuid, uuid, integer) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_prep_job_complete(uuid, uuid, jsonb, text) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_prep_job_fail(uuid, uuid, text) OWNER TO aegis_function_owner;
ALTER FUNCTION ml_prep_job_reap() OWNER TO aegis_function_owner;
ALTER FUNCTION ml_prep_job_input(uuid, uuid) OWNER TO aegis_function_owner;

-- ----------------------------------------------------- 4. verification (catalog-wide)
DO $$
DECLARE
    fo oid := 'aegis_function_owner'::regrole;
    bad text;
    expected_functions text[] := ARRAY[
        'ml_feature_mapping_revoke(uuid,uuid,text,text)',
        'ml_prep_job_audit(ml_training_prep_job,uuid,text,text,text,text,text)',
        'ml_prep_job_cancel(uuid,uuid,uuid,text)',
        'ml_prep_job_claim(text,integer)',
        'ml_prep_job_complete(uuid,uuid,jsonb,text)',
        'ml_prep_job_enqueue(uuid,uuid,uuid,uuid,text,jsonb,text,text)',
        'ml_prep_job_fail(uuid,uuid,text)',
        'ml_prep_job_heartbeat(uuid,uuid,integer)',
        'ml_prep_job_input(uuid,uuid)',
        'ml_prep_job_reap()'];
    -- EXECUTE matrix of 0012/0013 (owner entries excluded; PUBLIC must be absent).
    expected_execute text[] := ARRAY[
        'aegis_app:ml_feature_mapping_revoke',
        'aegis_app:ml_prep_job_cancel',
        'aegis_app:ml_prep_job_enqueue',
        'aegis_app:ml_prep_job_reap',
        'aegis_worker:ml_prep_job_claim',
        'aegis_worker:ml_prep_job_complete',
        'aegis_worker:ml_prep_job_fail',
        'aegis_worker:ml_prep_job_heartbeat',
        'aegis_worker:ml_prep_job_input',
        'aegis_worker:ml_prep_job_reap'];
    expected_table_acl text[] := ARRAY[
        'ml_dataset_provenance:SELECT', 'ml_training_prep_job:SELECT'];
    expected_column_acl text[] := ARRAY[
        'app_user.id:SELECT', 'app_user.organization_id:SELECT', 'app_user.status:SELECT',
        'audit_event.action:INSERT', 'audit_event.action:SELECT', 'audit_event.actor_role:INSERT',
        'audit_event.actor_user_id:INSERT', 'audit_event.after_hash:INSERT',
        'audit_event.after_hash:SELECT', 'audit_event.before_hash:SELECT',
        'audit_event.correlation_id:INSERT', 'audit_event.details:INSERT', 'audit_event.id:INSERT',
        'audit_event.object_id:INSERT', 'audit_event.object_id:SELECT', 'audit_event.object_type:INSERT',
        'audit_event.organization_id:INSERT', 'audit_event.organization_id:SELECT',
        'audit_event.result:INSERT', 'audit_event.result:SELECT', 'ml_data_finding.column_name:SELECT',
        'ml_data_finding.dataset_version_id:SELECT', 'ml_data_finding.finding_type:SELECT',
        'ml_data_finding.id:SELECT', 'ml_data_finding.location_document:SELECT',
        'ml_data_finding.severity:SELECT', 'ml_data_finding.status:SELECT',
        'ml_data_finding_resolution.decided_by:SELECT', 'ml_data_finding_resolution.decision:SELECT',
        'ml_data_finding_resolution.finding_id:SELECT',
        'ml_data_finding_resolution.organization_id:SELECT', 'ml_data_finding_resolution.rationale:SELECT',
        'ml_dataset_approval.decided_by:SELECT', 'ml_dataset_approval.decision:SELECT',
        'ml_dataset_approval.id:SELECT', 'ml_dataset_approval.profile_checksum:SELECT',
        'ml_dataset_approval.review_submission_id:SELECT', 'ml_dataset_asset.asset_format:SELECT',
        'ml_dataset_asset.id:SELECT', 'ml_dataset_asset.organization_id:SELECT',
        'ml_dataset_asset.sha256:SELECT', 'ml_dataset_asset.storage_key:SELECT',
        'ml_dataset_asset.uploaded_by:SELECT', 'ml_dataset_column.dataset_version_id:SELECT',
        'ml_dataset_column.normalized_name:SELECT', 'ml_dataset_column.ordinal_no:SELECT',
        'ml_dataset_column.source_name:SELECT', 'ml_dataset_profile.checksum:SELECT',
        'ml_dataset_profile.dataset_version_id:SELECT', 'ml_dataset_profile.summary:SELECT',
        'ml_dataset_review_submission.dataset_version_id:SELECT', 'ml_dataset_review_submission.id:SELECT',
        'ml_dataset_review_submission.organization_id:SELECT',
        'ml_dataset_review_submission.profile_checksum:SELECT',
        'ml_dataset_review_submission.status:SELECT',
        'ml_dataset_validation_job.dataset_version_id:SELECT', 'ml_dataset_validation_job.id:SELECT',
        'ml_dataset_validation_job.organization_id:SELECT', 'ml_dataset_validation_job.outcome:SELECT',
        'ml_dataset_validation_job.status:SELECT', 'ml_external_dataset_version.asset_id:SELECT',
        'ml_external_dataset_version.created_by:SELECT', 'ml_external_dataset_version.id:SELECT',
        'ml_external_dataset_version.normalized_checksum:SELECT',
        'ml_external_dataset_version.organization_id:SELECT',
        'ml_external_dataset_version.row_count:SELECT', 'ml_external_dataset_version.status:SELECT',
        'ml_external_dataset_version.target_column:SELECT', 'ml_feature_mapping.dataset_version_id:SELECT',
        'ml_feature_mapping.id:SELECT', 'ml_feature_mapping.mapping_checksum:SELECT',
        'ml_feature_mapping.mapping_document:SELECT', 'ml_feature_mapping.organization_id:SELECT',
        'ml_feature_mapping.policy_snapshot_checksum:SELECT', 'ml_feature_mapping.profile_checksum:SELECT',
        'ml_feature_mapping.revoke_reason:UPDATE', 'ml_feature_mapping.revoked_at:UPDATE',
        'ml_feature_mapping.revoked_by:UPDATE', 'ml_feature_mapping.status:SELECT',
        'ml_feature_mapping.status:UPDATE', 'ml_feature_mapping.updated_at:UPDATE',
        'ml_feature_mapping.version_no:SELECT', 'ml_feature_mapping_decision.decision:SELECT',
        'ml_feature_mapping_decision.mapping_checksum:SELECT',
        'ml_feature_mapping_decision.mapping_id:SELECT',
        'ml_feature_mapping_decision.policy_snapshot_checksum:SELECT',
        'ml_feature_mapping_decision.voter_id:SELECT', 'ml_training_prep_job.asset_sha256:INSERT',
        'ml_training_prep_job.attempt:UPDATE', 'ml_training_prep_job.config:INSERT',
        'ml_training_prep_job.config_checksum:INSERT', 'ml_training_prep_job.dataset_version_id:INSERT',
        'ml_training_prep_job.failure_code:UPDATE', 'ml_training_prep_job.finished_at:UPDATE',
        'ml_training_prep_job.heartbeat_at:UPDATE', 'ml_training_prep_job.id:INSERT',
        'ml_training_prep_job.lease_expires_at:UPDATE', 'ml_training_prep_job.lease_owner:UPDATE',
        'ml_training_prep_job.lease_token:UPDATE', 'ml_training_prep_job.mapping_checksum:INSERT',
        'ml_training_prep_job.mapping_id:INSERT', 'ml_training_prep_job.organization_id:INSERT',
        'ml_training_prep_job.policy_snapshot_checksum:INSERT',
        'ml_training_prep_job.profile_checksum:INSERT', 'ml_training_prep_job.requested_by:INSERT',
        'ml_training_prep_job.result:UPDATE', 'ml_training_prep_job.result_checksum:UPDATE',
        'ml_training_prep_job.started_at:UPDATE', 'ml_training_prep_job.status:UPDATE',
        'ml_training_prep_job.updated_at:UPDATE', 'user_role.role:SELECT', 'user_role.user_id:SELECT'];
    actual text[];
BEGIN
    -- a. exactly ten SECURITY DEFINER functions in all user schemas, all of them ours.
    SELECT array_agg(p.oid::regprocedure::text ORDER BY p.oid::regprocedure::text COLLATE "C") INTO actual
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_%';
    IF NOT coalesce(actual @> expected_functions AND actual <@ expected_functions AND cardinality(actual) = 10, false) THEN
        RAISE EXCEPTION 'expected exactly the 10 AEGIS SECURITY DEFINER functions, found %', actual;
    END IF;

    -- b. no SECURITY DEFINER function owned by a superuser or by a role with LOGIN or an
    --    administrative attribute; all ten owned by aegis_function_owner.
    SELECT string_agg(p.oid::regprocedure::text || ' owned by ' || r.rolname, ', ') INTO bad
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace JOIN pg_roles r ON r.oid = p.proowner
     WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_%'
       AND (r.oid <> fo OR r.rolsuper OR r.rolcanlogin OR r.rolcreatedb OR r.rolcreaterole
            OR r.rolreplication OR r.rolbypassrls);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'SECURITY DEFINER functions with an unsafe owner: %', bad;
    END IF;

    -- c. safe search_path, exactly as pinned by 0013.
    SELECT string_agg(p.oid::regprocedure::text, ', ') INTO bad
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_%'
       AND p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, public, pg_temp'];
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'SECURITY DEFINER functions without search_path pg_catalog, public, pg_temp: %', bad;
    END IF;

    -- d. EXECUTE matrix unchanged: no PUBLIC (a NULL ACL would mean PUBLIC), no other grantee.
    IF EXISTS (SELECT 1 FROM pg_proc WHERE prosecdef AND proacl IS NULL
                AND oid::regprocedure::text = ANY (expected_functions)) THEN
        RAISE EXCEPTION 'a SECURITY DEFINER function has the default (PUBLIC) EXECUTE ACL';
    END IF;
    SELECT array_agg(e ORDER BY e COLLATE "C") INTO actual
      FROM (SELECT DISTINCT CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END
                            || ':' || p.proname AS e
              FROM pg_proc p, aclexplode(p.proacl) a
             WHERE p.prosecdef AND p.oid::regprocedure::text = ANY (expected_functions)
               AND a.grantee <> p.proowner) s;
    IF NOT coalesce(actual @> expected_execute AND actual <@ expected_execute AND cardinality(actual) = cardinality(expected_execute), false) THEN
        RAISE EXCEPTION 'EXECUTE matrix changed: %', actual;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_proc p, aclexplode(p.proacl) a
                WHERE p.prosecdef AND a.grantee <> p.proowner AND a.privilege_type <> 'EXECUTE') THEN
        RAISE EXCEPTION 'unexpected function privilege type';
    END IF;

    -- e. the role: attributes and memberships re-read from the catalog.
    IF EXISTS (SELECT 1 FROM pg_authid WHERE oid = fo
                AND (rolsuper OR rolcanlogin OR rolcreatedb OR rolcreaterole OR rolreplication
                     OR rolbypassrls OR rolinherit OR rolpassword IS NOT NULL))
       OR EXISTS (SELECT 1 FROM pg_auth_members WHERE roleid = fo OR member = fo) THEN
        RAISE EXCEPTION 'aegis_function_owner has an unexpected attribute or membership';
    END IF;
    IF pg_has_role('aegis_app', fo, 'MEMBER') OR pg_has_role('aegis_worker', fo, 'MEMBER') THEN
        RAISE EXCEPTION 'aegis_app or aegis_worker can SET ROLE aegis_function_owner';
    END IF;

    -- f. no TEMPORARY, no CREATE, owns neither the database nor schema public nor anything
    --    except the ten functions.
    IF has_database_privilege(fo, current_database(), 'TEMPORARY')
       OR has_database_privilege(fo, current_database(), 'CREATE')
       OR has_schema_privilege(fo, 'public', 'CREATE') THEN
        RAISE EXCEPTION 'aegis_function_owner has TEMPORARY or CREATE';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_database WHERE datdba = fo)
       OR EXISTS (SELECT 1 FROM pg_namespace WHERE nspowner = fo)
       OR EXISTS (SELECT 1 FROM pg_class WHERE relowner = fo)
       OR EXISTS (SELECT 1 FROM pg_type WHERE typowner = fo)
       OR EXISTS (SELECT 1 FROM pg_default_acl WHERE defaclrole = fo)
       OR (SELECT count(*) FROM pg_proc WHERE proowner = fo) <> 10 THEN
        RAISE EXCEPTION 'aegis_function_owner owns objects other than the 10 functions';
    END IF;

    -- g. exact privilege set: table ACLs, column ACLs, and nothing on sequences, schemas,
    --    other functions, the database or anything else (shared dependencies).
    SELECT array_agg(e ORDER BY e COLLATE "C") INTO actual
      FROM (SELECT c.relname || ':' || a.privilege_type AS e
              FROM pg_class c, aclexplode(c.relacl) a WHERE a.grantee = fo) s;
    IF NOT coalesce(actual @> expected_table_acl AND actual <@ expected_table_acl AND cardinality(actual) = cardinality(expected_table_acl), false) THEN
        RAISE EXCEPTION 'unexpected table privileges of aegis_function_owner: %', actual;
    END IF;
    SELECT array_agg(e ORDER BY e COLLATE "C") INTO actual
      FROM (SELECT c.relname || '.' || att.attname || ':' || a.privilege_type AS e
              FROM pg_attribute att JOIN pg_class c ON c.oid = att.attrelid, aclexplode(att.attacl) a
             WHERE a.grantee = fo) s;
    IF NOT coalesce(actual @> expected_column_acl AND actual <@ expected_column_acl AND cardinality(actual) = cardinality(expected_column_acl), false) THEN
        RAISE EXCEPTION 'unexpected column privileges of aegis_function_owner: %', actual;
    END IF;
    -- (other databases of the cluster are not inspected: a restore-verification copy
    --  legitimately carries the same grants.)
    IF EXISTS (SELECT 1 FROM pg_shdepend d
                WHERE d.refclassid = 'pg_authid'::regclass AND d.refobjid = fo AND d.deptype = 'a'
                  AND (d.dbid = 0 OR (d.dbid = (SELECT oid FROM pg_database WHERE datname = current_database())
                                      AND d.classid <> 'pg_class'::regclass)))
       OR EXISTS (SELECT 1 FROM pg_database d, aclexplode(d.datacl) a WHERE a.grantee = fo)
       OR EXISTS (SELECT 1 FROM pg_namespace n, aclexplode(n.nspacl) a WHERE a.grantee = fo)
       OR EXISTS (SELECT 1 FROM pg_proc p, aclexplode(p.proacl) a WHERE a.grantee = fo AND p.proowner <> fo)
       OR EXISTS (SELECT 1 FROM pg_type t, aclexplode(t.typacl) a WHERE a.grantee = fo) THEN
        RAISE EXCEPTION 'aegis_function_owner holds privileges outside the expected tables';
    END IF;
    IF has_table_privilege('aegis_function_owner', 'ml_training_run', 'SELECT,INSERT,UPDATE,DELETE')
       OR has_table_privilege('aegis_function_owner', 'app_user', 'INSERT,UPDATE,DELETE')
       OR has_column_privilege('aegis_function_owner', 'app_user', 'password_hash', 'SELECT')
       OR has_table_privilege('aegis_function_owner', 'audit_event', 'UPDATE,DELETE,TRUNCATE')
       OR has_table_privilege('aegis_function_owner', 'ml_training_prep_job', 'DELETE,TRUNCATE') THEN
        RAISE EXCEPTION 'aegis_function_owner holds a forbidden privilege';
    END IF;

    -- h. 0012/0013 invariants still hold: worker without table privileges, no TEMP/CREATE.
    IF EXISTS (SELECT 1 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'S')
                  AND (has_table_privilege('aegis_worker', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
                       OR (c.relkind = 'S' AND has_sequence_privilege('aegis_worker', c.oid, 'USAGE,SELECT,UPDATE')))) THEN
        RAISE EXCEPTION 'aegis_worker gained a table or sequence privilege';
    END IF;
    IF has_database_privilege('aegis_app', current_database(), 'TEMPORARY')
       OR has_database_privilege('aegis_worker', current_database(), 'TEMPORARY')
       OR has_schema_privilege('aegis_app', 'public', 'CREATE')
       OR has_schema_privilege('aegis_worker', 'public', 'CREATE') THEN
        RAISE EXCEPTION 'aegis_app or aegis_worker regained TEMPORARY or CREATE';
    END IF;
END $$;

INSERT INTO schema_migrations (version, description)
VALUES ('0014', 'V14.6b.2 security hardening: SECURITY DEFINER functions owned by NOLOGIN non-superuser aegis_function_owner')
ON CONFLICT (version) DO NOTHING;

COMMIT;
