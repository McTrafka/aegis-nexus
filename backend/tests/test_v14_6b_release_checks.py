"""V14.6b Stage 2C, C0.2: scripts/v14_6b_release_checks.sql.

Static checks always run. The database checks run when ``AEGIS_TEST_PG_DSN`` points
to a PostgreSQL superuser connection and ``psql`` is installed (CI provides both):
migrations 0001-0012 are applied to a throw-away database, the checks must pass,
and every drift the checks exist for must make them fail.
"""

from __future__ import annotations

import os
from pathlib import Path
import secrets
import shutil
import subprocess

import pytest

ROOT = Path(__file__).resolve().parents[2]
CHECKS = ROOT / "scripts" / "v14_6b_release_checks.sql"
PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
MIGRATIONS = [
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
    "0013_security_definer_hardening.sql",
    "0014_security_definer_owner_hardening.sql",
]


def test_checks_are_read_only_and_cover_the_plan() -> None:
    sql = CHECKS.read_text(encoding="utf-8")
    assert "BEGIN TRANSACTION READ ONLY;" in sql and sql.rstrip().splitlines()[-2] == "ROLLBACK;"
    body = sql.upper().replace("UPDATE_DISABLED", "").replace("'SELECT,INSERT,UPDATE,DELETE,TRUNCATE,REFERENCES,TRIGGER'", "")
    body = body.replace("'USAGE,SELECT,UPDATE'", "")
    for statement in ("INSERT INTO", "UPDATE ML", "DELETE FROM", "CREATE ", "ALTER ", "DROP ", "TRUNCATE ",
                      "COPY ", "GRANT ", "REVOKE "):
        assert statement not in body, statement
    for check in ("'0012'", "rolcanlogin", "aclexplode(c.relacl)", "aclexplode(att.attacl)", "has_sequence_privilege",
                  "ml_prep_job_claim,ml_prep_job_complete,ml_prep_job_fail,ml_prep_job_heartbeat,",
                  "'ml_prep_job_input,ml_prep_job_reap'", "FROM ml_training_prep_job", "FROM ml_training_run",
                  "trg_ml_training_run_eligibility", "status = 'approved'"):
        assert check in sql, check
    # Only ids, counts and checksums are selected: never dataset content or secrets.
    code = "\n".join(line for line in sql.splitlines() if not line.lstrip().startswith("--"))
    for forbidden in ("mapping_document", "storage_key", "password", "lease_token", "result", ".config", "config->"):
        assert forbidden not in code, forbidden


pg = pytest.mark.skipif(not PG_DSN or shutil.which("psql") is None, reason="AEGIS_TEST_PG_DSN or psql unavailable")


@pytest.fixture(scope="module")
def database():
    import psycopg
    from psycopg.conninfo import make_conninfo

    name = "aegis_rc6b_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
    dsn = make_conninfo(PG_DSN, dbname=name)
    with psycopg.connect(dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))
    yield dsn
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.execute("ALTER ROLE aegis_worker NOLOGIN CONNECTION LIMIT -1")


def run_checks(dsn: str, **variables: str) -> subprocess.CompletedProcess:
    command = ["psql", dsn, "-X", "-q", "-v", "ON_ERROR_STOP=1"]
    for key, value in variables.items():
        command += ["-v", f"{key}={value}"]
    return subprocess.run([*command, "-f", str(CHECKS)], capture_output=True, text=True, check=False)


def superuser(dsn: str, statement: str) -> None:
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        connection.execute(statement)


@pg
def test_checks_pass_on_a_fresh_0012_schema(database) -> None:
    done = run_checks(database)
    assert done.returncode == 0, done.stdout + done.stderr
    assert "V14.6b release checks: PASS" in done.stdout
    for line in ("PASS: migrations 0001-0012 registered", "NOLOGIN", "0 table, column and sequence privileges",
                 "executes exactly 6 functions", "ml_training_prep_job = 0", "ml_training_run not writable"):
        assert line in done.stdout + done.stderr, line


@pg
@pytest.mark.parametrize("drift,undo,expected", [
    ("GRANT SELECT ON ml_feature_mapping TO aegis_worker", "REVOKE SELECT ON ml_feature_mapping FROM aegis_worker",
     "holds relation privileges"),
    ("GRANT SELECT (status) ON ml_training_prep_job TO aegis_worker",
     "REVOKE SELECT (status) ON ml_training_prep_job FROM aegis_worker", "holds column privileges"),
    ("GRANT SELECT ON audit_event TO PUBLIC", "REVOKE SELECT ON audit_event FROM PUBLIC", "can access: audit_event"),
    ("GRANT EXECUTE ON FUNCTION ml_prep_job_cancel(uuid, uuid, uuid, text) TO aegis_worker",
     "REVOKE EXECUTE ON FUNCTION ml_prep_job_cancel(uuid, uuid, uuid, text) FROM aegis_worker", "EXECUTE grants are"),
    ("REVOKE EXECUTE ON FUNCTION ml_prep_job_reap() FROM aegis_worker",
     "GRANT EXECUTE ON FUNCTION ml_prep_job_reap() TO aegis_worker", "EXECUTE grants are"),
    ("ALTER ROLE aegis_worker LOGIN", "ALTER ROLE aegis_worker NOLOGIN", "rolcanlogin = t, expected f"),
    ("ALTER ROLE aegis_worker CREATEROLE", "ALTER ROLE aegis_worker NOCREATEROLE", "elevated attributes"),
    ("ALTER TABLE ml_training_run DISABLE TRIGGER trg_ml_training_run_eligibility",
     "ALTER TABLE ml_training_run ENABLE TRIGGER trg_ml_training_run_eligibility", "guard triggers"),
])
def test_checks_fail_on_drift(database, drift, undo, expected) -> None:
    superuser(database, drift)
    try:
        done = run_checks(database)
        assert done.returncode != 0
        assert "CHECK FAILED" in done.stderr and expected in done.stderr, done.stderr
    finally:
        superuser(database, undo)
    assert run_checks(database).returncode == 0


@pg
def test_checks_after_activation_expect_login_with_connection_limit(database) -> None:
    superuser(database, "ALTER ROLE aegis_worker LOGIN CONNECTION LIMIT 5")
    try:
        assert "connection limit = 5" in run_checks(database, worker_login="1").stderr
        superuser(database, "ALTER ROLE aegis_worker CONNECTION LIMIT 3")
        assert run_checks(database, worker_login="1").returncode == 0
    finally:
        superuser(database, "ALTER ROLE aegis_worker NOLOGIN CONNECTION LIMIT -1")
    assert "expected 7" in run_checks(database, expect_prep_jobs="7").stderr
    assert run_checks(database, expect_prep_jobs="any").returncode == 0
