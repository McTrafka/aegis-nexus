-- V14.6b.2 security hardening 0.16.2 (migration 0014): read-only catalog checks.
-- Only system catalogs and two counters are queried; nothing is created or changed
-- (READ ONLY transaction, rolled back). Output: function signatures, owners and their
-- attributes, search_path, EXECUTE grantees, privilege flags and counts. No data rows.
--
--   psql -X -q -v ON_ERROR_STOP=1 -f scripts/v14_6b2_security_checks.sql
--   psql ... -v report_only=1 -f scripts/v14_6b2_security_checks.sql   (report, no assertion)
--
-- Variables (optional):
--   report_only       1 = print the report and stop (for a server that is not yet patched)
--   worker_login      0 = aegis_worker must be NOLOGIN without sessions (default, until C4)
--                     1 = LOGIN allowed (after C4)
--   expect_prep_jobs  expected number of prepare jobs (default 0, until C4); -1 = do not check
--
-- Every check is dynamic: SECURITY DEFINER functions are read from pg_proc in every
-- non-system schema, owners from pg_roles, grants from aclexplode(), so a new function,
-- a new owner or a new grantee fails the checks even if nobody added it here.
-- The V14.6b.1 checks (scripts/v14_6b1_security_checks.sql) stay valid and are run too.
-- Issue #93: with migration 0017 registered the expected set is the 0017 set (17 SECURITY DEFINER
-- functions: the ten of 0014 plus seven ml_train_job_* functions, their EXECUTE grants and the additional
-- privileges of aegis_function_owner listed below); without 0017 it is exactly the 0014 set.

\set ON_ERROR_STOP 1
\if :{?report_only}
\else
\set report_only 0
\endif
\if :{?worker_login}
\else
\set worker_login 0
\endif
\if :{?expect_prep_jobs}
\else
\set expect_prep_jobs 0
\endif

BEGIN TRANSACTION READ ONLY;
SELECT set_config('aegis.report_only', :'report_only', true),
       set_config('aegis.worker_login', :'worker_login', true),
       set_config('aegis.expect_prep_jobs', :'expect_prep_jobs', true) \gset aegis_cfg_

\echo '--- SECURITY DEFINER functions (all non-system schemas): owner, owner attributes, search_path, EXECUTE'
SELECT n.nspname AS schema,
       p.oid::regprocedure AS function,
       r.rolname AS owner,
       concat_ws(',', CASE WHEN r.rolsuper THEN 'SUPERUSER' END, CASE WHEN r.rolcanlogin THEN 'LOGIN' END,
                 CASE WHEN r.rolcreatedb THEN 'CREATEDB' END, CASE WHEN r.rolcreaterole THEN 'CREATEROLE' END,
                 CASE WHEN r.rolreplication THEN 'REPLICATION' END, CASE WHEN r.rolbypassrls THEN 'BYPASSRLS' END)
           AS owner_attributes,
       coalesce((SELECT substr(c, 13) FROM unnest(p.proconfig) c WHERE c LIKE 'search_path=%'), '<none>') AS search_path,
       CASE WHEN p.proacl IS NULL THEN 'PUBLIC (default)'
            ELSE coalesce((SELECT string_agg(g, ',' ORDER BY g)
                             FROM (SELECT CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END AS g
                                     FROM aclexplode(p.proacl) a WHERE a.grantee <> p.proowner) x), '-') END AS execute
  FROM pg_proc p
  JOIN pg_namespace n ON n.oid = p.pronamespace
  JOIN pg_roles r ON r.oid = p.proowner
 WHERE p.prosecdef
   AND n.nspname NOT IN ('pg_catalog', 'information_schema')
   AND n.nspname NOT LIKE 'pg\_%'
 ORDER BY n.nspname, p.proname;

