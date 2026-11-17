-- V14.6b.2: cluster roles required BEFORE restoring an AEGIS dump that carries owners
-- and privileges (pg_dump without --no-owner/--no-acl). pg_dump never creates roles:
-- they are cluster objects, so a restore into a new cluster (or after a role was
-- dropped) must create or check them first, otherwise pg_restore stops at the first
-- "ALTER FUNCTION ... OWNER TO aegis_function_owner" or GRANT.
--
--   psql -X -q -v ON_ERROR_STOP=1 -d postgres -f scripts/v14_6b2_cluster_roles.sql                    (check only)
--   psql -X -q -v ON_ERROR_STOP=1 -d postgres -v create_function_owner=1 -f scripts/v14_6b2_cluster_roles.sql
--
-- create_function_owner=1 creates aegis_function_owner exactly as migration 0014 does
-- (NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT, no
-- password, no membership). An existing role is never altered: any other attribute
-- stops the script. aegis_app (LOGIN, its password is a deployment secret) and
-- aegis_worker (NOLOGIN until C4) are only checked; they are created by the
-- installation procedure and migration 0012, not here. Must run as a superuser.

\set ON_ERROR_STOP 1
\if :{?create_function_owner}
\else
\set create_function_owner 0
\endif
SELECT set_config('aegis.create_function_owner', :'create_function_owner', false) \gset aegis_cfg_

DO $$
DECLARE
    r pg_authid%ROWTYPE;
BEGIN
    IF NOT (SELECT rolsuper FROM pg_roles WHERE rolname = current_user) THEN
        RAISE EXCEPTION 'CHECK FAILED: run as a superuser';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_app') THEN
        RAISE EXCEPTION 'CHECK FAILED: role aegis_app is missing (create it with its password first)';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'aegis_worker') THEN
        RAISE EXCEPTION 'CHECK FAILED: role aegis_worker is missing (CREATE ROLE aegis_worker NOLOGIN NOINHERIT)';
    END IF;
    SELECT * INTO r FROM pg_authid WHERE rolname = 'aegis_function_owner';
    IF NOT FOUND THEN
        IF current_setting('aegis.create_function_owner') <> '1' THEN
            RAISE EXCEPTION 'CHECK FAILED: role aegis_function_owner is missing (re-run with -v create_function_owner=1)';
        END IF;
        CREATE ROLE aegis_function_owner
            NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;
        RAISE NOTICE 'created role aegis_function_owner';
        SELECT * INTO r FROM pg_authid WHERE rolname = 'aegis_function_owner';
    END IF;
    IF r.rolsuper OR r.rolcanlogin OR r.rolcreatedb OR r.rolcreaterole OR r.rolreplication
       OR r.rolbypassrls OR r.rolinherit OR r.rolpassword IS NOT NULL OR r.rolvaliduntil IS NOT NULL
       OR EXISTS (SELECT 1 FROM pg_auth_members WHERE roleid = r.oid OR member = r.oid)
       OR EXISTS (SELECT 1 FROM pg_db_role_setting WHERE setrole = r.oid) THEN
        RAISE EXCEPTION 'CHECK FAILED: aegis_function_owner exists with unexpected attributes, settings or memberships';
    END IF;
    RAISE NOTICE 'PASS: aegis_app and aegis_worker exist; aegis_function_owner NOLOGIN NOINHERIT, not superuser, no membership';
END $$;
