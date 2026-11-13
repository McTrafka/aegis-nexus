-- V14.6a release checks (read-only). Prints identifiers, counts and policy codes
-- only: never dataset values, names of people, secrets or row content.
--
--   psql -v ON_ERROR_STOP=1 -X -q \
--        -v min_approved=3 -v score_target=impact_score -v require_score=1 \
--        -f scripts/v14_6a_release_checks.sql
--
-- Variables (all optional):
--   min_approved   minimum number of approved external dataset versions (default 0)
--   score_target   target column checked as a continuous target (default impact_score)
--   require_score  1 = at least one approved version must have score_target as target
--
-- The whole script runs in a READ ONLY transaction: it creates no mapping, starts
-- no training and changes nothing. Any failed assertion aborts with an error.

\set ON_ERROR_STOP 1
\if :{?min_approved}
\else
\set min_approved 0
\endif
\if :{?score_target}
\else
\set score_target impact_score
\endif
\if :{?require_score}
\else
\set require_score 0
\endif

BEGIN TRANSACTION READ ONLY;

SELECT set_config('aegis.min_approved', :'min_approved', true),
       set_config('aegis.score_target', :'score_target', true),
       set_config('aegis.require_score', :'require_score', true) \gset aegis_cfg_

\echo '--- schema_migrations'
DO $$
DECLARE missing text;
BEGIN
    SELECT string_agg(v, ',') INTO missing
      FROM unnest(ARRAY['0001','0002','0002-ml-foundation','0003-risk-response','0004',
                        '0005','0006','0007','0008','0009','0010']) AS v
     WHERE NOT EXISTS (SELECT 1 FROM schema_migrations s WHERE s.version = v);
    IF missing IS NOT NULL THEN
        RAISE EXCEPTION 'CHECK FAILED: migrations not registered: %', missing;
    END IF;
    RAISE NOTICE 'PASS: migrations 0001-0010 registered';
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

\echo '--- approved external dataset versions: eligibility (codes only)'
SELECT d.id AS dataset_version_id,
       d.version_no,
       (SELECT count(*) FROM ml_dataset_approval a
         WHERE a.dataset_version_id = d.id AND a.review_submission_id IS NOT NULL) AS approvals,
       NOT EXISTS (SELECT 1 FROM ml_external_training_blockers(d.id, d.organization_id)) AS eligible,
       coalesce((SELECT string_agg(b.reason, ',' ORDER BY b.reason)
                   FROM ml_external_training_blockers(d.id, d.organization_id) b), '-') AS blockers,
       (SELECT count(*) FROM ml_feature_mapping m WHERE m.dataset_version_id = d.id) AS mappings
  FROM ml_external_dataset_version d
 WHERE d.status = 'approved'
 ORDER BY d.created_at, d.id;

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

\echo '--- continuous target admissible for the score dataset (dry policy check, nothing stored)'
DO $$
DECLARE
    r record;
    doc jsonb;
    bad text;
    checked int := 0;
    target_name text := current_setting('aegis.score_target');
BEGIN
    FOR r IN
        SELECT d.id, c.normalized_name AS target, c.inferred_type
          FROM ml_external_dataset_version d
          JOIN ml_dataset_column c ON c.dataset_version_id = d.id
                                  AND d.target_column IN (c.source_name, c.normalized_name)
         WHERE d.status = 'approved'
           AND target_name IN (c.source_name, c.normalized_name)
         ORDER BY d.created_at, d.id
    LOOP
        IF r.inferred_type NOT IN ('integer', 'number') THEN
            RAISE EXCEPTION 'CHECK FAILED: version % target is profiled as %, not numeric', r.id, r.inferred_type;
        END IF;
        -- Target as continuous, every other column ignored: the only acceptable
        -- violation is the (expected) missing feature.
        SELECT jsonb_build_object(
                   'target', jsonb_build_object('column', r.target, 'kind', 'continuous'),
                   'columns', jsonb_agg(jsonb_build_object(
                       'column', c.normalized_name,
                       'role', CASE WHEN c.normalized_name = r.target THEN 'target' ELSE 'ignore' END)
                       ORDER BY c.ordinal_no))
          INTO doc
          FROM ml_dataset_column c WHERE c.dataset_version_id = r.id;
        SELECT string_agg(v.code, ',' ORDER BY v.code) INTO bad
          FROM ml_feature_mapping_violations(r.id, doc, r.target) v
         WHERE v.code <> 'mapping.feature_count';
        IF bad IS NOT NULL THEN
            RAISE EXCEPTION 'CHECK FAILED: continuous target rejected for version %: %', r.id, bad;
        END IF;
        RAISE NOTICE 'PASS: version % accepts a continuous target (type %)', r.id, r.inferred_type;
        checked := checked + 1;
    END LOOP;
    IF checked = 0 AND current_setting('aegis.require_score') = '1' THEN
        RAISE EXCEPTION 'CHECK FAILED: no approved version with target column %', target_name;
    END IF;
    IF checked = 0 THEN
        RAISE NOTICE 'SKIP: no approved version with target column %', target_name;
    END IF;
END $$;

ROLLBACK;
\echo 'V14.6a release checks: PASS'
