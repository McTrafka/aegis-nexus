"""V14.6b.2 security hardening 0.16.2: migration 0014 (SECURITY DEFINER owner hardening).

Static checks always run. The PostgreSQL tests (AEGIS_TEST_PG_DSN with a superuser, psql
for SQL scripts; PostgreSQL 17 in CI) build throw-away databases only:

* ownership, role attributes, TEMP/CREATE and the privilege matrices after 0014;
* every SECURITY DEFINER function on its happy path and its refusals (incl. cross-tenant)
  as aegis_app / aegis_worker: the output on 0014 is byte-identical to 0013, where the
  functions are still owned by the superuser;
* minimality: revoking any single privilege of aegis_function_owner breaks that run;
* the shadow-object exploit regression of 0013 stays closed under the new owner;
* 0014 needs 0013, is idempotent and refuses tampered roles and catalogs;
* the release/security checks pass, fail before 0014 and detect drift;
* a dump that keeps owners and privileges restores the role's functions and ACLs.

The 0.16.1 runtime on the 0014 schema is proven by the CI job "Release · 0.16.1 on the
0014 schema". Never run any of this against an installed server.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess

import pytest

import test_v14_6b1_security_definer as sd

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "migrations" / "0014_security_definer_owner_hardening.sql"
MIGRATION_0013 = ROOT / "migrations" / "0013_security_definer_hardening.sql"
CHECKS = ROOT / "scripts" / "v14_6b2_security_checks.sql"
CHECKS_0013 = ROOT / "scripts" / "v14_6b1_security_checks.sql"
RELEASE_CHECKS = ROOT / "scripts" / "v14_6b_release_checks.sql"
ROLES = ROOT / "scripts" / "v14_6b2_cluster_roles.sql"
RESTORE_VERIFY = ROOT / "scripts" / "v14_6b2_restore_verify.sh"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "v14_6b2"
SEED = FIXTURES / "eligible_fixture.sql"
SCENARIO = FIXTURES / "definer_scenario.sql"
PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
OWNER = "aegis_function_owner"
DEFINER_FUNCTIONS = sd.DEFINER_FUNCTIONS
EXECUTE_MATRIX = {
    ("aegis_app", "ml_feature_mapping_revoke"), ("aegis_app", "ml_prep_job_cancel"),
    ("aegis_app", "ml_prep_job_enqueue"), ("aegis_app", "ml_prep_job_reap"),
    ("aegis_worker", "ml_prep_job_claim"), ("aegis_worker", "ml_prep_job_complete"),
    ("aegis_worker", "ml_prep_job_fail"), ("aegis_worker", "ml_prep_job_heartbeat"),
    ("aegis_worker", "ml_prep_job_input"), ("aegis_worker", "ml_prep_job_reap"),
}
WHOLE_ROW_TABLES = {"ml_training_prep_job", "ml_dataset_provenance"}


def code(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))


def body() -> str:
    return code(MIGRATION.read_text(encoding="utf-8"))


# --------------------------------------------------------------------- static


def test_0014_is_transactional_forward_only_and_registered() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    text = re.sub(r"'[^']*'", "''", body())  # string literals (messages, privilege names) removed
    assert "\nBEGIN;" in sql and sql.rstrip().endswith("COMMIT;")
    assert re.findall(r"VALUES \('(\d{4})'", sql) == ["0014"]
    assert [m for m in re.findall(r"INSERT INTO (\w+)", text)] == ["schema_migrations"]
    for forbidden in ("ALTER TABLE", "DROP ", "TRUNCATE", "DELETE FROM", "UPDATE ml_", "UPDATE app_",
                      "CREATE TABLE", "CREATE OR REPLACE", "CREATE FUNCTION", "SECURITY INVOKER", "SET search_path",
                      "ALTER ROLE", "NOSUPERUSER;", "WITH GRANT OPTION", "TO PUBLIC", "GRANT ALL", "REVOKE ",
                      "OWNER TO aegis_db_owner", "ALTER DATABASE", "ALTER SCHEMA", "TEMP TABLE"):
        assert forbidden not in text, forbidden
    assert "IF NOT EXISTS (SELECT 1 FROM schema_migrations WHERE version = '0013')" in body()


def test_0014_moves_exactly_the_ten_functions_and_nothing_else() -> None:
    text = body()
    owned = {re.sub(r"\s+", "", m) for m in re.findall(r"ALTER FUNCTION (\w+\([^)]*\)) OWNER TO aegis_function_owner;", text)}
    assert owned == DEFINER_FUNCTIONS
    assert text.count("OWNER TO") == 10
    assert re.findall(r"ALTER (\w+) [^;]* OWNER TO", text) == ["FUNCTION"] * 10


def test_0014_creates_the_role_without_any_attribute_and_grants_only_select_insert_update_to_it() -> None:
    text = body()
    assert "CREATE ROLE aegis_function_owner\n            NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;" in text
    assert text.count("CREATE ROLE") == 1
    grants = re.findall(r"GRANT (\w+)[^;]*?\s+TO (\w+);", text, re.S)
    assert grants and {grantee for _, grantee in grants} == {OWNER}
    assert {privilege for privilege, _ in grants} == {"SELECT", "INSERT", "UPDATE"}
    assert "GRANT aegis_function_owner" not in text and "aegis_function_owner TO" not in text
    # Whole-table SELECT only where the bodies read whole rows; every other grant names columns.
    whole = re.findall(r"GRANT SELECT ON ([\w, \n]+?) TO aegis_function_owner;", text)
    assert whole and {t.strip() for t in whole[0].split(",")} == WHOLE_ROW_TABLES and len(whole) == 1
    assert len(re.findall(r"GRANT (?:SELECT|INSERT|UPDATE) \(", text)) == 18
    # The password hash and the audit details are never readable by the owner.
    assert not re.search(r"GRANT SELECT \([^)]*password_hash", text)
    assert not re.search(r"GRANT SELECT \([^)]*details[^)]*\)\s+ON audit_event", text)


def test_security_checks_are_read_only_and_dynamic() -> None:
    sql = CHECKS.read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY;" in sql and sql.count("ROLLBACK;") == 2
    stripped = re.sub(r"'[^']*'", "''", code(sql)).upper()
    for statement in ("CREATE ", "ALTER ", "DROP ", "GRANT ", "REVOKE ", "INSERT ", "UPDATE ", "DELETE ", "TEMP TABLE"):
        assert statement not in stripped, statement
    assert "WHERE p.prosecdef" in sql and "n.nspname NOT IN ('pg_catalog', 'information_schema')" in sql
    assert "JOIN pg_roles r ON r.oid = p.proowner" in sql and "aclexplode(p.proacl)" in sql


def test_cluster_roles_script_only_creates_the_function_owner_and_never_alters_a_role() -> None:
    text = re.sub(r"'[^']*'", "''", code(ROLES.read_text(encoding="utf-8")))
    assert text.count("CREATE ROLE") == 1 and "CREATE ROLE aegis_function_owner" in text
    for forbidden in ("ALTER ROLE", "DROP ROLE", "GRANT ", "PASSWORD"):
        assert forbidden not in text, forbidden
    assert ("CREATE ROLE aegis_function_owner\n"
            "            NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS NOINHERIT;") in text


def test_restore_verify_keeps_owners_and_acls_and_only_touches_its_temporary_database() -> None:
    text = RESTORE_VERIFY.read_text(encoding="utf-8")
    assert subprocess.run(["bash", "-n", str(RESTORE_VERIFY)], capture_output=True, check=False).returncode == 0
    script = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    commands = [line for line in script.splitlines() if "pg_restore" in line or "pg_dump" in line]
    assert commands and not any("--no-owner" in line or "--no-acl" in line for line in commands)
    assert "pg_restore --exit-on-error --no-tablespaces" in script and "--dbname='$VERIFY_DB'\"" in script
    assert "dropdb --if-exists --force" in script and "trap 'cleanup $?' EXIT" in script
    assert script.index("v14_6b2_cluster_roles.sql") < script.index("createdb")
    assert "REVOKE TEMPORARY ON DATABASE" in script
    assert script.count("\\$POSTGRES_DB") == 2  # the live database is only read: role check and fingerprint
    for check in ("v14_6b2_security_checks.sql", "v14_6b1_security_checks.sql"):
        assert check in script


# ---------------------------------------------------------------- PostgreSQL

pg = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")
pg_psql = pytest.mark.skipif(not PG_DSN or shutil.which("psql") is None, reason="AEGIS_TEST_PG_DSN or psql unavailable")


def new_database(*extra: str, through: str = "0014") -> str:
    """Throw-away database: 0001-0012 (+0013, +0014 by default) and optional extra migrations."""
    import psycopg
    from psycopg.conninfo import make_conninfo

    name = "aegis_oh_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
    dsn = make_conninfo(PG_DSN, dbname=name)
    files = list(sd.BASE)
    if through in ("0013", "0014"):
        files.append(MIGRATION_0013.name)
    if through == "0014":
        files.append(MIGRATION.name)
    with psycopg.connect(dsn, autocommit=True) as connection:
        for migration in [*files, *extra]:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))
    return dsn


drop_database = sd.drop_database
superuser = sd.superuser
current_database = sd.current_database


@pytest.fixture(scope="module")
def db_0014():
    dsn = new_database()
    yield dsn
    drop_database(dsn)


@pytest.fixture
def db_0013():
    dsn = new_database(through="0013")
    yield dsn
    drop_database(dsn)


def apply(dsn: str, path: Path = MIGRATION) -> None:
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(path.read_text(encoding="utf-8"))


def rows(dsn: str, query: str, params=()) -> list[tuple]:
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        # No parameters: pass None so that a literal % (LIKE 'pg\_%') is not read as a placeholder.
        return connection.execute(query, params or None).fetchall()


def run_psql(dsn: str, script: Path, **variables: str) -> subprocess.CompletedProcess:
    command = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"]
    for key, value in variables.items():
        command += ["-v", f"{key}={value}"]
    return subprocess.run([*command, "-f", str(script)], capture_output=True, text=True, check=False)


def scenario(dsn: str) -> str:
    """Seeds the eligible fixture and runs every function; returns the deterministic transcript."""
    seeded = run_psql(dsn, SEED)
    assert seeded.returncode == 0 and "blockers:none" in seeded.stdout, seeded.stdout + seeded.stderr
    done = subprocess.run(["psql", dsn, "-X", "-q", "-f", str(SCENARIO)], capture_output=True, text=True, check=False)
    assert done.returncode == 0, done.stderr
    # psql prefixes errors with the script path and line: keep only the message.
    return re.sub(r"psql:[^:]+:\d+: ", "", done.stdout + done.stderr)


@pg
def test_all_ten_functions_are_owned_by_a_nologin_non_superuser_without_attributes(db_0014) -> None:
    owners = rows(db_0014, """
        SELECT p.oid::regprocedure::text, r.rolname, r.rolsuper, r.rolcanlogin, r.rolcreatedb, r.rolcreaterole,
               r.rolreplication, r.rolbypassrls, r.rolinherit, p.proconfig
          FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace JOIN pg_roles r ON r.oid = p.proowner
         WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_%'""")
    assert {row[0] for row in owners} == DEFINER_FUNCTIONS
    for signature, owner, *attributes, config in owners:
        assert owner == OWNER, signature
        assert attributes == [False] * 7, signature
        assert config == ["search_path=pg_catalog, public, pg_temp"], signature
    assert rows(db_0014, "SELECT count(*) FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
                         "WHERE p.prosecdef AND r.rolsuper")[0][0] == 0
    (password, members, owned_other) = rows(db_0014, """
        SELECT (SELECT rolpassword IS NOT NULL FROM pg_authid WHERE rolname = %s),
               (SELECT count(*) FROM pg_auth_members WHERE roleid = %s::regrole OR member = %s::regrole),
               (SELECT count(*) FROM pg_class WHERE relowner = %s::regrole)
             + (SELECT count(*) FROM pg_namespace WHERE nspowner = %s::regrole)
             + (SELECT count(*) FROM pg_database WHERE datdba = %s::regrole)
             + (SELECT count(*) FROM pg_type WHERE typowner = %s::regrole)""", (OWNER,) * 7)[0]
    assert (password, members, owned_other) == (False, 0, 0)


