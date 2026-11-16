"""V14.6b security hotfix 0.16.1: migration 0013 (SECURITY DEFINER hardening).

Static checks always run. The PostgreSQL tests (AEGIS_TEST_PG_DSN with a superuser,
psql for the release-check scripts) build throw-away databases only:

* the exploit regression first proves on a 0012 schema that a temporary "shadow"
  table changes what SECURITY DEFINER functions do (a forged lease accepted by
  ml_prep_job_heartbeat for aegis_worker; ml_prep_job_reap hijacked for aegis_app),
  then applies 0013 and proves the same shadow has no effect even when TEMPORARY is
  granted again on purpose;
* privilege, catalog and release-check tests run on 0001-0013.

Never run any of this against an installed server.
"""

from __future__ import annotations

import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
MIGRATION = ROOT / "migrations" / "0013_security_definer_hardening.sql"
CHECKS = ROOT / "scripts" / "v14_6b1_security_checks.sql"
RELEASE_CHECKS = ROOT / "scripts" / "v14_6b_release_checks.sql"
PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
BASE = [
    "0001_foundation/0001_foundation.up.sql",
    "0002_simulation/0002_simulation.up.sql",
    "0002_ml_foundation.sql",
    "0003_risk_response.sql",
    "0004_migration_registry_repair.sql",
    "0005_external_ml_dataset_foundation.sql",
    "0006_external_dataset_validation_jobs.sql",
    "0007_dataset_privacy_quality_provenance.sql",
    "0008_external_dataset_approval.sql",
    "0009_external_training_mapping.sql",
    "0010_external_mapping_continuous_target.sql",
    "0011_external_dataset_reprofiling.sql",
    "0012_external_training_prep_worker.sql",
]
DEFINER_FUNCTIONS = {
    "ml_feature_mapping_revoke(uuid,uuid,text,text)",
    "ml_prep_job_audit(ml_training_prep_job,uuid,text,text,text,text,text)",
    "ml_prep_job_enqueue(uuid,uuid,uuid,uuid,text,jsonb,text,text)",
    "ml_prep_job_cancel(uuid,uuid,uuid,text)",
    "ml_prep_job_claim(text,integer)",
    "ml_prep_job_heartbeat(uuid,uuid,integer)",
    "ml_prep_job_complete(uuid,uuid,jsonb,text)",
    "ml_prep_job_fail(uuid,uuid,text)",
    "ml_prep_job_reap()",
    "ml_prep_job_input(uuid,uuid)",
}
WORKER_FUNCTIONS = "ml_prep_job_claim,ml_prep_job_complete,ml_prep_job_fail,ml_prep_job_heartbeat,ml_prep_job_input,ml_prep_job_reap"
FORGED_JOB = "11111111-1111-4111-8111-111111111111"
FORGED_TOKEN = "22222222-2222-4222-8222-222222222222"


def code(text: str) -> str:
    return "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("--"))


# --------------------------------------------------------------------- static


def test_0013_is_transactional_forward_only_and_registered() -> None:
    sql = MIGRATION.read_text(encoding="utf-8")
    body = code(sql)
    assert "\nBEGIN;" in sql and sql.rstrip().endswith("COMMIT;")
    assert re.findall(r"VALUES \('(\d{4})'", sql) == ["0013"]
    for forbidden in ("ALTER TABLE", "DROP ", "TRUNCATE", "DELETE FROM", "UPDATE ", "CREATE TABLE", "CREATE OR REPLACE",
                      "REVOKE CONNECT", "GRANT ", "SECURITY INVOKER", "OWNER TO"):
        assert forbidden not in body, forbidden
    assert [m for m in re.findall(r"INSERT INTO (\w+)", body)] == ["schema_migrations"]


