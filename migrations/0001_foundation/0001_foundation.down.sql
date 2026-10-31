BEGIN;

DROP TABLE IF EXISTS audit_event;
DROP TABLE IF EXISTS import_issue;
DROP TABLE IF EXISTS import_job;
DROP TABLE IF EXISTS business_service_provenance;
DROP TABLE IF EXISTS dependency_provenance;
DROP TABLE IF EXISTS component_provenance;
DROP TABLE IF EXISTS data_provenance;
DROP TABLE IF EXISTS service_component;
DROP TABLE IF EXISTS redundancy_group_member;
DROP TABLE IF EXISTS redundancy_group;
DROP TABLE IF EXISTS dependency;
DROP TABLE IF EXISTS technical_component;
DROP TABLE IF EXISTS business_service;
DROP TABLE IF EXISTS infrastructure_model;
DROP TABLE IF EXISTS auth_session;
DROP TABLE IF EXISTS user_role;
DROP TABLE IF EXISTS app_user;
DROP TABLE IF EXISTS organization;

DROP FUNCTION IF EXISTS prevent_audit_mutation();
DROP FUNCTION IF EXISTS protect_published_model();
DROP FUNCTION IF EXISTS require_mutable_model();
DROP FUNCTION IF EXISTS set_updated_at();

DROP TYPE IF EXISTS import_status;
DROP TYPE IF EXISTS app_role;
DROP TYPE IF EXISTS source_type;
DROP TYPE IF EXISTS verification_status;
DROP TYPE IF EXISTS model_status;

DELETE FROM schema_migrations WHERE version = '0001';
DROP TABLE IF EXISTS schema_migrations;

COMMIT;