@pg
def test_no_temp_and_no_create_for_public_app_worker_and_the_owner(db_0014) -> None:
    database = current_database(db_0014)
    for role in ("aegis_app", "aegis_worker", OWNER):
        temp, create_db, create_public = rows(
            db_0014, "SELECT has_database_privilege(%s, %s, 'TEMPORARY'), has_database_privilege(%s, %s, 'CREATE'), "
                     "has_schema_privilege(%s, 'public', 'CREATE')", (role, database, role, database, role))[0]
        assert (temp, create_db, create_public) == (False, False, False), role
    public = rows(db_0014, "SELECT array_agg(a.privilege_type ORDER BY a.privilege_type) FROM pg_database d, "
                           "aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a "
                           "WHERE d.datname = %s AND a.grantee = 0", (database,))[0][0]
    assert public == ["CONNECT"]


MATRIX_SQL = """
    SELECT r, c.relname, p, has_table_privilege(r, c.oid, p)
      FROM unnest(ARRAY['aegis_app', 'aegis_worker']) r,
           pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace,
           unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']) p
     WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm')
    UNION ALL
    SELECT r, c.relname || '.' || a.attname, p, has_column_privilege(r, c.oid, a.attnum, p)
      FROM unnest(ARRAY['aegis_app', 'aegis_worker']) r,
           pg_attribute a JOIN pg_class c ON c.oid = a.attrelid JOIN pg_namespace n ON n.oid = c.relnamespace,
           unnest(ARRAY['SELECT', 'INSERT', 'UPDATE']) p
     WHERE n.nspname = 'public' AND c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped
    UNION ALL
    SELECT r, c.relname, 'USAGE', has_sequence_privilege(r, c.oid, 'USAGE')
      FROM unnest(ARRAY['aegis_app', 'aegis_worker']) r, pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
     WHERE n.nspname = 'public' AND c.relkind = 'S'
    UNION ALL
    SELECT r, p.oid::regprocedure::text, 'EXECUTE', has_function_privilege(r, p.oid, 'EXECUTE')
      FROM unnest(ARRAY['aegis_app', 'aegis_worker', 'PUBLIC']) r, pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
     WHERE n.nspname = 'public' AND r <> 'PUBLIC'
    ORDER BY 1, 2, 3"""