def test_0013_pins_pg_temp_last_on_every_security_definer_function_of_the_migrations() -> None:
    body = code(MIGRATION.read_text(encoding="utf-8"))
    altered = {re.sub(r"\s+", "", m) for m in re.findall(
        r"ALTER FUNCTION (\w+\([^)]*\))\s+SET search_path = pg_catalog, public, pg_temp;", body)}
    assert altered == DEFINER_FUNCTIONS
    # Every SECURITY DEFINER function ever created by a migration is covered.
    created = set()
    for path in sorted((ROOT / "migrations").rglob("*.sql")):
        for name in re.findall(r"CREATE OR REPLACE FUNCTION (\w+)\((?:(?!\$\$).)*?SECURITY DEFINER",
                               path.read_text(encoding="utf-8"), re.S):
            created.add(name)
    assert created == {signature.split("(")[0] for signature in DEFINER_FUNCTIONS}
    assert "REVOKE TEMPORARY ON DATABASE %I FROM PUBLIC, aegis_app, aegis_worker" in body
    assert "REVOKE CREATE ON SCHEMA public FROM PUBLIC, aegis_app, aegis_worker;" in body


def test_security_checks_are_read_only_and_dynamic() -> None:
    sql = CHECKS.read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY;" in sql and sql.count("ROLLBACK;") == 2
    body = re.sub(r"'[^']*'", "''", code(sql)).upper()  # string literals (messages, privilege names) removed
    for statement in ("CREATE ", "ALTER ", "DROP ", "GRANT ", "REVOKE ", "INSERT ", "UPDATE ", "DELETE ", "TEMP TABLE"):
        assert statement not in body, statement
    # The function list comes from pg_proc, not from a fixed list.
    assert "WHERE p.prosecdef" in sql and "n.nspname NOT IN ('pg_catalog', 'information_schema')" in sql
    assert "pg_get_userbyid(p.proowner) AS owner" in sql


# ---------------------------------------------------------------- PostgreSQL

pg = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")
pg_psql = pytest.mark.skipif(not PG_DSN or shutil.which("psql") is None, reason="AEGIS_TEST_PG_DSN or psql unavailable")


def new_database(through_0013: bool) -> str:
    import psycopg
    from psycopg.conninfo import make_conninfo

    name = "aegis_sd_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
    dsn = make_conninfo(PG_DSN, dbname=name)
    files = [*BASE, *(["0013_security_definer_hardening.sql"] if through_0013 else [])]
    with psycopg.connect(dsn, autocommit=True) as connection:
        for migration in files:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))
    return dsn


def drop_database(dsn: str) -> None:
    import psycopg
    from psycopg.conninfo import conninfo_to_dict

    name = conninfo_to_dict(dsn)["dbname"]
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


@pytest.fixture
def db_0012():
    dsn = new_database(through_0013=False)
    yield dsn
    drop_database(dsn)


@pytest.fixture(scope="module")
def db_0013():
    dsn = new_database(through_0013=True)
    yield dsn
    drop_database(dsn)


def apply_0013(dsn: str) -> None:
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(MIGRATION.read_text(encoding="utf-8"))


def forged_heartbeat(dsn: str) -> bool:
    """aegis_worker shadows ml_training_prep_job with a temporary table holding a forged lease."""
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute("SET ROLE aegis_worker")
        connection.execute(
            "CREATE TEMP TABLE ml_training_prep_job (id uuid, status text, lease_token uuid, "
            "lease_expires_at timestamptz, heartbeat_at timestamptz, updated_at timestamptz)")
        connection.execute("INSERT INTO pg_temp.ml_training_prep_job VALUES (%s, 'running', %s, now() + interval '1 hour', "
                           "now(), now())", (FORGED_JOB, FORGED_TOKEN))
        return connection.execute("SELECT ml_prep_job_heartbeat(%s, %s, 60)", (FORGED_JOB, FORGED_TOKEN)).fetchone()[0]


def hijacked_reap(dsn: str) -> tuple[str, str]:
    """aegis_app shadows ml_training_prep_job with an expired 'running' row and calls ml_prep_job_reap()."""
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute("SET ROLE aegis_app")
        connection.execute(
            "CREATE TEMP TABLE ml_training_prep_job (id uuid, status text, attempt int, max_attempts int, "
            "lease_owner text, lease_token uuid, lease_expires_at timestamptz, failure_code text, "
            "finished_at timestamptz, updated_at timestamptz)")
        connection.execute("INSERT INTO pg_temp.ml_training_prep_job VALUES (gen_random_uuid(), 'running', 1, 3, 'x', "
                           "gen_random_uuid(), now() - interval '1 hour')")
        try:
            outcome = f"reaped {connection.execute('SELECT ml_prep_job_reap()').fetchone()[0]}"
        except psycopg.Error as error:
            outcome = f"error {type(error).__name__}: {str(error).splitlines()[0]}"
        shadow = connection.execute("SELECT status FROM pg_temp.ml_training_prep_job").fetchone()[0]
        return outcome, shadow


