"""Migration 0016 on top of an existing 0001-0015 database with imports in every state (PostgreSQL).

A database is built with 0001-0015 only. Through the real API the holder of the right creates imports from a
dataset version (one committed, one valid) and a Modeler creates ordinary imports. Then 0016 is applied.
Checked afterwards: the registry, the rows and the right are unchanged; the committed import stays as it was
and is now immutable; a direct valid -> committed of the application role is refused for the dataset import
and still works as before for an ordinary one; the regular API commit of the holder passes.
Runs when ``AEGIS_TEST_PG_DSN`` is set (CI: PostgreSQL 17). Synthetic data only.
"""

from __future__ import annotations

import os
import secrets
from uuid import UUID, uuid4

import pytest

import test_infrastructure_dataset_upgrade as up

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

BEFORE = [*up.BEFORE, up.M15]
M16 = "0016_import_dataset_commit_guard.sql"
BASE = up.BASE
sql = up.sql
DIRECT_COMMIT = ("UPDATE import_job SET status = 'committed', committed_by = %s, committed_model_id = %s, "
                 "committed_at = clock_timestamp() WHERE id = %s")


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_up16_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{up.APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    app_dsn = make_conninfo(PG_DSN, dbname=db_name, user="aegis_app", password=up.APP_PASSWORD)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in BEFORE:
            connection.execute((up.ROOT / "migrations" / migration).read_text(encoding="utf-8"))

    work = tmp_path_factory.mktemp("import-guard-0016-upgrade")
    (work / "db_password").write_text(up.APP_PASSWORD, encoding="utf-8")
    (work / "fingerprint_key").write_bytes(secrets.token_bytes(32).hex().encode())
    (work / "quarantine").mkdir()
    (work / "import").mkdir()
    overrides = {
        "AEGIS_DB_HOST": params.get("host", "localhost"), "AEGIS_DB_PORT": str(params.get("port", "5432")),
        "AEGIS_DB_NAME": db_name, "AEGIS_DB_USER": "aegis_app", "AEGIS_DB_PASSWORD_FILE": str(work / "db_password"),
        "AEGIS_COOKIE_SECURE": "false", "AEGIS_ML_DATASET_QUARANTINE_ROOT": str(work / "quarantine"),
        "AEGIS_ML_FINGERPRINT_KEY_FILE": str(work / "fingerprint_key"), "AEGIS_IMPORT_ROOT": str(work / "import"),
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)
    from aegis_nexus.database import get_engine
    from aegis_nexus.security import hash_password
    from aegis_nexus.settings import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()
    org = uuid4()
    users = {"analyst": "Analyst", "admin": "Admin", "admin2": "Admin", "modeler": "Modeler"}
    ids = {}
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute("INSERT INTO organization (id, name, organization_type, timezone, status) "
                           "VALUES (%s, 'Org A', 'bank', 'UTC', 'active')", (org,))
        for username, role in users.items():
            ids[username] = uuid4()
            connection.execute("INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                               "VALUES (%s, %s, %s, %s, 'active')", (ids[username], org, username, hash_password(up.PASSWORD)))
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (ids[username], role))
        connection.execute("SELECT aegis_grant_dataset_use(%s, 'infrastructure_model', 'Project Lead decision 2026-11-29')",
                           (ids["admin"],))
    yield {"db_dsn": db_dsn, "app_dsn": app_dsn, "users": ids}
    get_engine().dispose()
    get_settings.cache_clear()
    get_engine.cache_clear()
    for key, value in previous.items():
        if value is None:
            os.environ.pop(key, None)
        else:
            os.environ[key] = value
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'DROP DATABASE IF EXISTS "{db_name}" WITH (FORCE)')


def snapshot(env) -> list[tuple]:
    return sql(env["db_dsn"], "SELECT id, status::text, source_dataset_version_id, source_sha256, committed_by, "
                              "committed_model_id, committed_at FROM import_job ORDER BY id")