ACL_SQL = """
    SELECT p.oid::regprocedure::text, CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE pg_get_userbyid(a.grantee) END,
           a.privilege_type, a.is_grantable
      FROM pg_proc p, aclexplode(coalesce(p.proacl, acldefault('f', p.proowner))) a
     WHERE p.prosecdef AND a.grantee <> p.proowner
     ORDER BY 1, 2, 3"""


@pg
def test_0014_keeps_every_privilege_of_app_and_worker_and_the_execute_acl(db_0013) -> None:
    """Table, column, sequence and function privileges of aegis_app/aegis_worker and the
    EXECUTE ACL entries (grantee, privilege, grant option) are identical before and after 0014."""
    before, acl_before = rows(db_0013, MATRIX_SQL), rows(db_0013, ACL_SQL)
    apply(db_0013)
    after, acl_after = rows(db_0013, MATRIX_SQL), rows(db_0013, ACL_SQL)
    assert before == after and len(before) > 1000
    assert acl_before == acl_after
    assert {(grantee, signature.split("(")[0]) for signature, grantee, *_ in acl_after} == EXECUTE_MATRIX
    worker = [row for row in after if row[0] == "aegis_worker" and row[2] != "EXECUTE" and row[3]]
    assert worker == []  # still no table, column or sequence privilege


