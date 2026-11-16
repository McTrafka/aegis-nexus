-- V14.6b security hotfix 0.16.1: SECURITY DEFINER hardening. Forward-only.
--
-- The SECURITY DEFINER functions of 0009 and 0012 were created with
-- "SET search_path = pg_catalog, public". When pg_temp is not named explicitly,
-- PostgreSQL searches the session's temporary schema FIRST for tables, views and
-- types. Any role with TEMPORARY on the database (PUBLIC has it by default) could
-- therefore shadow an unqualified table such as ml_training_prep_job with a
-- temporary table and make a function running with the owner's rights read or
-- write the attacker's object (e.g. a forged lease accepted by
-- ml_prep_job_heartbeat).
--
-- This migration:
--   1. pins "pg_catalog, public, pg_temp" (pg_temp last) on every AEGIS SECURITY
--      DEFINER function; function bodies, privileges and owners are unchanged;
--   2. revokes TEMPORARY on this database from PUBLIC, aegis_app and aegis_worker
--      (CONNECT stays);
--   3. revokes CREATE on schema public from PUBLIC, aegis_app and aegis_worker
--      (already absent on PostgreSQL 15+; made explicit);
--   4. verifies the result catalog-wide: any SECURITY DEFINER function in schema
--      public whose search_path does not end with pg_temp aborts the migration.
-- No table, row, status, mapping, policy or formula is changed.
BEGIN;

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0012') THEN
        RAISE EXCEPTION '0013 requires migration 0012';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_app')
       OR NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_worker') THEN
        RAISE EXCEPTION '0013 requires the roles aegis_app and aegis_worker';
    END IF;
END $$;

-- 1. Safe search_path: pg_temp explicitly last.
ALTER FUNCTION ml_feature_mapping_revoke(uuid, uuid, text, text)
    SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION ml_prep_job_audit(ml_training_prep_job, uuid, text, text, text, text, text)
    SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION ml_prep_job_enqueue(uuid, uuid, uuid, uuid, text, jsonb, text, text)
    SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION ml_prep_job_cancel(uuid, uuid, uuid, text)
    SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION ml_prep_job_claim(text, integer)
    SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION ml_prep_job_heartbeat(uuid, uuid, integer)
    SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION ml_prep_job_complete(uuid, uuid, jsonb, text)
    SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION ml_prep_job_fail(uuid, uuid, text)
    SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION ml_prep_job_reap()
    SET search_path = pg_catalog, public, pg_temp;
ALTER FUNCTION ml_prep_job_input(uuid, uuid)
    SET search_path = pg_catalog, public, pg_temp;

-- 2. No temporary objects for the application roles (CONNECT is kept).
DO $$
BEGIN
    EXECUTE format('REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC, aegis_app, aegis_worker', current_database());
END $$;

-- 3. No objects in schema public for the application roles.
REVOKE CREATE ON SCHEMA public FROM PUBLIC, aegis_app, aegis_worker;

-- 4. Verification (catalog-wide, so a missed function cannot slip through).
DO $$
DECLARE
    unsafe text;
    temp_roles text;
    create_roles text;
BEGIN
    SELECT string_agg(p.oid::regprocedure::text, ', ' ORDER BY p.proname) INTO unsafe
      FROM pg_proc p
      JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'public'
       AND p.prosecdef
       AND NOT EXISTS (
           SELECT 1 FROM unnest(coalesce(p.proconfig, '{}'::text[])) c
            WHERE c ~ '^search_path=' AND c ~ ',\s*pg_temp\s*$');
    IF unsafe IS NOT NULL THEN
        RAISE EXCEPTION 'SECURITY DEFINER functions without pg_temp last: %', unsafe;
    END IF;
    IF (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public' AND p.prosecdef) <> 10 THEN
        RAISE EXCEPTION 'expected exactly 10 AEGIS SECURITY DEFINER functions';
    END IF;

    SELECT string_agg(r, ', ') INTO temp_roles
      FROM unnest(ARRAY['aegis_app', 'aegis_worker']) AS r
     WHERE has_database_privilege(r, current_database(), 'TEMPORARY');
    IF temp_roles IS NOT NULL
       OR EXISTS (SELECT 1 FROM pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a
                   WHERE d.datname = current_database() AND a.grantee = 0 AND a.privilege_type = 'TEMPORARY') THEN
        RAISE EXCEPTION 'TEMPORARY still granted: %', coalesce(temp_roles, 'PUBLIC');
    END IF;
    IF NOT has_database_privilege('aegis_app', current_database(), 'CONNECT') THEN
        RAISE EXCEPTION 'aegis_app lost CONNECT';
    END IF;

    SELECT string_agg(r, ', ') INTO create_roles
      FROM unnest(ARRAY['aegis_app', 'aegis_worker']) AS r
     WHERE has_schema_privilege(r, 'public', 'CREATE');
    IF create_roles IS NOT NULL
       OR EXISTS (SELECT 1 FROM pg_namespace n, aclexplode(coalesce(n.nspacl, acldefault('n', n.nspowner))) a
                   WHERE n.nspname = 'public' AND a.grantee = 0 AND a.privilege_type = 'CREATE') THEN
        RAISE EXCEPTION 'CREATE on schema public still granted: %', coalesce(create_roles, 'PUBLIC');
    END IF;
END $$;

INSERT INTO schema_migrations (version, description)
VALUES ('0013', 'V14.6b security hotfix: SECURITY DEFINER search_path with pg_temp last, no TEMP/CREATE for application roles')
ON CONFLICT (version) DO NOTHING;

COMMIT;