def superuser(dsn: str, *statements: str) -> None:
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        for statement in statements:
            connection.execute(statement)


def current_database(dsn: str) -> str:
    from psycopg.conninfo import conninfo_to_dict

    return conninfo_to_dict(dsn)["dbname"]


@pg
def test_exploit_regression_shadow_tables_work_on_0012_and_stop_working_after_0013(db_0012) -> None:
    """PostgreSQL exploit regression (test databases only)."""
    # 0012: PUBLIC has TEMPORARY; pg_temp is implicitly searched first.
    assert forged_heartbeat(db_0012) is True  # a lease for a job that does not exist is accepted
    outcome, shadow = hijacked_reap(db_0012)
    # reap iterated over the shadow row and rewrote it (as the owner), then failed passing the
    # temporary row type to ml_prep_job_audit: the statement is rolled back, the shadow stays.
    assert outcome.startswith("error UndefinedFunction") and "ml_prep_job_audit(ml_training_prep_job" in outcome
    assert shadow == "running"

    apply_0013(db_0012)
    import psycopg

    for role in ("aegis_worker", "aegis_app"):  # no temporary objects any more
        with psycopg.connect(db_0012, autocommit=True) as connection:
            connection.execute(f"SET ROLE {role}")
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                connection.execute("CREATE TEMP TABLE ml_training_prep_job (id uuid)")
    # Even with TEMPORARY handed out again on purpose, pg_temp is searched last.
    database = current_database(db_0012)
    superuser(db_0012, f'GRANT TEMPORARY ON DATABASE "{database}" TO aegis_worker, aegis_app')
    try:
        assert forged_heartbeat(db_0012) is False
        assert hijacked_reap(db_0012) == ("reaped 0", "running")  # the shadow row is ignored
    finally:
        superuser(db_0012, f'REVOKE TEMPORARY ON DATABASE "{database}" FROM aegis_worker, aegis_app')


@pg
def test_temp_and_create_are_gone_for_public_app_and_worker_connect_stays(db_0013) -> None:
    import psycopg

    database = current_database(db_0013)
    with psycopg.connect(db_0013, autocommit=True) as connection:
        for role in ("aegis_app", "aegis_worker"):
            temp, create, connect = connection.execute(
                "SELECT has_database_privilege(%s, %s, 'TEMPORARY'), has_schema_privilege(%s, 'public', 'CREATE'), "
                "has_database_privilege(%s, %s, 'CONNECT')", (role, database, role, role, database)).fetchone()
            assert (temp, create) == (False, False), role
            assert connect is True, role
        public = connection.execute(
            "SELECT array_agg(a.privilege_type ORDER BY a.privilege_type) FROM pg_database d, "
            "aclexplode(coalesce(d.datacl, acldefault('d', d.datdba))) a WHERE d.datname = %s AND a.grantee = 0",
            (database,)).fetchone()[0]
        assert public == ["CONNECT"]
        assert not connection.execute(
            "SELECT count(*) FROM pg_namespace n, aclexplode(coalesce(n.nspacl, acldefault('n', n.nspowner))) a "
            "WHERE n.nspname = 'public' AND a.grantee = 0 AND a.privilege_type = 'CREATE'").fetchone()[0]


@pg
@pytest.mark.parametrize("role", ["aegis_app", "aegis_worker"])
@pytest.mark.parametrize("statement", [
    "CREATE TEMP TABLE ml_training_prep_job (id uuid)",
    "CREATE TEMPORARY VIEW audit_event AS SELECT 1 AS id",
    "CREATE TABLE public.shadow_probe (id int)",
])
def test_shadow_objects_are_refused(db_0013, role, statement) -> None:
    import psycopg

    with psycopg.connect(db_0013, autocommit=True) as connection:
        connection.execute(f"SET ROLE {role}")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute(statement)