def test_0016_over_0001_0015_keeps_rows_and_closes_the_direct_commit(env) -> None:
    import psycopg

    analyst, admin, modeler = (up.client(n) for n in ("analyst", "admin", "modeler"))
    content = up.SAMPLE + f"component,ds-extra-{secrets.token_hex(3)},Synthetic upgrade,application,low,,,,,,,,,,,,\n".encode()

    # ---- before 0016: dataset imports of the holder (one committed, one valid) and ordinary imports
    report = up.resolve_open(admin, up.profiled(analyst, "pre-0016", content))
    version_id = report["id"]
    assert analyst.post(f"{BASE}/versions/{version_id}/provenance", json=up.PROVENANCE).status_code == 201
    dataset_jobs = []
    for _ in range(2):
        created = admin.post("/api/v1/imports/from-dataset-version", json={"dataset_version_id": version_id})
        assert created.status_code == 201, created.text
        dataset_jobs.append(created.json()["import_id"])
        assert admin.post(f"/api/v1/imports/{dataset_jobs[-1]}/validate").json()["status"] == "valid"
    first = admin.post(f"/api/v1/imports/{dataset_jobs[0]}/commit")
    assert first.status_code == 201, first.text
    model_id = UUID(first.json()["model_id"])
    ordinary = []
    for _ in range(2):
        uploaded = modeler.post("/api/v1/imports", files={"files": ("pre.json", up.IMPORT_PACKAGE, "application/json")})
        assert uploaded.status_code == 201, uploaded.text
        ordinary.append(uploaded.json()["import_id"])
        assert modeler.post(f"/api/v1/imports/{ordinary[-1]}/validate").json()["status"] == "valid"
    rows_before = snapshot(env)
    grants_before = sql(env["db_dsn"], "SELECT id, user_id, purpose, revoked_at FROM dataset_use_grant ORDER BY id")

    # ---- apply 0016 on the existing schema
    sql(env["db_dsn"], (up.ROOT / "migrations" / M16).read_text(encoding="utf-8"))
    versions = sql(env["db_dsn"], "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")[0][0]
    assert versions.endswith(",0014,0015,0016")
    assert snapshot(env) == rows_before
    assert sql(env["db_dsn"], "SELECT id, user_id, purpose, revoked_at FROM dataset_use_grant ORDER BY id") == grants_before

    # the committed dataset import is unchanged and cannot be updated now
    for statement in ("UPDATE import_job SET status = 'valid' WHERE id = %s",
                      "UPDATE import_job SET stored_object_ref = 'elsewhere/other.json' WHERE id = %s",
                      "UPDATE import_job SET original_filename = 'renamed.json' WHERE id = %s"):
        with pytest.raises(psycopg.errors.CheckViolation, match="cannot be updated"):
            sql(env["app_dsn"], statement, (UUID(dataset_jobs[0]),))
    # the valid dataset import keeps its metadata, also together with a transition
    with pytest.raises(psycopg.errors.CheckViolation, match="only the fields"):
        sql(env["app_dsn"], "UPDATE import_job SET status = 'validating', stored_object_ref = 'elsewhere/x.json' WHERE id = %s",
            (UUID(dataset_jobs[1]),))
    # direct valid -> committed of the application role: refused for the dataset import, as before for an ordinary one
    with pytest.raises(psycopg.errors.CheckViolation, match="not allowed"):
        sql(env["app_dsn"], DIRECT_COMMIT, (env["users"]["admin"], model_id, UUID(dataset_jobs[1])))
    sql(env["app_dsn"], DIRECT_COMMIT, (env["users"]["modeler"], model_id, UUID(ordinary[1])))
    # the regular API paths pass
    assert admin.post(f"/api/v1/imports/{dataset_jobs[1]}/commit").status_code == 201
    assert modeler.post(f"/api/v1/imports/{ordinary[0]}/commit").status_code == 201
    # an ordinary Admin still cannot import or commit
    admin2 = up.client("admin2")
    refused = admin2.post("/api/v1/imports/from-dataset-version", json={"dataset_version_id": version_id})
    assert refused.status_code == 403 and refused.json()["code"] == "infrastructure_dataset.not_granted"
    # the trigger function is not callable by PUBLIC
    acl = sql(env["db_dsn"], "SELECT proacl::text FROM pg_proc WHERE proname = 'import_job_dataset_commit_guard'")[0][0]
    assert acl is not None and not any(e.startswith("=") for e in acl.strip("{}").split(",")), acl