@pg
def test_app_and_worker_cannot_set_role_to_the_owner(db_0014) -> None:
    import psycopg
    from psycopg.conninfo import make_conninfo

    password = "t-" + secrets.token_hex(12)
    superuser(db_0014, f"ALTER ROLE aegis_app PASSWORD '{password}'",
              f"ALTER ROLE aegis_worker LOGIN PASSWORD '{password}'")
    try:
        for role in ("aegis_app", "aegis_worker"):
            with psycopg.connect(make_conninfo(db_0014, user=role, password=password), autocommit=True) as connection:
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    connection.execute(f"SET ROLE {OWNER}")
                with pytest.raises(psycopg.errors.InsufficientPrivilege):
                    connection.execute(f"SET SESSION AUTHORIZATION {OWNER}")
        assert rows(db_0014, "SELECT pg_has_role('aegis_app', %s, 'MEMBER'), pg_has_role('aegis_worker', %s, 'MEMBER')",
                    (OWNER, OWNER))[0] == (False, False)
        with pytest.raises(psycopg.OperationalError):  # NOLOGIN
            psycopg.connect(make_conninfo(db_0014, user=OWNER, password=password)).close()
    finally:
        superuser(db_0014, "ALTER ROLE aegis_worker NOLOGIN PASSWORD NULL")


@pg_psql
def test_every_function_behaves_exactly_as_with_the_superuser_owner() -> None:
    """Happy paths (enqueue, cancel, claim, heartbeat, input, complete, fail with retry and
    terminal, reap by app and worker, revoke) and refusals (duplicate, non-admin, cross-tenant
    enqueue/cancel/revoke, bad parameters, stale/forged leases, direct table and function access)
    produce the same transcript on 0013 (superuser owner) and 0014 (aegis_function_owner)."""
    reference, hardened = new_database(through="0013"), new_database()
    try:
        expected, actual = scenario(reference), scenario(hardened)
    finally:
        drop_database(reference)
        drop_database(hardened)
    assert actual == expected
    for line in ("job1 status queued", "ERROR:  prepare jobs require an active administrator",
                 "ERROR:  feature mapping not found", "cancel other org false", "cancel true",
                 "ERROR:  invalid claim parameters", "claimed job2 true", "heartbeat true", "heartbeat wrong token false",
                 "input approvals 2", "input wrong token null true", "complete true", "complete again false",
                 "fail retryable -> queued", "fail stale token -> null", "fail terminal -> failed",
                 "heartbeat expired false", "reap app 1", "reap worker 0",
                 "ERROR:  permission denied for function ml_prep_job_audit",
                 "ERROR:  permission denied for table ml_training_prep_job",
                 "ERROR:  feature mappings are revoked only by the administrative procedure",
                 "ERROR:  revocation requires an active administrator of the organization", "mapping revoked",
                 "ERROR:  feature mapping is not approved", "member of function owner: app false, worker false",
                 "jobs cancelled:0:-,failed:2:policy.blocked,queued:1:-,succeeded:1:-", "ml_training_run 0"):
        assert line in actual, line
    assert "permission denied for table" not in actual.split("== 6")[0]  # no privilege error on any happy path


