-- V14.6b release checks after migration 0012 (read-only). Stage 2C, C0.2.
-- Prints identifiers, counts, role attributes and checksums only: never dataset
-- values, group values, passwords, keys or row content.
--
--   psql -v ON_ERROR_STOP=1 -X -q -f scripts/v14_6b_release_checks.sql
--   psql ... -v worker_login=1 -v expect_prep_jobs=any -f scripts/v14_6b_release_checks.sql
--
-- Variables (all optional):
--   min_approved      minimum number of approved external dataset versions (default 0)
--   worker_login      0 = aegis_worker must be NOLOGIN (C1, default); 1 = LOGIN with
--                     CONNECTION LIMIT 3 (after v14_6b_worker_activate.sh --enable)
--   expect_prep_jobs  exact number of rows in ml_training_prep_job (default 0, i.e. C1:
--                     nothing was prepared yet); "any" skips the count
--
-- The whole script runs in a READ ONLY transaction and changes nothing. Any failed
-- assertion aborts with "CHECK FAILED". External training stays disabled: the
-- ml_training_run guard of 0009 is checked and the table must be empty.

\set ON_ERROR_STOP 1
\if :{?min_approved}
\else
\set min_approved 0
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

SELECT set_config('aegis.min_approved', :'min_approved', true),
       set_config('aegis.worker_login', :'worker_login', true),
       set_config('aegis.expect_prep_jobs', :'expect_prep_jobs', true) \gset aegis_cfg_

\echo '--- schema_migrations'
DO $$
DECLARE missing text;
BEGIN
    SELECT string_agg(v, ',') INTO missing
      FROM unnest(ARRAY['0001','0002','0002-ml-foundation','0003-risk-response','0004',
                        '0005','0006','0007','0008','0009','0010','0011','0012']) AS v
     WHERE NOT EXISTS (SELECT 1 FROM schema_migrations s WHERE s.version = v);
    IF missing IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: migrations not registered: %', missing;
    END IF;
    RAISE NOTICE 'PASS: migrations 0001-0012 registered';
END $$;

\echo '--- role aegis_worker: attributes'
DO $$
DECLARE
    r pg_roles;
    expect_login boolean := current_setting('aegis.worker_login') = '1';
BEGIN
    SELECT * INTO r FROM pg_roles WHERE rolname = 'aegis_worker';
    IF NOT FOUND THEN
        RAISE EXCEPTION 'CHECK FAILED: role aegis_worker does not exist';
    END IF;
    IF r.rolsuper OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication OR r.rolbypassrls OR r.rolinherit THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker has elevated attributes (super/createdb/createrole/replication/bypassrls/inherit)';
    END IF;
    IF EXISTS (SELECT 1 FROM pg_auth_members WHERE member = r.oid) THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker is a member of another role';
    END IF;
    IF r.rolcanlogin <> expect_login THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker rolcanlogin = %, expected %', r.rolcanlogin, expect_login;
    END IF;
    IF expect_login AND r.rolconnlimit <> 3 THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker connection limit = %, expected 3', r.rolconnlimit;
    END IF;
    IF NOT expect_login AND EXISTS (SELECT 1 FROM pg_stat_activity WHERE usename = 'aegis_worker') THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker has open sessions while it must be NOLOGIN';
    END IF;
    RAISE NOTICE 'PASS: aegis_worker exists, %, no elevated attributes, no role membership',
        CASE WHEN expect_login THEN 'LOGIN, CONNECTION LIMIT 3' ELSE 'NOLOGIN, no sessions' END;
END $$;

\echo '--- role aegis_worker: no privilege on any table, column or sequence'
DO $$
DECLARE
    worker oid := (SELECT oid FROM pg_roles WHERE rolname = 'aegis_worker');
    relations text;
    columns text;
