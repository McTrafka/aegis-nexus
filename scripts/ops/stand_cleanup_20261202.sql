-- AEGIS NEXUS — one-off cleanup of test data on the LAN stand (agreed with the product owner, 2026-12-02).
--
-- Removes: infrastructure models «V04…V09 …» with their scenarios, parameter sets, control sets, imports and
-- runs; risks «V13-…»; every ML dataset / ML model version / prediction (all were built from the V07–V09
-- test runs); every uploaded external dataset (8 KZ files and everything derived: versions, profiles,
-- findings, approvals, mappings, validation jobs). Disables users admin2, admin3, admin4 (they cannot be
-- deleted: the append-only audit log references them) and drops their sessions and roles.
-- Keeps: the demo model «Демо-контур…», its 4 «Демо: …» scenarios, its 15 runs, risks DEMO-R01…R04,
-- user aegisadmin, protective controls and the whole audit log (audit_event is never touched).
--
-- Usage (inside the postgres container, as the database owner):
--   preview, rolls back:  psql -v ON_ERROR_STOP=1 -v apply=0 -d aegis_nexus -f stand_cleanup_20261202.sql
--   apply, commits:       psql -v ON_ERROR_STOP=1 -v apply=1 -d aegis_nexus -f stand_cleanup_20261202.sql
-- The script aborts (and rolls back) if the data does not match the inventory taken on 2026-12-02.
-- Protective triggers are disabled only inside this transaction and only on the tables listed below;
-- foreign keys stay enforced, so no orphan rows can remain. Quarantine files are listed at the end and
-- are removed separately, after the commit.

\set QUIET on
\pset footer off
BEGIN;
SET LOCAL lock_timeout = '10s';

-- ------------------------------------------------------------------ target sets
CREATE TEMP TABLE c_model ON COMMIT DROP AS
  SELECT id FROM infrastructure_model WHERE name ~ '^V0[4-9] ';
CREATE TEMP TABLE c_run ON COMMIT DROP AS
  SELECT id FROM simulation_run WHERE model_id IN (SELECT id FROM c_model);
CREATE TEMP TABLE c_sv ON COMMIT DROP AS
  SELECT id FROM scenario_version WHERE model_id IN (SELECT id FROM c_model);
CREATE TEMP TABLE c_scenario ON COMMIT DROP AS
  SELECT s.id FROM scenario s
  WHERE EXISTS (SELECT 1 FROM scenario_version v WHERE v.scenario_id = s.id)
    AND NOT EXISTS (SELECT 1 FROM scenario_version v WHERE v.scenario_id = s.id AND v.id NOT IN (SELECT id FROM c_sv));
CREATE TEMP TABLE c_ps ON COMMIT DROP AS
  SELECT id FROM simulation_parameter_set WHERE model_id IN (SELECT id FROM c_model);
CREATE TEMP TABLE c_cs ON COMMIT DROP AS
  SELECT id FROM control_set WHERE model_id IN (SELECT id FROM c_model);
CREATE TEMP TABLE c_ct ON COMMIT DROP AS
  SELECT id FROM control_target WHERE model_id IN (SELECT id FROM c_model);
CREATE TEMP TABLE c_import ON COMMIT DROP AS
  SELECT id FROM import_job
  WHERE committed_model_id IN (SELECT id FROM c_model) OR target_model_id IN (SELECT id FROM c_model);
CREATE TEMP TABLE c_risk ON COMMIT DROP AS
  SELECT id FROM risk_register_entry WHERE code LIKE 'V13-%';
CREATE TEMP TABLE c_mlm ON COMMIT DROP AS SELECT id FROM ml_model_version;
CREATE TEMP TABLE c_mld ON COMMIT DROP AS SELECT id FROM ml_dataset;
CREATE TEMP TABLE c_asset ON COMMIT DROP AS SELECT id, storage_key FROM ml_dataset_asset;
CREATE TEMP TABLE c_ev ON COMMIT DROP AS
  SELECT id FROM ml_external_dataset_version WHERE asset_id IN (SELECT id FROM c_asset);
