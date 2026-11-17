-- V14.6b.2 tests: every SECURITY DEFINER function on its happy path and its refusals,
-- called as aegis_app / aegis_worker (SET ROLE from the superuser test session).
-- Prints only deterministic values (no UUIDs, no timestamps), so the output of a schema
-- with superuser-owned functions (0013) and one with aegis_function_owner (0014) can be
-- compared byte for byte. Used by test_v14_6b2_owner_hardening.py only.
\set VERBOSITY terse
\set O  '''aaaaaaaa-0000-4000-8000-000000000001'''
\set O2 '''aaaaaaaa-0000-4000-8000-000000000002'''
\set A1 '''bbbbbbbb-0000-4000-8000-000000000002'''
\set U  '''bbbbbbbb-0000-4000-8000-000000000001'''
\set X2 '''bbbbbbbb-0000-4000-8000-000000000005'''
\set V  '''dddddddd-0000-4000-8000-000000000001'''
\set MP '''88888888-0000-4000-8000-000000000001'''
\set PS '''dddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddddd'''
\set CC '''1111111111111111111111111111111111111111111111111111111111111111'''
\set RC '''2222222222222222222222222222222222222222222222222222222222222222'''
\pset tuples_only on
\pset format unaligned

\echo == 1 enqueue (app) / duplicate / cross-tenant / non-admin
SET ROLE aegis_app;
SELECT ml_prep_job_enqueue(:O, :V, :MP, :A1, :PS, '{"seed": 1}', :CC, 'corr-00001') AS job1 \gset
SELECT 'job1 status ' || status FROM ml_training_prep_job WHERE id = :'job1';
SELECT ml_prep_job_enqueue(:O, :V, :MP, :A1, :PS, '{"seed": 1}', :CC, 'corr-00002');
SELECT ml_prep_job_enqueue(:O, :V, :MP, :X2, :PS, '{"seed": 1}', :CC, 'corr-00003');
SELECT ml_prep_job_enqueue(:O, :V, :MP, :U, :PS, '{"seed": 1}', :CC, 'corr-00004');
SELECT ml_prep_job_enqueue(:O2, :V, :MP, :X2, :PS, '{"seed": 1}', :CC, 'corr-00005');
\echo == 2 cancel (app): other org false, right org true, again false
SELECT 'cancel other org ' || ml_prep_job_cancel(:'job1', :O2, :X2, 'corr-00006');
SELECT 'cancel ' || ml_prep_job_cancel(:'job1', :O, :A1, 'corr-00007');
SELECT 'cancel again ' || ml_prep_job_cancel(:'job1', :O, :A1, 'corr-00008');
\echo == 3 claim / heartbeat / input / complete (worker)
SELECT ml_prep_job_enqueue(:O, :V, :MP, :A1, :PS, '{"seed": 2}', :CC, 'corr-00009') AS job2 \gset
RESET ROLE; SET ROLE aegis_worker;
SELECT 'claim bad params'; SELECT * FROM ml_prep_job_claim('w', 5);
SELECT job_id AS c_job, lease_token AS c_tok FROM ml_prep_job_claim('w1', 60) \gset
SELECT 'claimed job2 ' || (:'c_job' = :'job2');
SELECT 'heartbeat ' || ml_prep_job_heartbeat(:'c_job', :'c_tok', 60);
SELECT 'heartbeat wrong token ' || ml_prep_job_heartbeat(:'c_job', gen_random_uuid(), 60);
SELECT 'input keys ' || (SELECT string_agg(k, ',' ORDER BY k) FROM jsonb_object_keys(ml_prep_job_input(:'c_job', :'c_tok')) k);
SELECT 'input policy ' || ((ml_prep_job_input(:'c_job', :'c_tok') -> 'policy') - 'provenance'::text - 'approvals'::text)::text;
SELECT 'input provenance purpose ' || (ml_prep_job_input(:'c_job', :'c_tok') -> 'policy' -> 'provenance' ->> 'permitted_purpose');
SELECT 'input approvals ' || jsonb_array_length(ml_prep_job_input(:'c_job', :'c_tok') -> 'policy' -> 'approvals');
SELECT 'input current ' || (ml_prep_job_input(:'c_job', :'c_tok') -> 'current')::text;
SELECT 'input wrong token null ' || (ml_prep_job_input(:'c_job', gen_random_uuid()) IS NULL);
SELECT 'complete bad accounting'; SELECT ml_prep_job_complete(:'c_job', :'c_tok', '{"rows_read": 80}', :RC);
SELECT 'complete ' || ml_prep_job_complete(:'c_job', :'c_tok',
  ('{"rows_read": 80, "rows": {"train": 60, "validation": 10, "test": 10}, "excluded": {}, "groups": 20, '
   '"group_overlap": 0, "design_width": 3, "levels_per_categorical": {}, "split_checksum": "s", '
   '"preprocessing_checksum": "p", "config_checksum": "c", "result_checksum": ' || '"' || :RC || '"}')::jsonb, :RC);