BEGIN
    -- Explicit grants to the role (tables, views, sequences in any schema).
    SELECT string_agg(DISTINCT c.relname || ':' || a.privilege_type, ',') INTO relations
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
      CROSS JOIN LATERAL aclexplode(c.relacl) a
     WHERE a.grantee = worker
       AND n.nspname NOT IN ('pg_catalog', 'information_schema');
    IF relations IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker holds relation privileges: %', relations;
    END IF;
    SELECT string_agg(DISTINCT c.relname || '.' || att.attname, ',') INTO columns
      FROM pg_attribute att
      JOIN pg_class c ON c.oid = att.attrelid
      CROSS JOIN LATERAL aclexplode(att.attacl) a
     WHERE a.grantee = worker;
    IF columns IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker holds column privileges: %', columns;
    END IF;
    -- Effective privileges (explicit or through PUBLIC) on every application table and sequence.
    SELECT string_agg(c.relname, ',' ORDER BY c.relname) INTO relations
      FROM pg_class c
      JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public'
       AND (   (c.relkind IN ('r', 'p', 'v', 'm', 'f')
                AND has_table_privilege(worker, c.oid, 'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'))
            OR (c.relkind = 'S' AND has_sequence_privilege(worker, c.oid, 'USAGE,SELECT,UPDATE')));
    IF relations IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker can access: %', relations;
    END IF;
    RAISE NOTICE 'PASS: aegis_worker has 0 table, column and sequence privileges';
END $$;

\echo '--- role aegis_worker: exactly the 6 lease functions (12 with migration 0017)'
DO $$
DECLARE
    worker oid := (SELECT oid FROM pg_roles WHERE rolname = 'aegis_worker');
    granted text;
    expected text := 'ml_prep_job_claim,ml_prep_job_complete,ml_prep_job_fail,ml_prep_job_heartbeat,'
                     'ml_prep_job_input,ml_prep_job_reap';
    leaked text;
BEGIN
    -- issue #93: with migration 0017 the worker also holds the six lease functions of experimental training
    IF EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0017') THEN
        expected := 'ml_prep_job_claim,ml_prep_job_complete,ml_prep_job_fail,ml_prep_job_heartbeat,'
                    'ml_prep_job_input,ml_prep_job_reap,ml_train_job_claim,ml_train_job_complete,ml_train_job_fail,'
                    'ml_train_job_heartbeat,ml_train_job_input,ml_train_job_reap';
    END IF;
    SELECT string_agg(p.proname, ',' ORDER BY p.proname) INTO granted
      FROM pg_proc p
      CROSS JOIN LATERAL aclexplode(p.proacl) a
     WHERE a.grantee = worker AND a.privilege_type = 'EXECUTE';
    IF granted IS DISTINCT FROM expected THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker EXECUTE grants are [%], expected [%]', granted, expected;
    END IF;
    -- The administrative queue functions stay closed to it (PUBLIC was revoked in 0012).
    SELECT string_agg(p.proname, ',') INTO leaked
      FROM pg_proc p
     WHERE p.proname IN ('ml_prep_job_enqueue', 'ml_prep_job_cancel', 'ml_prep_job_audit')
       AND has_function_privilege(worker, p.oid, 'EXECUTE');
    IF leaked IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_worker may execute %', leaked;
    END IF;
    -- Every lease function is SECURITY DEFINER with a pinned search_path.
    IF (SELECT count(*) FROM pg_proc p
         WHERE p.proname IN ('ml_prep_job_claim', 'ml_prep_job_complete', 'ml_prep_job_fail',
                             'ml_prep_job_heartbeat', 'ml_prep_job_input', 'ml_prep_job_reap')
           AND p.prosecdef
           AND EXISTS (SELECT 1 FROM unnest(p.proconfig) c WHERE c LIKE 'search_path=%')) <> 6 THEN
        RAISE EXCEPTION 'CHECK FAILED: lease functions are not all SECURITY DEFINER with a fixed search_path';
    END IF;
    RAISE NOTICE 'PASS: aegis_worker executes exactly % functions: %',
        CASE WHEN granted LIKE '%ml_train_job_%' THEN 12 ELSE 6 END, granted;
END $$;