CREATE TEMP TABLE c_fm ON COMMIT DROP AS
  SELECT id FROM ml_feature_mapping WHERE dataset_version_id IN (SELECT id FROM c_ev);
CREATE TEMP TABLE c_user ON COMMIT DROP AS
  SELECT id FROM app_user WHERE username IN ('admin2', 'admin3', 'admin4');

-- ------------------------------------------------------------------ safety checks (inventory 2026-12-02)
DO $$
DECLARE
  n_model int := (SELECT count(*) FROM c_model);
  n_run int := (SELECT count(*) FROM c_run);
  n_sv int := (SELECT count(*) FROM c_sv);
  n_risk int := (SELECT count(*) FROM c_risk);
  n_asset int := (SELECT count(*) FROM c_asset);
  n_mld int := (SELECT count(*) FROM c_mld);
  n_mlm int := (SELECT count(*) FROM c_mlm);
  n_user int := (SELECT count(*) FROM c_user);
BEGIN
  IF (n_model, n_run, n_sv, n_risk, n_asset, n_mld, n_mlm, n_user) <> (8, 10, 3, 3, 8, 7, 7, 3) THEN
    RAISE EXCEPTION 'inventory changed: models=% runs=% scenario_versions=% risks=% assets=% ml_datasets=% ml_models=% users=% (expected 8,10,3,3,8,7,7,3)',
      n_model, n_run, n_sv, n_risk, n_asset, n_mld, n_mlm, n_user;
  END IF;
  IF EXISTS (SELECT 1 FROM infrastructure_model WHERE id IN (SELECT id FROM c_model) AND status = 'published') THEN
    RAISE EXCEPTION 'a published model is in the removal set';
  END IF;
  IF EXISTS (SELECT 1 FROM infrastructure_model WHERE id IN (SELECT id FROM c_model) AND name LIKE 'Демо%') THEN
    RAISE EXCEPTION 'the demo model is in the removal set';
  END IF;
  IF EXISTS (SELECT 1 FROM risk_register_entry WHERE id NOT IN (SELECT id FROM c_risk)
             AND (model_id IN (SELECT id FROM c_model) OR source_run_id IN (SELECT id FROM c_run))) THEN
    RAISE EXCEPTION 'a kept risk references a model or run that would be removed';
  END IF;
  IF EXISTS (SELECT 1 FROM risk_asset_link l JOIN technical_component c ON c.id = l.component_id
             WHERE c.model_id IN (SELECT id FROM c_model) AND l.risk_id NOT IN (SELECT id FROM c_risk)) THEN
    RAISE EXCEPTION 'a kept risk links an asset of a model that would be removed';
  END IF;
  IF EXISTS (SELECT 1 FROM import_job WHERE source_dataset_version_id IN (SELECT id FROM c_ev)) THEN
    RAISE EXCEPTION 'an infrastructure import was made from a dataset that would be removed';
  END IF;
  IF EXISTS (SELECT 1 FROM ml_training_run WHERE external_dataset_version_id IN (SELECT id FROM c_ev))
     OR EXISTS (SELECT 1 FROM ml_training_prep_job WHERE dataset_version_id IN (SELECT id FROM c_ev))
     OR EXISTS (SELECT 1 FROM dataset_use_grant) THEN
    RAISE EXCEPTION 'training runs, preparation jobs or dataset use grants exist; not covered by this cleanup';
  END IF;
  IF EXISTS (SELECT 1 FROM app_user WHERE username = 'aegisadmin' AND id IN (SELECT id FROM c_user)) THEN
    RAISE EXCEPTION 'aegisadmin is in the user set';
  END IF;
END $$;

