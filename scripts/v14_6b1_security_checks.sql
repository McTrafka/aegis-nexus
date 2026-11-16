-- V14.6b security hotfix 0.16.1 (migration 0013): read-only catalog checks.
-- Only system catalogs are queried; no temporary object is created, nothing is
-- changed (READ ONLY transaction, rolled back). Output: function signatures,
-- owners, search_path settings, privilege flags and counts. No data rows.
--
--   psql -X -q -v ON_ERROR_STOP=1 -f scripts/v14_6b1_security_checks.sql
--   psql ... -v report_only=1 -f scripts/v14_6b1_security_checks.sql   (report, no assertion)
--
-- Variables (optional):
--   report_only   1 = print the report and stop (for a server that is not yet patched)
--   worker_login  0 = aegis_worker must be NOLOGIN without sessions (default, until C4)
--                 1 = LOGIN allowed (after C4)
--
-- The function list is read from the catalog (every SECURITY DEFINER function in
-- every non-system schema), so a new unsafe function fails the checks even if
-- nobody remembered to add it here.

\set ON_ERROR_STOP 1
\if :{?report_only}
\else
\set report_only 0
\endif
\if :{?worker_login}
\else
\set worker_login 0
\endif

BEGIN TRANSACTION READ ONLY;
SELECT set_config('aegis.report_only', :'report_only', true),
       set_config('aegis.worker_login', :'worker_login', true) \gset aegis_cfg_

\echo '--- SECURITY DEFINER functions (all non-system schemas): owner and search_path'
SELECT n.nspname AS schema,
       p.oid::regprocedure AS function,
       pg_get_userbyid(p.proowner) AS owner,
       coalesce((SELECT substr(c, 13) FROM unnest(p.proconfig) c WHERE c LIKE 'search_path=%'), '<none>') AS search_path,
       coalesce((SELECT c ~ ',\s*pg_temp\s*$' FROM unnest(p.proconfig) c WHERE c LIKE 'search_path=%'), false)
           AS pg_temp_last
  FROM pg_proc p
  JOIN pg_namespace n ON n.oid = p.pronamespace
 WHERE p.prosecdef
   AND n.nspname NOT IN ('pg_catalog', 'information_schema')
   AND n.nspname NOT LIKE 'pg\_%'
 ORDER BY n.nspname, p.proname;

\echo '--- database and schema privileges (PUBLIC, aegis_app, aegis_worker)'
SELECT r.role,
       CASE WHEN r.role = 'PUBLIC'
            THEN EXISTS (SELECT 1 FROM pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a
                          WHERE d.datname = current_database() AND a.grantee = 0 AND a.privilege_type = 'TEMPORARY')
            ELSE has_database_privilege(r.role, current_database(), 'TEMPORARY') END AS db_temp,
       CASE WHEN r.role = 'PUBLIC'
            THEN EXISTS (SELECT 1 FROM pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a
                          WHERE d.datname = current_database() AND a.grantee = 0 AND a.privilege_type = 'CONNECT')
            ELSE has_database_privilege(r.role, current_database(), 'CONNECT') END AS db_connect,
       CASE WHEN r.role = 'PUBLIC'
            THEN EXISTS (SELECT 1 FROM pg_namespace n, aclexplode(coalesce(n.nspacl, acldefault('n', n.nspowner))) a
                          WHERE n.nspname = 'public' AND a.grantee = 0 AND a.privilege_type = 'CREATE')
            ELSE has_schema_privilege(r.role, 'public', 'CREATE') END AS public_create
  FROM (VALUES ('PUBLIC'), ('aegis_app'), ('aegis_worker')) AS r(role)
 WHERE r.role = 'PUBLIC' OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r.role);

\echo '--- roles, sessions, queue and training (counts only)'
SELECT (SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations WHERE version >= '0011') AS migrations_from_0011,
       (SELECT coalesce((SELECT rolcanlogin::text FROM pg_roles WHERE rolname = 'aegis_worker'), 'absent')) AS worker_login,
       (SELECT count(*) FROM pg_stat_activity WHERE usename = 'aegis_worker') AS worker_sessions,
       (SELECT count(*) FROM ml_training_run) AS ml_training_run,
       (CASE WHEN to_regclass('public.ml_training_prep_job') IS NULL THEN NULL
             ELSE (xpath('/row/c/text()', query_to_xml('SELECT count(*) AS c FROM ml_training_prep_job', false, true, '')))[1]::text::bigint
        END) AS prepare_jobs;