\echo '--- prepare queue: guards and application privileges'
DO $$
BEGIN
    IF (SELECT count(*) FROM pg_trigger
         WHERE tgrelid = 'ml_training_prep_job'::regclass AND NOT tgisinternal AND tgenabled <> 'D') < 3 THEN
        RAISE EXCEPTION 'CHECK FAILED: ml_training_prep_job guard triggers are missing or disabled';
    END IF;
    IF NOT has_table_privilege('aegis_app', 'ml_training_prep_job', 'SELECT')
       OR has_table_privilege('aegis_app', 'ml_training_prep_job', 'INSERT')
       OR has_table_privilege('aegis_app', 'ml_training_prep_job', 'UPDATE')
       OR has_table_privilege('aegis_app', 'ml_training_prep_job', 'DELETE') THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_app must only SELECT ml_training_prep_job';
    END IF;
    RAISE NOTICE 'PASS: queue guard triggers enabled; aegis_app reads the queue, no direct DML';
END $$;

\echo '--- prepare jobs (counts by status only)'
SELECT status::text AS status, count(*) AS jobs
  FROM ml_training_prep_job GROUP BY status ORDER BY status;

DO $$
DECLARE
    n bigint;
    expected text := current_setting('aegis.expect_prep_jobs');
BEGIN
    SELECT count(*) INTO n FROM ml_training_prep_job;
    IF expected <> 'any' AND n <> expected::bigint THEN
        RAISE EXCEPTION 'CHECK FAILED: ml_training_prep_job has % rows, expected %', n, expected;
    END IF;
    RAISE NOTICE 'PASS: ml_training_prep_job = % (expected %)', n, expected;
END $$;

\echo '--- external training stays disabled'
DO $$
DECLARE n bigint;
BEGIN
    IF has_table_privilege('aegis_app', 'ml_training_run', 'INSERT')
       OR has_table_privilege('aegis_app', 'ml_training_run', 'UPDATE')
       OR has_table_privilege('aegis_app', 'ml_training_run', 'DELETE') THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_app may write ml_training_run';
    END IF;
    IF (SELECT count(*) FROM pg_trigger
         WHERE tgrelid = 'ml_training_run'::regclass AND NOT tgisinternal AND tgenabled <> 'D'
           AND tgname IN ('trg_ml_training_run_eligibility', 'trg_ml_training_run_update_disabled')) <> 2 THEN
        RAISE EXCEPTION 'CHECK FAILED: ml_training_run guard triggers are missing or disabled';
    END IF;
    SELECT count(*) INTO n FROM ml_training_run;
    IF n <> 0 THEN
        RAISE EXCEPTION 'CHECK FAILED: ml_training_run has % rows', n;
    END IF;
    RAISE NOTICE 'PASS: ml_training_run not writable by aegis_app, guards enabled, 0 rows';
END $$;

\echo '--- approved external dataset versions and approved mappings (ids and checksums only)'
SELECT d.id AS dataset_version_id,
       d.version_no,
       coalesce(d.normalized_checksum, '-') AS normalized_checksum,
       (SELECT count(*) FROM ml_dataset_approval a
         WHERE a.dataset_version_id = d.id AND a.review_submission_id IS NOT NULL) AS approvals
  FROM ml_external_dataset_version d
 WHERE d.status = 'approved'
 ORDER BY d.created_at, d.id;

SELECT m.id AS mapping_id,
       m.dataset_version_id,
       btrim(m.mapping_checksum) AS mapping_checksum
  FROM ml_feature_mapping m
 WHERE m.status = 'approved'
 ORDER BY m.created_at, m.id;

DO $$
DECLARE n bigint;
BEGIN
    SELECT count(*) INTO n FROM ml_external_dataset_version WHERE status = 'approved';
    IF n < current_setting('aegis.min_approved')::int THEN
        RAISE EXCEPTION 'CHECK FAILED: % approved versions, expected at least %',
            n, current_setting('aegis.min_approved');
    END IF;
    RAISE NOTICE 'PASS: % approved external dataset versions (minimum %)', n, current_setting('aegis.min_approved');
END $$;

ROLLBACK;
\echo 'V14.6b release checks: PASS'