@pg_psql
def test_every_privilege_of_the_owner_is_needed() -> None:
    """Minimality: revoking any single table/column privilege of aegis_function_owner makes the
    scenario fail with a permission error (each one is used by an executed statement)."""
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    template = new_database()
    try:
        seeded = run_psql(template, SEED)
        assert seeded.returncode == 0, seeded.stderr
        template_name = conninfo_to_dict(template)["dbname"]
        privileges = rows(template, f"""
            SELECT c.relname, NULL::text, a.privilege_type FROM pg_class c, aclexplode(c.relacl) a
             WHERE a.grantee = '{OWNER}'::regrole
            UNION ALL
            SELECT c.relname, att.attname, a.privilege_type
              FROM pg_attribute att JOIN pg_class c ON c.oid = att.attrelid, aclexplode(att.attacl) a
             WHERE a.grantee = '{OWNER}'::regrole ORDER BY 1, 2, 3""")
        assert len(privileges) == 114
        baseline = None
        unused = []
        for table, column, privilege in [(None, None, None), *privileges]:
            name = "aegis_oh_m_" + secrets.token_hex(4)
            with psycopg.connect(PG_DSN, autocommit=True) as admin:
                admin.execute(f'CREATE DATABASE "{name}" TEMPLATE "{template_name}"')
            dsn = make_conninfo(PG_DSN, dbname=name)
            try:
                if table:
                    target = f"{privilege} ({column}) ON {table}" if column else f"{privilege} ON {table}"
                    superuser(dsn, f"REVOKE {target} FROM {OWNER}")
                done = subprocess.run(["psql", dsn, "-X", "-q", "-f", str(SCENARIO)], capture_output=True, text=True,
                                      check=False)
                transcript = re.sub(r"psql:[^:]+:\d+: ", "", done.stdout + done.stderr)
            finally:
                drop_database(dsn)
            if table is None:
                baseline = transcript
                assert "permission denied for table" not in transcript.split("== 6")[0]
            elif transcript == baseline or f"permission denied for table {table}" not in transcript:
                unused.append((table, column, privilege))
        assert unused == []
    finally:
        drop_database(template)


@pg
def test_exploit_regression_stays_closed_under_the_new_owner(db_0014) -> None:
    import psycopg

    for role in ("aegis_worker", "aegis_app"):
        with psycopg.connect(db_0014, autocommit=True) as connection:
            connection.execute(f"SET ROLE {role}")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute("CREATE TEMP TABLE ml_training_prep_job (id uuid)")
    database = current_database(db_0014)
    superuser(db_0014, f'GRANT TEMPORARY ON DATABASE "{database}" TO aegis_worker, aegis_app')
    try:
        assert sd.forged_heartbeat(db_0014) is False
        assert sd.hijacked_reap(db_0014) == ("reaped 0", "running")
    finally:
        superuser(db_0014, f'REVOKE TEMPORARY ON DATABASE "{database}" FROM aegis_worker, aegis_app')


@pg
def test_ml_training_run_stays_empty_and_blocked_also_for_the_owner(db_0014) -> None:
    import psycopg

    assert rows(db_0014, "SELECT count(*) FROM ml_training_run")[0][0] == 0
    for role in ("aegis_app", "aegis_worker", OWNER):
        with psycopg.connect(db_0014, autocommit=True) as connection:
            connection.execute(f"SET ROLE {role}")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute("INSERT INTO ml_training_run DEFAULT VALUES")
    assert rows(db_0014, "SELECT has_table_privilege(%s, 'ml_training_run', 'SELECT,INSERT,UPDATE,DELETE')",
                (OWNER,))[0][0] is False