@pg
def test_every_security_definer_function_has_pg_temp_last_and_keeps_its_owner(db_0013) -> None:
    import psycopg

    with psycopg.connect(db_0013, autocommit=True) as connection:
        rows = connection.execute(
            "SELECT p.oid::regprocedure::text, pg_get_userbyid(p.proowner), p.proconfig FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE p.prosecdef AND n.nspname NOT IN ('pg_catalog', 'information_schema') AND n.nspname NOT LIKE 'pg\\_%'"
        ).fetchall()
        owner = connection.execute("SELECT current_user").fetchone()[0]
    assert {row[0] for row in rows} == DEFINER_FUNCTIONS
    for signature, function_owner, config in rows:
        assert config == ["search_path=pg_catalog, public, pg_temp"], signature
        assert function_owner == owner, signature


@pg
def test_0013_changes_no_table_privilege_and_no_function_grant(db_0012) -> None:
    """aegis_app and aegis_worker keep exactly the operations they had (tables, sequences, functions)."""
    import psycopg

    matrix_sql = """
        SELECT r, c.relname, p, has_table_privilege(r, c.oid, p)
          FROM unnest(ARRAY['aegis_app', 'aegis_worker']) r,
               pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace,
               unnest(ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE', 'TRUNCATE', 'REFERENCES', 'TRIGGER']) p
         WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm')
        UNION ALL
        SELECT r, c.relname, 'USAGE', has_sequence_privilege(r, c.oid, 'USAGE')
          FROM unnest(ARRAY['aegis_app', 'aegis_worker']) r, pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relkind = 'S'
        UNION ALL
        SELECT r, p.oid::regprocedure::text, 'EXECUTE', has_function_privilege(r, p.oid, 'EXECUTE')
          FROM unnest(ARRAY['aegis_app', 'aegis_worker']) r, pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public'
         ORDER BY 1, 2, 3"""

    def matrix():
        with psycopg.connect(db_0012, autocommit=True) as connection:
            return connection.execute(matrix_sql).fetchall()

    before = matrix()
    apply_0013(db_0012)
    after = matrix()
    assert before == after and len(before) > 500
    worker_tables = [row for row in after if row[0] == "aegis_worker" and row[2] != "EXECUTE" and row[3]]
    assert worker_tables == []  # still no table or sequence privilege
    with psycopg.connect(db_0012, autocommit=True) as connection:
        granted = connection.execute(
            "SELECT string_agg(p.proname, ',' ORDER BY p.proname) FROM pg_proc p, aclexplode(p.proacl) a "
            "WHERE a.grantee = 'aegis_worker'::regrole AND a.privilege_type = 'EXECUTE'").fetchone()[0]
    assert granted == WORKER_FUNCTIONS


@pg
def test_ml_training_run_stays_empty_and_blocked(db_0013) -> None:
    import psycopg

    with psycopg.connect(db_0013, autocommit=True) as connection:
        assert connection.execute("SELECT count(*) FROM ml_training_run").fetchone()[0] == 0
        connection.execute("SET ROLE aegis_app")
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            connection.execute("INSERT INTO ml_training_run DEFAULT VALUES")


@pg
def test_0013_is_idempotent_and_needs_0012() -> None:
    import psycopg
    from psycopg.conninfo import make_conninfo

    dsn = new_database(through_0013=True)
    try:
        apply_0013(dsn)  # re-run: same result, registered once
        with psycopg.connect(dsn, autocommit=True) as connection:
            assert connection.execute("SELECT count(*) FROM schema_migrations WHERE version = '0013'").fetchone()[0] == 1
    finally:
        drop_database(dsn)
    name = "aegis_sd_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
    try:
        with psycopg.connect(make_conninfo(PG_DSN, dbname=name), autocommit=True) as connection:
            connection.execute((ROOT / "migrations" / BASE[0]).read_text(encoding="utf-8"))
            with pytest.raises(psycopg.errors.RaiseException, match="requires migration 0012"):
                connection.execute(MIGRATION.read_text(encoding="utf-8"))
    finally:
        with psycopg.connect(PG_DSN, autocommit=True) as admin:
            admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')


