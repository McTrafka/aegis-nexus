\pset pager off

SELECT version, description, applied_at
FROM schema_migrations
ORDER BY version;

SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_name IN (
    'scenario', 'scenario_version', 'scenario_seed', 'scenario_recovery',
    'common_cause_event', 'common_cause_target', 'simulation_parameter_set',
    'parameter_provenance', 'protective_control', 'control_target',
    'control_set', 'control_set_item', 'simulation_run', 'cascade_trace_event',
    'component_result', 'service_result', 'simulation_result', 'result_publication'
  )
ORDER BY table_name;

SELECT typname
FROM pg_type
WHERE typname IN (
  'run_status', 'run_phase', 'publication_status',
  'validation_status', 'component_state'
)
ORDER BY typname;

SELECT
  count(*) FILTER (WHERE table_name = 'simulation_run') AS simulation_run_tables,
  count(*) FILTER (WHERE table_name = 'cascade_trace_event') AS cascade_trace_tables,
  count(*) FILTER (WHERE table_name = 'result_publication') AS publication_tables
FROM information_schema.tables
WHERE table_schema = 'public';

SELECT
  has_table_privilege('aegis_app', 'simulation_run', 'SELECT') AS app_run_select,
  has_table_privilege('aegis_app', 'simulation_result', 'INSERT') AS app_result_insert,
  has_table_privilege('aegis_app', 'schema_migrations', 'SELECT') AS migration_table_visible;

SELECT trigger_name, event_object_table AS table_name
FROM information_schema.triggers
WHERE trigger_schema = 'public'
  AND trigger_name IN (
    'scenario_seed_require_mutable',
    'scenario_recovery_require_mutable',
    'common_cause_event_require_mutable',
    'common_cause_target_require_mutable',
    'control_set_item_require_mutable',
    'control_target_protect_references',
    'simulation_run_validate_input',
    'simulation_run_validate_transition',
    'result_publication_validate'
  )
ORDER BY trigger_name;