\echo '== to remove'
SELECT 'models' AS what, count(*) FROM c_model
UNION ALL SELECT 'scenario versions', count(*) FROM c_sv
UNION ALL SELECT 'scenarios', count(*) FROM c_scenario
UNION ALL SELECT 'parameter sets', count(*) FROM c_ps
UNION ALL SELECT 'control sets', count(*) FROM c_cs
UNION ALL SELECT 'imports', count(*) FROM c_import
UNION ALL SELECT 'runs', count(*) FROM c_run
UNION ALL SELECT 'risks', count(*) FROM c_risk
UNION ALL SELECT 'ml datasets', count(*) FROM c_mld
UNION ALL SELECT 'ml models', count(*) FROM c_mlm
UNION ALL SELECT 'external datasets', count(*) FROM c_asset
UNION ALL SELECT 'external dataset versions', count(*) FROM c_ev
UNION ALL SELECT 'feature mappings', count(*) FROM c_fm
UNION ALL SELECT 'users to disable', count(*) FROM c_user;

-- ------------------------------------------------------------------ protective triggers off (this transaction only)
ALTER TABLE infrastructure_model DISABLE TRIGGER USER;
ALTER TABLE business_service DISABLE TRIGGER USER;
ALTER TABLE technical_component DISABLE TRIGGER USER;
ALTER TABLE dependency DISABLE TRIGGER USER;
ALTER TABLE redundancy_group DISABLE TRIGGER USER;
ALTER TABLE redundancy_group_member DISABLE TRIGGER USER;
ALTER TABLE service_component DISABLE TRIGGER USER;
ALTER TABLE data_provenance DISABLE TRIGGER USER;
ALTER TABLE component_provenance DISABLE TRIGGER USER;
ALTER TABLE dependency_provenance DISABLE TRIGGER USER;
ALTER TABLE business_service_provenance DISABLE TRIGGER USER;
ALTER TABLE scenario_version DISABLE TRIGGER USER;
ALTER TABLE scenario_seed DISABLE TRIGGER USER;
ALTER TABLE scenario_recovery DISABLE TRIGGER USER;
ALTER TABLE common_cause_event DISABLE TRIGGER USER;
ALTER TABLE common_cause_target DISABLE TRIGGER USER;
ALTER TABLE simulation_parameter_set DISABLE TRIGGER USER;
ALTER TABLE parameter_provenance DISABLE TRIGGER USER;
ALTER TABLE control_target DISABLE TRIGGER USER;
ALTER TABLE control_set DISABLE TRIGGER USER;
ALTER TABLE control_set_item DISABLE TRIGGER USER;
ALTER TABLE ml_dataset_column DISABLE TRIGGER USER;
ALTER TABLE ml_dataset_profile DISABLE TRIGGER USER;
ALTER TABLE ml_data_finding DISABLE TRIGGER USER;
ALTER TABLE ml_dataset_provenance DISABLE TRIGGER USER;
ALTER TABLE ml_feature_mapping DISABLE TRIGGER USER;
ALTER TABLE ml_feature_mapping_decision DISABLE TRIGGER USER;

-- ------------------------------------------------------------------ ML (built from test runs)
DELETE FROM ml_prediction WHERE model_id IN (SELECT id FROM c_mlm) OR run_id IN (SELECT id FROM c_run);
DELETE FROM ml_model_version WHERE id IN (SELECT id FROM c_mlm);
DELETE FROM ml_dataset WHERE id IN (SELECT id FROM c_mld);

-- ------------------------------------------------------------------ risks V13 (assessments, links, actions cascade)
DELETE FROM risk_register_entry WHERE id IN (SELECT id FROM c_risk);

-- ------------------------------------------------------------------ runs and results
DELETE FROM cascade_trace_event WHERE run_id IN (SELECT id FROM c_run);
DELETE FROM component_result WHERE run_id IN (SELECT id FROM c_run);
DELETE FROM service_result WHERE run_id IN (SELECT id FROM c_run);
DELETE FROM simulation_result WHERE run_id IN (SELECT id FROM c_run);
DELETE FROM result_publication WHERE run_id IN (SELECT id FROM c_run);
DELETE FROM simulation_run WHERE id IN (SELECT id FROM c_run);