\echo '--- roles (attributes and memberships)'
SELECT r.rolname, r.rolsuper, r.rolcanlogin, r.rolinherit, r.rolcreatedb, r.rolcreaterole, r.rolreplication,
       r.rolbypassrls,
       (SELECT string_agg(g.rolname, ',' ORDER BY g.rolname) FROM pg_auth_members m JOIN pg_roles g ON g.oid = m.roleid
         WHERE m.member = r.oid) AS member_of,
       (SELECT string_agg(u.rolname, ',' ORDER BY u.rolname) FROM pg_auth_members m JOIN pg_roles u ON u.oid = m.member
         WHERE m.roleid = r.oid) AS members
  FROM pg_roles r
 WHERE r.rolname IN ('aegis_function_owner', 'aegis_app', 'aegis_worker', current_user)
 ORDER BY r.rolname;

\echo '--- database and schema privileges (PUBLIC, aegis_app, aegis_worker, aegis_function_owner)'
SELECT r.role,
       CASE WHEN r.role = 'PUBLIC'
            THEN EXISTS (SELECT 1 FROM pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a
                          WHERE d.datname = current_database() AND a.grantee = 0 AND a.privilege_type = 'TEMPORARY')
            ELSE has_database_privilege(r.role, current_database(), 'TEMPORARY') END AS db_temp,
       CASE WHEN r.role = 'PUBLIC'
            THEN EXISTS (SELECT 1 FROM pg_namespace n, aclexplode(coalesce(n.nspacl, acldefault('n', n.nspowner))) a
                          WHERE n.nspname = 'public' AND a.grantee = 0 AND a.privilege_type = 'CREATE')
            ELSE has_schema_privilege(r.role, 'public', 'CREATE') END AS public_create
  FROM (VALUES ('PUBLIC'), ('aegis_app'), ('aegis_worker'), ('aegis_function_owner')) AS r(role)
 WHERE r.role = 'PUBLIC' OR EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r.role);

\echo '--- aegis_function_owner: table and column privileges (counts per table)'
SELECT c.relname AS "table",
       string_agg(DISTINCT a.privilege_type || CASE WHEN att.attnum IS NULL THEN '(all)' ELSE '' END, ',') AS privileges,
       count(DISTINCT att.attnum) AS columns
  FROM pg_class c
  LEFT JOIN LATERAL (SELECT NULL::int2 AS attnum, x.* FROM aclexplode(c.relacl) x
                     UNION ALL
                     SELECT t.attnum, y.* FROM pg_attribute t, aclexplode(t.attacl) y WHERE t.attrelid = c.oid) a ON true
  LEFT JOIN pg_attribute att ON att.attrelid = c.oid AND att.attnum = a.attnum
 WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_function_owner')
   AND a.grantee = (SELECT oid FROM pg_roles WHERE rolname = 'aegis_function_owner')
 GROUP BY c.relname
 ORDER BY c.relname;

\echo '--- migrations, sessions, queue and training (counts only)'
SELECT (SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations WHERE version >= '0012') AS migrations_from_0012,
       (SELECT coalesce((SELECT rolcanlogin::text FROM pg_roles WHERE rolname = 'aegis_worker'), 'absent')) AS worker_login,
       (SELECT count(*) FROM pg_stat_activity WHERE usename = 'aegis_worker') AS worker_sessions,
       (SELECT count(*) FROM ml_training_run) AS ml_training_run,
       (CASE WHEN to_regclass('public.ml_training_prep_job') IS NULL THEN NULL
             ELSE (xpath('/row/c/text()', query_to_xml('SELECT count(*) AS c FROM ml_training_prep_job', false, true, '')))[1]::text::bigint
        END) AS prepare_jobs;

\if :report_only
ROLLBACK;
\echo 'V14.6b.2 security report (no assertions)'
\quit
\endif

\echo '--- assertions'
DO $$
DECLARE
    fo oid;
    bad text;
    n bigint;
    expected_execute text[] := ARRAY[
        'aegis_app:ml_feature_mapping_revoke', 'aegis_app:ml_prep_job_cancel', 'aegis_app:ml_prep_job_enqueue',
        'aegis_app:ml_prep_job_reap', 'aegis_worker:ml_prep_job_claim', 'aegis_worker:ml_prep_job_complete',
        'aegis_worker:ml_prep_job_fail', 'aegis_worker:ml_prep_job_heartbeat', 'aegis_worker:ml_prep_job_input',
        'aegis_worker:ml_prep_job_reap'];
    actual text[];
    has_0017 boolean := EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0017');
    expected_definer integer := 10;
    owner_tables text[] := ARRAY['ml_training_prep_job', 'ml_dataset_provenance'];
    owner_executes text[] := ARRAY[]::text[];