@pg
def test_0014_needs_0013_and_is_idempotent(db_0014) -> None:
    import psycopg

    apply(db_0014)  # second run: strict re-check, same grants, registered once
    assert rows(db_0014, "SELECT count(*) FROM schema_migrations WHERE version = '0014'")[0][0] == 1
    unpatched = new_database(through="0012")
    try:
        with pytest.raises(psycopg.errors.RaiseException, match="requires migration 0013"):
            apply(unpatched)
        assert rows(unpatched, "SELECT count(*) FROM pg_proc p JOIN pg_roles r ON r.oid = p.proowner "
                               "WHERE p.prosecdef AND r.rolname = %s", (OWNER,))[0][0] == 0
    finally:
        drop_database(unpatched)


@pg
@pytest.mark.parametrize("tamper,undo,message", [
    (f"ALTER ROLE {OWNER} LOGIN", f"ALTER ROLE {OWNER} NOLOGIN", "unexpected attributes"),
    (f"ALTER ROLE {OWNER} INHERIT", f"ALTER ROLE {OWNER} NOINHERIT", "unexpected attributes"),
    (f"ALTER ROLE {OWNER} PASSWORD 'tamper-password-1'", f"ALTER ROLE {OWNER} PASSWORD NULL", "unexpected attributes"),
    (f"GRANT {OWNER} TO aegis_app", f"REVOKE {OWNER} FROM aegis_app", "no role membership"),
    (f"GRANT aegis_app TO {OWNER}", f"REVOKE aegis_app FROM {OWNER}", "no role membership"),
    (f"GRANT DELETE ON ml_training_prep_job TO {OWNER}", f"REVOKE DELETE ON ml_training_prep_job FROM {OWNER}",
     "unexpected table privileges"),
    (f"GRANT SELECT (password_hash) ON app_user TO {OWNER}", f"REVOKE SELECT (password_hash) ON app_user FROM {OWNER}",
     "unexpected column privileges"),
    (f"GRANT TEMPORARY ON DATABASE {{db}} TO {OWNER}", f"REVOKE TEMPORARY ON DATABASE {{db}} FROM {OWNER}",
     "TEMPORARY or CREATE"),
    ("GRANT EXECUTE ON FUNCTION ml_prep_job_input(uuid, uuid) TO PUBLIC",
     "REVOKE EXECUTE ON FUNCTION ml_prep_job_input(uuid, uuid) FROM PUBLIC", "EXECUTE matrix changed"),
    ("GRANT EXECUTE ON FUNCTION ml_prep_job_claim(text, integer) TO aegis_app",
     "REVOKE EXECUTE ON FUNCTION ml_prep_job_claim(text, integer) FROM aegis_app", "EXECUTE matrix changed"),
    ("CREATE FUNCTION public.zz_definer() RETURNS int LANGUAGE sql SECURITY DEFINER "
     "SET search_path = pg_catalog, public, pg_temp AS 'SELECT 1'", "DROP FUNCTION public.zz_definer()",
     "expected exactly the 10 AEGIS SECURITY DEFINER functions"),
    ("ALTER FUNCTION ml_prep_job_reap() RESET search_path",
     "ALTER FUNCTION ml_prep_job_reap() SET search_path = pg_catalog, public, pg_temp", "search_path"),
    ("GRANT CREATE ON SCHEMA public TO aegis_worker", "REVOKE CREATE ON SCHEMA public FROM aegis_worker",
     "regained TEMPORARY or CREATE"),
])
def test_0014_refuses_tampered_roles_and_catalogs(db_0014, tamper, undo, message) -> None:
    import psycopg

    database = f'"{current_database(db_0014)}"'
    superuser(db_0014, tamper.format(db=database))
    try:
        with pytest.raises(psycopg.errors.RaiseException, match=message):
            apply(db_0014)
    finally:
        superuser(db_0014, undo.format(db=database))
    apply(db_0014)  # clean again


@pg_psql
def test_release_and_security_checks_pass_after_0014(db_0014) -> None:
    done = run_psql(db_0014, CHECKS)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "V14.6b.2 security checks: PASS" in done.stdout
    for line in ("PASS: 10 SECURITY DEFINER functions, owner aegis_function_owner (not superuser, NOLOGIN",
                 "PASS: EXECUTE matrix unchanged (aegis_app 4 functions, aegis_worker 6 functions, no PUBLIC)",
                 "PASS: aegis_function_owner NOLOGIN NOINHERIT, no membership, owns only the 10 functions",
                 "PASS: no TEMPORARY and no CREATE on public for PUBLIC, aegis_app, aegis_worker, aegis_function_owner",
                 "PASS: aegis_worker without table privileges, NOLOGIN, no sessions; ml_training_run = 0; prepare jobs = 0"):
        assert line in done.stderr, line
    for signature in DEFINER_FUNCTIONS:
        assert signature.split("(")[0] in done.stdout
    for script, marker in ((CHECKS_0013, "V14.6b.1 security checks: PASS"), (RELEASE_CHECKS, "V14.6b release checks: PASS")):
        other = run_psql(db_0014, script)
        assert other.returncode == 0 and marker in other.stdout, other.stdout + other.stderr


