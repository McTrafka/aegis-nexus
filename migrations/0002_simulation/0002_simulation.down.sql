BEGIN;

DROP TABLE IF EXISTS result_publication;
DROP TABLE IF EXISTS simulation_result;
DROP TABLE IF EXISTS service_result;
DROP TABLE IF EXISTS component_result;
DROP TABLE IF EXISTS cascade_trace_event;
DROP TABLE IF EXISTS simulation_run;
DROP TABLE IF EXISTS control_set_item;
DROP TABLE IF EXISTS control_set;
DROP TABLE IF EXISTS control_target;
DROP TABLE IF EXISTS protective_control;
DROP TABLE IF EXISTS parameter_provenance;
DROP TABLE IF EXISTS simulation_parameter_set;
DROP TABLE IF EXISTS common_cause_target;
DROP TABLE IF EXISTS common_cause_event;
DROP TABLE IF EXISTS scenario_recovery;
DROP TABLE IF EXISTS scenario_seed;
DROP TABLE IF EXISTS scenario_version;
DROP TABLE IF EXISTS scenario;

DROP FUNCTION IF EXISTS validate_result_publication();
DROP FUNCTION IF EXISTS validate_simulation_run_input();
DROP FUNCTION IF EXISTS validate_run_transition();
DROP FUNCTION IF EXISTS require_mutable_control_set();
DROP FUNCTION IF EXISTS require_mutable_parameter_set();
DROP FUNCTION IF EXISTS protect_control_target_references();
DROP FUNCTION IF EXISTS require_mutable_common_cause_target();
DROP FUNCTION IF EXISTS require_mutable_scenario();
DROP FUNCTION IF EXISTS protect_published_version();

DROP TYPE IF EXISTS component_state;
DROP TYPE IF EXISTS validation_status;
DROP TYPE IF EXISTS publication_status;
DROP TYPE IF EXISTS run_phase;
DROP TYPE IF EXISTS run_status;

DELETE FROM schema_migrations WHERE version = '0002';

COMMIT;