BEGIN
    IF has_0017 THEN
        expected_definer := 17;
        expected_execute := expected_execute || ARRAY[
            'aegis_app:ml_train_job_enqueue', 'aegis_app:ml_train_job_reap', 'aegis_worker:ml_train_job_claim',
            'aegis_worker:ml_train_job_complete', 'aegis_worker:ml_train_job_fail',
            'aegis_worker:ml_train_job_heartbeat', 'aegis_worker:ml_train_job_input', 'aegis_worker:ml_train_job_reap'];
        owner_tables := owner_tables || ARRAY['ml_training_run', 'dataset_use_grant', 'ml_external_training_switch'];
        owner_executes := ARRAY['dataset_use_allowed', 'ml_external_training_enabled', 'ml_experimental_training_blockers',
                                'ml_mode_training_blockers', 'ml_policy_input', 'ml_train_job_audit'];
    END IF;
    IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0014') THEN
        RAISE EXCEPTION 'CHECK FAILED: migration 0014 is not registered';
    END IF;
    SELECT oid INTO fo FROM pg_roles WHERE rolname = 'aegis_function_owner';
    IF fo IS NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: role aegis_function_owner is missing';
    END IF;

    -- 1. SECURITY DEFINER functions: count, owner, owner attributes, search_path.
    SELECT count(*) INTO n FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace
     WHERE p.prosecdef AND ns.nspname NOT IN ('pg_catalog', 'information_schema') AND ns.nspname NOT LIKE 'pg\_%';
    IF n <> expected_definer THEN
        RAISE EXCEPTION 'CHECK FAILED: expected % SECURITY DEFINER functions, found %', expected_definer, n;
    END IF;
    SELECT string_agg(p.oid::regprocedure::text || ' (owner ' || r.rolname || ')', ', ') INTO bad
      FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace JOIN pg_roles r ON r.oid = p.proowner
     WHERE p.prosecdef AND ns.nspname NOT IN ('pg_catalog', 'information_schema') AND ns.nspname NOT LIKE 'pg\_%'
       AND (r.rolsuper OR r.rolcanlogin OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls);
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: SECURITY DEFINER functions owned by a superuser or a role with LOGIN/administrative attributes: %', bad;
    END IF;
    SELECT string_agg(p.oid::regprocedure::text || ' (owner ' || pg_get_userbyid(p.proowner) || ')', ', ') INTO bad
      FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace
     WHERE p.prosecdef AND ns.nspname NOT IN ('pg_catalog', 'information_schema') AND ns.nspname NOT LIKE 'pg\_%'
       AND p.proowner <> fo;
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: SECURITY DEFINER functions not owned by aegis_function_owner: %', bad;
    END IF;
    SELECT string_agg(p.oid::regprocedure::text, ', ') INTO bad
      FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace
     WHERE p.prosecdef AND ns.nspname NOT IN ('pg_catalog', 'information_schema') AND ns.nspname NOT LIKE 'pg\_%'
       AND p.proconfig IS DISTINCT FROM ARRAY['search_path=pg_catalog, public, pg_temp'];
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: SECURITY DEFINER functions without search_path pg_catalog, public, pg_temp: %', bad;
    END IF;
    RAISE NOTICE 'PASS: % SECURITY DEFINER functions, owner aegis_function_owner (not superuser, NOLOGIN, no administrative attribute), search_path pg_catalog, public, pg_temp', expected_definer;

    -- 2. EXECUTE matrix (no PUBLIC, no default ACL, no other grantee).
    IF EXISTS (SELECT 1 FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace
                WHERE p.prosecdef AND p.proacl IS NULL
                  AND ns.nspname NOT IN ('pg_catalog', 'information_schema') AND ns.nspname NOT LIKE 'pg\_%') THEN
        RAISE EXCEPTION 'CHECK FAILED: a SECURITY DEFINER function has the default ACL (EXECUTE for PUBLIC)';
    END IF;
    SELECT array_agg(e ORDER BY e COLLATE "C") INTO actual
      FROM (SELECT DISTINCT CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END
                            || ':' || p.proname AS e
              FROM pg_proc p JOIN pg_namespace ns ON ns.oid = p.pronamespace, aclexplode(p.proacl) a
             WHERE p.prosecdef AND a.grantee <> p.proowner
               AND ns.nspname NOT IN ('pg_catalog', 'information_schema') AND ns.nspname NOT LIKE 'pg\_%') s;
    IF NOT coalesce(actual @> expected_execute AND actual <@ expected_execute
                    AND cardinality(actual) = cardinality(expected_execute), false) THEN
        RAISE EXCEPTION 'CHECK FAILED: EXECUTE matrix differs: %', actual;
    END IF;
    IF has_0017 THEN
        RAISE NOTICE 'PASS: EXECUTE matrix of 0017 (aegis_app 6 functions, aegis_worker 12 functions, no PUBLIC)';
    ELSE
        RAISE NOTICE 'PASS: EXECUTE matrix unchanged (aegis_app 4 functions, aegis_worker 6 functions, no PUBLIC)';
    END IF;

    -- 3. The owner role itself.
    IF EXISTS (SELECT 1 FROM pg_roles WHERE oid = fo
                AND (rolsuper OR rolcanlogin OR rolinherit OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls))
       OR EXISTS (SELECT 1 FROM pg_auth_members WHERE roleid = fo OR member = fo) THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_function_owner has an attribute or a membership';
    END IF;
    IF pg_has_role('aegis_app', fo, 'MEMBER') OR pg_has_role('aegis_worker', fo, 'MEMBER') THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_app or aegis_worker can SET ROLE aegis_function_owner';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_database WHERE datdba = fo) OR EXISTS (SELECT 1 FROM pg_namespace WHERE nspowner = fo)
       OR EXISTS (SELECT 1 FROM pg_class WHERE relowner = fo) OR EXISTS (SELECT 1 FROM pg_type WHERE typowner = fo)
       OR (SELECT count(*) FROM pg_proc WHERE proowner = fo) <> expected_definer THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_function_owner owns objects other than the % functions', expected_definer;
    END IF;
    IF EXISTS (SELECT 1 FROM pg_class c, aclexplode(c.relacl) a
                WHERE a.grantee = fo AND (a.privilege_type <> 'SELECT' OR c.relname <> ALL (owner_tables)))
       OR EXISTS (SELECT 1 FROM pg_attribute t JOIN pg_class c ON c.oid = t.attrelid, aclexplode(t.attacl) a
                   WHERE a.grantee = fo AND a.privilege_type NOT IN ('SELECT', 'INSERT', 'UPDATE'))
       OR has_table_privilege(fo, 'ml_training_run', CASE WHEN has_0017 THEN 'DELETE,TRUNCATE' ELSE 'SELECT,INSERT,UPDATE,DELETE' END)
       OR has_column_privilege(fo, 'app_user', 'password_hash', 'SELECT')
       OR has_table_privilege(fo, 'audit_event', 'UPDATE,DELETE,TRUNCATE')
       OR has_table_privilege(fo, 'ml_training_prep_job', 'DELETE,TRUNCATE')
       OR EXISTS (SELECT 1 FROM pg_namespace ns, aclexplode(ns.nspacl) a WHERE a.grantee = fo)
       OR EXISTS (SELECT 1 FROM pg_database d, aclexplode(d.datacl) a WHERE a.grantee = fo)
       OR EXISTS (SELECT 1 FROM pg_proc p, aclexplode(p.proacl) a
                   WHERE a.grantee = fo AND p.proowner <> fo AND p.proname <> ALL (owner_executes)) THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_function_owner holds a privilege outside the % set',
            CASE WHEN has_0017 THEN '0017' ELSE '0014' END;
    END IF;
    RAISE NOTICE 'PASS: aegis_function_owner NOLOGIN NOINHERIT, no membership, owns only the % functions, privileges within the % set',
        expected_definer, CASE WHEN has_0017 THEN '0017' ELSE '0014' END;

    -- 4. TEMPORARY / CREATE for PUBLIC and all three roles; CONNECT for aegis_app.
    IF EXISTS (SELECT 1 FROM pg_database d, aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a
                WHERE d.datname = current_database() AND a.grantee = 0 AND a.privilege_type = 'TEMPORARY')
       OR EXISTS (SELECT 1 FROM pg_namespace ns, aclexplode(coalesce(ns.nspacl, acldefault('n', ns.nspowner))) a
                   WHERE ns.nspname = 'public' AND a.grantee = 0 AND a.privilege_type = 'CREATE') THEN
        RAISE EXCEPTION 'CHECK FAILED: PUBLIC has TEMPORARY on the database or CREATE on schema public';
    END IF;
    SELECT string_agg(r, ', ') INTO bad
      FROM unnest(ARRAY['aegis_app', 'aegis_worker', 'aegis_function_owner']) r
     WHERE has_database_privilege(r, current_database(), 'TEMPORARY') OR has_schema_privilege(r, 'public', 'CREATE');
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: TEMPORARY or CREATE for %', bad;
    END IF;
    IF NOT has_database_privilege('aegis_app', current_database(), 'CONNECT') THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_app has no CONNECT';
    END IF;
    RAISE NOTICE 'PASS: no TEMPORARY and no CREATE on public for PUBLIC, aegis_app, aegis_worker, aegis_function_owner; aegis_app keeps CONNECT';

    -- 5. Worker: no table or sequence privilege; NOLOGIN until C4; queue and training.
    SELECT string_agg(c.relname, ', ') INTO bad
      FROM pg_class c JOIN pg_namespace ns ON ns.oid = c.relnamespace
     WHERE ns.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'S')
       AND (has_table_privilege('aegis_worker', c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER')
            OR (c.relkind = 'S' AND has_sequence_privilege('aegis_worker', c.oid, 'USAGE,SELECT,UPDATE')));
    IF bad IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker has privileges on %', bad;
    END IF;
    IF current_setting('aegis.worker_login') = '0' THEN
        IF (SELECT rolcanlogin FROM pg_roles WHERE rolname = 'aegis_worker')
           OR EXISTS (SELECT 1 FROM pg_stat_activity WHERE usename = 'aegis_worker') THEN
            RAISE EXCEPTION 'CHECK FAILED: aegis_worker must be NOLOGIN without sessions until C4';
        END IF;
    END IF;
    SELECT count(*) INTO n FROM ml_training_run;
    IF n <> 0 THEN
        RAISE EXCEPTION 'CHECK FAILED: ml_training_run has % rows', n;
    END IF;
    IF current_setting('aegis.expect_prep_jobs')::int >= 0 THEN
        SELECT count(*) INTO n FROM ml_training_prep_job;
        IF n <> current_setting('aegis.expect_prep_jobs')::int THEN
            RAISE EXCEPTION 'CHECK FAILED: % prepare jobs, expected %', n, current_setting('aegis.expect_prep_jobs');
        END IF;
    END IF;
    RAISE NOTICE 'PASS: aegis_worker without table privileges, %; ml_training_run = 0; prepare jobs %',
        CASE WHEN current_setting('aegis.worker_login') = '0' THEN 'NOLOGIN, no sessions' ELSE 'login allowed (C4)' END,
        CASE WHEN current_setting('aegis.expect_prep_jobs')::int >= 0
             THEN '= ' || current_setting('aegis.expect_prep_jobs') ELSE 'not checked' END;
END $$;

ROLLBACK;
\echo 'V14.6b.2 security checks: PASS'