-- ------------------------------------------------------------------ scenarios, parameter sets, control sets
DELETE FROM common_cause_target WHERE common_cause_event_id IN
  (SELECT id FROM common_cause_event WHERE scenario_version_id IN (SELECT id FROM c_sv));
DELETE FROM common_cause_event WHERE scenario_version_id IN (SELECT id FROM c_sv);
DELETE FROM scenario_seed WHERE scenario_version_id IN (SELECT id FROM c_sv);
DELETE FROM scenario_recovery WHERE scenario_version_id IN (SELECT id FROM c_sv);
DELETE FROM scenario_version WHERE id IN (SELECT id FROM c_sv);
DELETE FROM scenario WHERE id IN (SELECT id FROM c_scenario);
DELETE FROM parameter_provenance WHERE parameter_set_id IN (SELECT id FROM c_ps);
DELETE FROM simulation_parameter_set WHERE id IN (SELECT id FROM c_ps);
DELETE FROM control_set_item WHERE control_set_id IN (SELECT id FROM c_cs) OR control_target_id IN (SELECT id FROM c_ct);
DELETE FROM control_set WHERE id IN (SELECT id FROM c_cs);
DELETE FROM control_target WHERE id IN (SELECT id FROM c_ct);
DELETE FROM import_issue WHERE import_id IN (SELECT id FROM c_import);
DELETE FROM import_job WHERE id IN (SELECT id FROM c_import);

-- ------------------------------------------------------------------ model contents and models
DELETE FROM component_provenance WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM dependency_provenance WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM business_service_provenance WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM service_component WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM redundancy_group_member WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM redundancy_group WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM dependency WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM business_service WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM technical_component WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM data_provenance WHERE model_id IN (SELECT id FROM c_model);
DELETE FROM infrastructure_model WHERE id IN (SELECT id FROM c_model);

-- ------------------------------------------------------------------ external datasets
DELETE FROM ml_dataset_validation_job
  WHERE asset_id IN (SELECT id FROM c_asset) OR dataset_version_id IN (SELECT id FROM c_ev)
     OR based_on_version_id IN (SELECT id FROM c_ev);
DELETE FROM ml_feature_mapping_decision WHERE mapping_id IN (SELECT id FROM c_fm);
DELETE FROM ml_feature_mapping WHERE id IN (SELECT id FROM c_fm);
DELETE FROM ml_dataset_approval WHERE dataset_version_id IN (SELECT id FROM c_ev);
DELETE FROM ml_dataset_review_submission WHERE dataset_version_id IN (SELECT id FROM c_ev);
DELETE FROM ml_external_dataset_version WHERE id IN (SELECT id FROM c_ev);  -- columns, profiles, findings, provenance cascade
DELETE FROM ml_dataset_asset WHERE id IN (SELECT id FROM c_asset);

-- ------------------------------------------------------------------ users: disable, drop sessions and roles
DELETE FROM auth_session WHERE user_id IN (SELECT id FROM c_user);
DELETE FROM user_role WHERE user_id IN (SELECT id FROM c_user);
UPDATE app_user SET status = 'disabled', updated_at = clock_timestamp() WHERE id IN (SELECT id FROM c_user);