# ------------------------------------------------------------- release checks


def run_psql(dsn: str, script: Path, **variables: str) -> subprocess.CompletedProcess:
    command = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"]
    for key, value in variables.items():
        command += ["-v", f"{key}={value}"]
    return subprocess.run([*command, "-f", str(script)], capture_output=True, text=True, check=False)


@pg_psql
def test_release_and_security_checks_pass_after_0013(db_0013) -> None:
    security = run_psql(db_0013, CHECKS)
    assert security.returncode == 0, security.stdout + security.stderr
    assert "V14.6b.1 security checks: PASS" in security.stdout
    for line in ("PASS: 10 SECURITY DEFINER functions, all with search_path pg_catalog, public, pg_temp",
                 "PASS: no TEMPORARY and no CREATE on public for PUBLIC, aegis_app, aegis_worker",
                 "PASS: ml_training_run = 0; aegis_worker NOLOGIN, no sessions"):
        assert line in security.stderr, line
    for owner_line in DEFINER_FUNCTIONS:  # owners and search_path are listed in the report
        assert owner_line.split("(")[0] in security.stdout
    release = run_psql(db_0013, RELEASE_CHECKS)
    assert release.returncode == 0, release.stdout + release.stderr
    assert f"executes exactly 6 functions: {WORKER_FUNCTIONS}" in release.stderr


@pg_psql
def test_security_checks_fail_on_the_unpatched_0012_schema(db_0012) -> None:
    report = run_psql(db_0012, CHECKS, report_only="1")
    assert report.returncode == 0 and "pg_catalog, public | f" in report.stdout
    assert run_psql(db_0012, CHECKS).returncode != 0


@pg_psql
@pytest.mark.parametrize("drift,undo,expected", [
    ("ALTER FUNCTION ml_prep_job_reap() SET search_path = pg_catalog, public",
     "ALTER FUNCTION ml_prep_job_reap() SET search_path = pg_catalog, public, pg_temp", "without pg_temp last"),
    ("ALTER FUNCTION ml_prep_job_reap() RESET search_path",
     "ALTER FUNCTION ml_prep_job_reap() SET search_path = pg_catalog, public, pg_temp", "without pg_temp last"),
    ("CREATE FUNCTION public.zz_new_definer() RETURNS int LANGUAGE sql SECURITY DEFINER AS 'SELECT 1'",
     "DROP FUNCTION public.zz_new_definer()", "zz_new_definer"),
    ("CREATE SCHEMA zz_extra; CREATE FUNCTION zz_extra.f() RETURNS int LANGUAGE sql SECURITY DEFINER "
     "SET search_path = pg_catalog, public AS 'SELECT 1'", "DROP SCHEMA zz_extra CASCADE", "zz_extra.f()"),
    ("GRANT TEMPORARY ON DATABASE {db} TO aegis_app", "REVOKE TEMPORARY ON DATABASE {db} FROM aegis_app",
     "TEMPORARY on the database for aegis_app"),
    ("GRANT TEMPORARY ON DATABASE {db} TO PUBLIC", "REVOKE TEMPORARY ON DATABASE {db} FROM PUBLIC",
     "TEMPORARY on the database for"),
    ("GRANT CREATE ON SCHEMA public TO aegis_worker", "REVOKE CREATE ON SCHEMA public FROM aegis_worker",
     "CREATE on schema public for aegis_worker"),
    ("ALTER ROLE aegis_worker LOGIN", "ALTER ROLE aegis_worker NOLOGIN", "NOLOGIN without sessions until C4"),
])
def test_security_checks_detect_every_drift(db_0013, drift, undo, expected) -> None:
    database = f'"{current_database(db_0013)}"'
    superuser(db_0013, drift.format(db=database))
    try:
        done = run_psql(db_0013, CHECKS)
        assert done.returncode != 0 and "CHECK FAILED" in done.stderr and expected in done.stderr, done.stderr
    finally:
        superuser(db_0013, undo.format(db=database))
    assert run_psql(db_0013, CHECKS).returncode == 0