@pg_psql
def test_checks_fail_before_0014_and_report_the_superuser_owner(db_0013) -> None:
    report = run_psql(db_0013, CHECKS, report_only="1")
    assert report.returncode == 0 and "SUPERUSER" in report.stdout
    failed = run_psql(db_0013, CHECKS)
    assert failed.returncode != 0 and "migration 0014 is not registered" in failed.stderr


@pg_psql
@pytest.mark.parametrize("drift,undo,expected", [
    ("ALTER FUNCTION ml_prep_job_reap() OWNER TO {su}", f"ALTER FUNCTION ml_prep_job_reap() OWNER TO {OWNER}",
     "owned by a superuser"),
    (f"ALTER ROLE {OWNER} LOGIN", f"ALTER ROLE {OWNER} NOLOGIN", "LOGIN/administrative attributes"),
    (f"ALTER ROLE {OWNER} CREATEROLE", f"ALTER ROLE {OWNER} NOCREATEROLE", "LOGIN/administrative attributes"),
    (f"GRANT {OWNER} TO aegis_worker", f"REVOKE {OWNER} FROM aegis_worker", "attribute or a membership"),
    ("GRANT EXECUTE ON FUNCTION ml_prep_job_audit(ml_training_prep_job, uuid, text, text, text, text, text) TO aegis_app",
     "REVOKE EXECUTE ON FUNCTION ml_prep_job_audit(ml_training_prep_job, uuid, text, text, text, text, text) FROM aegis_app",
     "EXECUTE matrix differs"),
    (f"GRANT UPDATE ON audit_event TO {OWNER}", f"REVOKE UPDATE ON audit_event FROM {OWNER}", "outside the 0014 set"),
    (f"GRANT TEMPORARY ON DATABASE {{db}} TO {OWNER}", f"REVOKE TEMPORARY ON DATABASE {{db}} FROM {OWNER}",
     "outside the 0014 set"),
    ("GRANT TEMPORARY ON DATABASE {db} TO aegis_app", "REVOKE TEMPORARY ON DATABASE {db} FROM aegis_app",
     "TEMPORARY or CREATE for aegis_app"),
    ("ALTER FUNCTION ml_prep_job_reap() SET search_path = public, pg_temp",
     "ALTER FUNCTION ml_prep_job_reap() SET search_path = pg_catalog, public, pg_temp", "without search_path"),
    ("CREATE SCHEMA zz_extra; CREATE FUNCTION zz_extra.f() RETURNS int LANGUAGE sql SECURITY DEFINER "
     "SET search_path = pg_catalog, public, pg_temp AS 'SELECT 1'", "DROP SCHEMA zz_extra CASCADE",
     "expected 10 SECURITY DEFINER functions, found 11"),
    ("ALTER ROLE aegis_worker LOGIN", "ALTER ROLE aegis_worker NOLOGIN", "NOLOGIN without sessions until C4"),
])
def test_security_checks_detect_every_drift(db_0014, drift, undo, expected) -> None:
    database = f'"{current_database(db_0014)}"'
    su = rows(db_0014, "SELECT current_user")[0][0]
    superuser(db_0014, drift.format(db=database, su=su))
    try:
        done = run_psql(db_0014, CHECKS)
        assert done.returncode != 0 and "CHECK FAILED" in done.stderr and expected in done.stderr, done.stderr
    finally:
        superuser(db_0014, undo.format(db=database, su=su))
    assert run_psql(db_0014, CHECKS).returncode == 0


@pg_psql
def test_cluster_roles_script_checks_without_changing_anything(db_0014) -> None:
    before = rows(db_0014, "SELECT rolname, rolcanlogin, rolinherit FROM pg_roles WHERE rolname LIKE 'aegis\\_%' ORDER BY 1")
    done = run_psql(db_0014, ROLES)
    assert done.returncode == 0 and "PASS: aegis_app and aegis_worker exist" in done.stderr, done.stderr
    assert "created role" not in done.stderr
    assert rows(db_0014, "SELECT rolname, rolcanlogin, rolinherit FROM pg_roles WHERE rolname LIKE 'aegis\\_%' ORDER BY 1") == before
    superuser(db_0014, f"ALTER ROLE {OWNER} LOGIN")
    try:
        tampered = run_psql(db_0014, ROLES, create_function_owner="1")
        assert tampered.returncode != 0 and "unexpected attributes" in tampered.stderr
    finally:
        superuser(db_0014, f"ALTER ROLE {OWNER} NOLOGIN")