SELECT 'complete again ' || ml_prep_job_complete(:'c_job', :'c_tok',
  ('{"rows_read": 80, "rows": {"train": 60, "validation": 10, "test": 10}, "excluded": {}, "groups": 20, '
   '"group_overlap": 0, "design_width": 3, "levels_per_categorical": {}, "split_checksum": "s", '
   '"preprocessing_checksum": "p", "config_checksum": "c", "result_checksum": ' || '"' || :RC || '"}')::jsonb, :RC);
\echo == 4 fail: retry then terminal (worker)
RESET ROLE; SET ROLE aegis_app;
SELECT ml_prep_job_enqueue(:O, :V, :MP, :A1, :PS, '{"seed": 3}', :CC, 'corr-00010') AS job3 \gset
RESET ROLE; SET ROLE aegis_worker;
SELECT job_id AS f_job, lease_token AS f_tok FROM ml_prep_job_claim('w1', 60) \gset
SELECT 'fail retryable -> ' || ml_prep_job_fail(:'f_job', :'f_tok', 'internal_error');
SELECT 'fail stale token -> ' || coalesce(ml_prep_job_fail(:'f_job', :'f_tok', 'internal_error'), 'null');
SELECT job_id AS f_job, lease_token AS f_tok FROM ml_prep_job_claim('w1', 60) \gset
SELECT 'fail terminal -> ' || ml_prep_job_fail(:'f_job', :'f_tok', 'policy.blocked');
\echo == 5 reap (app and worker)
RESET ROLE; SET ROLE aegis_app;
SELECT ml_prep_job_enqueue(:O, :V, :MP, :A1, :PS, '{"seed": 4}', :CC, 'corr-00011') AS job4 \gset
RESET ROLE; SET ROLE aegis_worker;
SELECT job_id AS r_job, lease_token AS r_tok FROM ml_prep_job_claim('w1', 10) \gset
RESET ROLE;
UPDATE ml_training_prep_job SET lease_expires_at = now() - interval '1 minute' WHERE id = :'r_job';
SET ROLE aegis_worker;
SELECT 'heartbeat expired ' || ml_prep_job_heartbeat(:'r_job', :'r_tok', 60);
RESET ROLE; SET ROLE aegis_app;
SELECT 'reap app ' || ml_prep_job_reap();
RESET ROLE; SET ROLE aegis_worker;
SELECT 'reap worker ' || ml_prep_job_reap();
\echo == 6 refusals: direct calls and direct table access
SELECT 'worker audit'; SELECT ml_prep_job_audit(NULL::ml_training_prep_job, NULL, 'x', 'success', NULL);
SELECT 'worker enqueue'; SELECT ml_prep_job_enqueue(:O, :V, :MP, :A1, :PS, '{}', :CC, 'corr-00012');
SELECT 'worker select table'; SELECT count(*) FROM ml_training_prep_job;
RESET ROLE; SET ROLE aegis_app;
SELECT 'app claim'; SELECT * FROM ml_prep_job_claim('w', 60);
SELECT 'app insert job'; INSERT INTO ml_training_prep_job (id) VALUES (gen_random_uuid());
SELECT 'app revoke via update'; UPDATE ml_feature_mapping SET status = 'revoked' WHERE id = :MP;
\echo == 7 revoke (app): cross-tenant refused, then revoked; enqueue afterwards refused
SELECT ml_feature_mapping_revoke(:MP, :X2, 'cross tenant revoke attempt', 'corr-00013');
SELECT ml_feature_mapping_revoke(:MP, :U, 'non admin revoke attempt', 'corr-00014');
SELECT 'revoke ' || coalesce(ml_feature_mapping_revoke(:MP, :A1, 'revoked by fixture test', 'corr-00015')::text, 'void');
SELECT 'mapping ' || status FROM ml_feature_mapping WHERE id = :MP;
SELECT ml_prep_job_enqueue(:O, :V, :MP, :A1, :PS, '{"seed": 5}', :CC, 'corr-00016');
RESET ROLE;
SELECT 'member of function owner: app ' || pg_has_role('aegis_app', 'aegis_function_owner', 'MEMBER')
       || ', worker ' || pg_has_role('aegis_worker', 'aegis_function_owner', 'MEMBER')
  WHERE EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_function_owner');
\echo == 8 summary
SELECT 'jobs ' || string_agg(s, ',' ORDER BY s) FROM (SELECT status || ':' || attempt || ':' || coalesce(failure_code, '-') AS s FROM ml_training_prep_job) x;
SELECT 'audit ' || string_agg(a, ',' ORDER BY a) FROM (SELECT action || ':' || result || ':' || coalesce(actor_role::text, '-') || ':' || count(*) AS a FROM audit_event WHERE action LIKE 'ml.external_%' AND action NOT LIKE 'ml.external_datasets.%' GROUP BY action, result, actor_role) x;
SELECT 'ml_training_run ' || count(*) FROM ml_training_run;
