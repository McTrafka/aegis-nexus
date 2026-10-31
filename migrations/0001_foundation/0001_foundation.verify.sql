\pset pager off

SELECT version, description, applied_at
FROM schema_migrations
ORDER BY version;

SELECT count(*) AS application_table_count
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_type = 'BASE TABLE';

SELECT table_name
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_type = 'BASE TABLE'
ORDER BY table_name;

SELECT typname
FROM pg_type
WHERE typname IN (
  'model_status',
  'verification_status',
  'source_type',
  'app_role',
  'import_status'
)
ORDER BY typname;

SELECT
  has_table_privilege('aegis_app', 'organization', 'SELECT') AS app_select,
  has_table_privilege('aegis_app', 'organization', 'INSERT') AS app_insert,
  has_table_privilege('aegis_app', 'schema_migrations', 'SELECT') AS migration_table_visible;

SELECT
  tgname AS trigger_name,
  tgrelid::regclass AS table_name
FROM pg_trigger
WHERE NOT tgisinternal
ORDER BY tgrelid::regclass::text, tgname;