def pg_tools_match_server() -> bool:
    if not PG_DSN or not (shutil.which("pg_dump") and shutil.which("pg_restore") and shutil.which("psql")):
        return False
    client = subprocess.run(["pg_dump", "--version"], capture_output=True, text=True, check=False).stdout
    server = subprocess.run(["psql", PG_DSN, "-XtAc", "SHOW server_version_num"], capture_output=True, text=True,
                            check=False).stdout.strip()
    found = re.search(r"(\d+)\.", client)
    return bool(found and server.isdigit() and int(found.group(1)) >= int(server) // 10000)


@pytest.mark.skipif(not pg_tools_match_server(), reason="pg_dump/pg_restore of the server major version unavailable")
def test_dump_with_owners_and_acls_restores_owner_and_privileges(tmp_path) -> None:
    """Restore of a dump that keeps owners and privileges: roles exist first (cluster roles
    script), the copy has the same owners and ACLs, the 0013 database-level REVOKE TEMPORARY is
    re-applied (not part of pg_dump) and the security checks pass without re-running 0014. A
    --no-owner --no-acl dump (scripts/aegis_backup.sh) loses them, which 0014 detects."""
    import psycopg
    from psycopg.conninfo import make_conninfo

    source = new_database()
    copies = []
    try:
        assert run_psql(source, SEED).returncode == 0
        dump = tmp_path / "owner_acl.dump"
        subprocess.run(["pg_dump", "--format=custom", f"--file={dump}", source], check=True)
        listing = subprocess.run(["pg_restore", "--list", str(dump)], capture_output=True, text=True, check=True).stdout
        assert len(re.findall(rf"FUNCTION public ml_\w+\(.*\) {OWNER}$", listing, re.M)) == 10
        roles = run_psql(source, ROLES)
        assert roles.returncode == 0, roles.stderr
        name = "aegis_oh_r_" + secrets.token_hex(4)
        with psycopg.connect(PG_DSN, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{name}"')
        copy = make_conninfo(PG_DSN, dbname=name)
        copies.append(copy)
        subprocess.run(["pg_restore", "--exit-on-error", "--no-tablespaces", f"--dbname={copy}", str(dump)], check=True)
        superuser(copy, f'REVOKE TEMPORARY ON DATABASE "{name}" FROM PUBLIC, aegis_app, aegis_worker')
        fingerprint = ("SELECT p.oid::regprocedure::text, pg_get_userbyid(p.proowner), "
                       "coalesce(p.proacl, acldefault('f', p.proowner))::text FROM pg_proc p "
                       "JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public' "
                       "UNION ALL SELECT c.relname || '.' || a.attname, '', a.attacl::text FROM pg_attribute a "
                       "JOIN pg_class c ON c.oid = a.attrelid WHERE a.attacl IS NOT NULL "
                       "UNION ALL SELECT c.relname, pg_get_userbyid(c.relowner), "
                       "coalesce(c.relacl, acldefault('r', c.relowner))::text FROM pg_class c "
                       "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = 'public' AND c.relkind = 'r' "
                       "ORDER BY 1, 2")
        assert rows(copy, fingerprint) == rows(source, fingerprint)
        checks = run_psql(copy, CHECKS)
        assert checks.returncode == 0 and "V14.6b.2 security checks: PASS" in checks.stdout, checks.stderr
        apply(copy)  # 0014 on the restored copy: nothing to do, verification passes

        # The existing --no-owner --no-acl backup format loses owners and grants.
        bare = tmp_path / "bare.dump"
        subprocess.run(["pg_dump", "--format=custom", "--no-owner", "--no-acl", f"--file={bare}", source], check=True)
        name = "aegis_oh_r_" + secrets.token_hex(4)
        with psycopg.connect(PG_DSN, autocommit=True) as admin:
            admin.execute(f'CREATE DATABASE "{name}"')
        bare_copy = make_conninfo(PG_DSN, dbname=name)
        copies.append(bare_copy)
        subprocess.run(["pg_restore", "--exit-on-error", "--no-owner", "--no-acl", f"--dbname={bare_copy}", str(bare)],
                       check=True)
        assert run_psql(bare_copy, CHECKS).returncode != 0
        with pytest.raises(psycopg.errors.RaiseException, match="default \\(PUBLIC\\) EXECUTE ACL|unsafe owner"):
            apply(bare_copy)
    finally:
        for dsn in copies:
            drop_database(dsn)
        drop_database(source)