-- ------------------------------------------------------------------ protective triggers back on
ALTER TABLE infrastructure_model ENABLE TRIGGER USER;
ALTER TABLE business_service ENABLE TRIGGER USER;
ALTER TABLE technical_component ENABLE TRIGGER USER;
ALTER TABLE dependency ENABLE TRIGGER USER;
ALTER TABLE redundancy_group ENABLE TRIGGER USER;
ALTER TABLE redundancy_group_member ENABLE TRIGGER USER;
ALTER TABLE service_component ENABLE TRIGGER USER;
ALTER TABLE data_provenance ENABLE TRIGGER USER;
ALTER TABLE component_provenance ENABLE TRIGGER USER;
ALTER TABLE dependency_provenance ENABLE TRIGGER USER;
ALTER TABLE business_service_provenance ENABLE TRIGGER USER;
ALTER TABLE scenario_version ENABLE TRIGGER USER;
ALTER TABLE scenario_seed ENABLE TRIGGER USER;
ALTER TABLE scenario_recovery ENABLE TRIGGER USER;
ALTER TABLE common_cause_event ENABLE TRIGGER USER;
ALTER TABLE common_cause_target ENABLE TRIGGER USER;
ALTER TABLE simulation_parameter_set ENABLE TRIGGER USER;
ALTER TABLE parameter_provenance ENABLE TRIGGER USER;
ALTER TABLE control_target ENABLE TRIGGER USER;
ALTER TABLE control_set ENABLE TRIGGER USER;
ALTER TABLE control_set_item ENABLE TRIGGER USER;
ALTER TABLE ml_dataset_column ENABLE TRIGGER USER;
ALTER TABLE ml_dataset_profile ENABLE TRIGGER USER;
ALTER TABLE ml_data_finding ENABLE TRIGGER USER;
ALTER TABLE ml_dataset_provenance ENABLE TRIGGER USER;
ALTER TABLE ml_feature_mapping ENABLE TRIGGER USER;
ALTER TABLE ml_feature_mapping_decision ENABLE TRIGGER USER;

-- every user trigger is enabled again before the transaction ends
DO $$
BEGIN
  IF EXISTS (SELECT 1 FROM pg_trigger WHERE NOT tgisinternal AND tgenabled = 'D') THEN
    RAISE EXCEPTION 'a user trigger is still disabled: %',
      (SELECT string_agg(tgrelid::regclass || '.' || tgname, ', ') FROM pg_trigger WHERE NOT tgisinternal AND tgenabled = 'D');
  END IF;
END $$;

-- ------------------------------------------------------------------ audit record of the cleanup (append-only log)
INSERT INTO audit_event (id, organization_id, actor_user_id, action, object_type, result, correlation_id, occurred_at, details)
SELECT gen_random_uuid(), u.organization_id, u.id, 'maintenance.test_data_cleanup', 'stand', 'success',
       'stand-cleanup-20261202', clock_timestamp(),
       jsonb_build_object(
         'script', 'scripts/ops/stand_cleanup_20261202.sql',
         'models', (SELECT count(*) FROM c_model), 'runs', (SELECT count(*) FROM c_run),
         'scenario_versions', (SELECT count(*) FROM c_sv), 'risks', (SELECT count(*) FROM c_risk),
         'ml_datasets', (SELECT count(*) FROM c_mld), 'ml_models', (SELECT count(*) FROM c_mlm),
         'external_datasets', (SELECT count(*) FROM c_asset), 'users_disabled', (SELECT count(*) FROM c_user))
FROM app_user u WHERE u.username = 'aegisadmin';

\echo '== remaining after cleanup'
SELECT 'models' AS what, count(*) FROM infrastructure_model
UNION ALL SELECT 'scenario versions', count(*) FROM scenario_version
UNION ALL SELECT 'runs', count(*) FROM simulation_run
UNION ALL SELECT 'service results', count(*) FROM service_result
UNION ALL SELECT 'risks', count(*) FROM risk_register_entry
UNION ALL SELECT 'ml datasets', count(*) FROM ml_dataset
UNION ALL SELECT 'ml models', count(*) FROM ml_model_version
UNION ALL SELECT 'external datasets', count(*) FROM ml_dataset_asset
UNION ALL SELECT 'active users', count(*) FROM app_user WHERE status = 'active';

\echo '== quarantine files to remove after commit (storage keys)'
SELECT storage_key FROM c_asset ORDER BY 1;

\if :apply
COMMIT;
\echo 'APPLIED: committed'
\else
ROLLBACK;
\echo 'PREVIEW: rolled back, nothing changed'
\endif