\if :report_only
ROLLBACK;
\echo 'V14.6b.1 security report (no assertions)'
\quit
\endif

\echo '--- assertions'
DO $$
DECLARE
    unsafe text;
    temp_roles text;
    create_roles text;
    n bigint;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0013') THEN
        RAISE EXCEPTION 'CHECK FAILED: migration 0013 is not registered';
    END IF;
    SELECT string_agg(p.oid::regprocedure::text, ', ') INTO unsafe
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE p.prosecdef
       AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_%'
       AND NOT EXISTS (SELECT 1 FROM unnest(coalesce(p.proconfig, '{}'::text[])) c
                        WHERE c ~ '^search_path=' AND c ~ ',\s*pg_temp\s*$');
    IF unsafe IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: SECURITY DEFINER functions without pg_temp last: %', unsafe;
    END IF;
    -- A search_path must not name pg_temp anywhere but at the end, nor a user-writable schema.
    SELECT string_agg(p.oid::regprocedure::text, ', ') INTO unsafe
      FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace, unnest(p.proconfig) c
     WHERE p.prosecdef AND n.nspname = 'public' AND c LIKE 'search_path=%'
       AND substr(c, 13) <> 'pg_catalog, public, pg_temp';
    IF unsafe IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: unexpected search_path on %', unsafe;
    END IF;
    RAISE NOTICE 'PASS: % SECURITY DEFINER functions, all with search_path pg_catalog, public, pg_temp',
        (SELECT count(*) FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
          WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\_%');

    SELECT string_agg(r, ', ') INTO temp_roles
      FROM unnest(ARRAY['aegis_app', 'aegis_worker']) r
     WHERE has_database_privilege(r, current_database(), 'TEMPORARY');
    IF temp_roles IS NOT NULL
       OR EXISTS (SELECT 1 FROM pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a
                   WHERE d.datname = current_database() AND a.grantee = 0 AND a.privilege_type = 'TEMPORARY') THEN
        RAISE EXCEPTION 'CHECK FAILED: TEMPORARY on the database for %', coalesce(temp_roles, 'PUBLIC');
    END IF;
    IF NOT has_database_privilege('aegis_app', current_database(), 'CONNECT') THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_app has no CONNECT';
    END IF;
    SELECT string_agg(r, ', ') INTO create_roles
      FROM unnest(ARRAY['aegis_app', 'aegis_worker']) r
     WHERE has_schema_privilege(r, 'public', 'CREATE');
    IF create_roles IS NOT NULL
       OR EXISTS (SELECT 1 FROM pg_namespace ns, aclexplode(coalesce(ns.nspacl, acldefault('n', ns.nspowner))) a
                   WHERE ns.nspname = 'public' AND a.grantee = 0 AND a.privilege_type = 'CREATE') THEN
        RAISE EXCEPTION 'CHECK FAILED: CREATE on schema public for %', coalesce(create_roles, 'PUBLIC');
    END IF;
    RAISE NOTICE 'PASS: no TEMPORARY and no CREATE on public for PUBLIC, aegis_app, aegis_worker; aegis_app keeps CONNECT';

    SELECT count(*) INTO n FROM ml_training_run;
    IF n <> 0 THEN
        RAISE EXCEPTION 'CHECK FAILED: ml_training_run has % rows', n;
    END IF;
    IF current_setting('aegis.worker_login') = '0' THEN
        IF (SELECT rolcanlogin FROM pg_roles WHERE rolname = 'aegis_worker')
           OR EXISTS (SELECT 1 FROM pg_stat_activity WHERE usename = 'aegis_worker') THEN
            RAISE EXCEPTION 'CHECK FAILED: aegis_worker must be NOLOGIN without sessions until C4';
        END IF;
    END IF;
    RAISE NOTICE 'PASS: ml_training_run = 0; aegis_worker %',
        CASE WHEN current_setting('aegis.worker_login') = '0' THEN 'NOLOGIN, no sessions' ELSE 'login allowed (C4)' END;
END $$;

ROLLBACK;
\echo 'V14.6b.1 security checks: PASS'
