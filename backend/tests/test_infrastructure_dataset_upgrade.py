"""Issue #83: migration 0015 on top of an existing 0001-0014 database with ML approvals (PostgreSQL).

A database is built with 0001-0014 only; through the real API an external dataset version gets the
V14.5 ML approval and a regular import is validated. Then 0015 is applied. Checked afterwards:
the ML approval, its submission and decisions are unchanged and give no infrastructure access; the
earlier import still commits; the same version can get its own infrastructure_model approval through
the new four-eyes cycle; the application role has only the narrow privileges of 0015; no CSV value of a
refused submission or import reaches the API response or the application log.
Runs when ``AEGIS_TEST_PG_DSN`` is set (CI: PostgreSQL 17). Synthetic data only.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
import secrets
from uuid import UUID, uuid4

import pytest

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

ROOT = Path(__file__).resolve().parents[2]
BEFORE = [
    "0001_foundation/0001_foundation.up.sql", "0002_simulation/0002_simulation.up.sql", "0002_ml_foundation.sql",
    "0003_risk_response.sql", "0004_migration_registry_repair.sql", "0005_external_ml_dataset_foundation.sql",
    "0006_external_dataset_validation_jobs.sql", "0007_dataset_privacy_quality_provenance.sql",
    "0008_external_dataset_approval.sql", "0009_external_training_mapping.sql", "0010_external_mapping_continuous_target.sql",
    "0011_external_dataset_reprofiling.sql", "0012_external_training_prep_worker.sql", "0013_security_definer_hardening.sql",
    "0014_security_definer_owner_hardening.sql",
]
M15 = "0015_infrastructure_dataset_approval.sql"
PASSWORD = "it-" + secrets.token_hex(12)
APP_PASSWORD = "app-" + secrets.token_hex(8)
BASE = "/api/v1/ml/external-datasets"
SAMPLE = (ROOT / "examples" / "pilot" / "pilot_infrastructure_records.csv").read_bytes()
MARKER = "Zq" + secrets.token_hex(6)  # a CSV value that must never be echoed
PROVENANCE = {
    "source_owner": "Synthetic Infrastructure Office",
    "source_uri": "https://data.example.internal/datasets/synthetic-infrastructure",
    "lawful_basis": "no_personal_data",
    "permitted_purposes": ["cyber_risk_modelling", "model_validation"],
    "license_or_terms": "Internal synthetic test data",
    "contains_personal_data": False,
    "retention_until": "2030-12-31",
}
IMPORT_PACKAGE = json.dumps({
    "schema_version": "1.0", "model": {"name": "Pre-0015 import", "description": "Synthetic"},
    "components": [{"external_key": "pre-a", "name": "Synthetic A", "component_type": "application", "criticality": "high"}],
    "dependencies": [], "business_services": [], "service_components": [], "provenance": [],
}).encode()


def sql(dsn: str, query: str, params=None):
    import psycopg

    with psycopg.connect(dsn, autocommit=True) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_up_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    app_dsn = make_conninfo(PG_DSN, dbname=db_name, user="aegis_app", password=APP_PASSWORD)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in BEFORE:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))

    work = tmp_path_factory.mktemp("issue-83-upgrade")
    (work / "db_password").write_text(APP_PASSWORD, encoding="utf-8")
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
                               "VALUES (%s, %s, %s, %s, 'active')", (ids[username], org, username, hash_password(PASSWORD)))
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (ids[username], role))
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


def client(username: str):
    from fastapi.testclient import TestClient

    from aegis_nexus.main import app
    from aegis_nexus.settings import get_settings

    c = TestClient(app, client=("127.0.0.1", 50000))
    assert c.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD}).status_code == 204
    c.headers["X-CSRF-Token"] = c.cookies.get(get_settings().csrf_cookie_name)
    return c


def profiled(c, name: str, content: bytes) -> dict:
    asset = c.post(f"{BASE}/uploads", files={"file": (f"{name}.csv", content, "text/csv")})
    assert asset.status_code == 201, asset.text
    job = c.post(f"{BASE}/uploads/{asset.json()['id']}/validation-jobs", json={"dataset_name": name})
    assert job.status_code == 202, job.text
    return c.get(f"{BASE}/validation-jobs/{job.json()['id']}").json()["report"]


def resolve_open(admin, report: dict) -> dict:
    for finding in report["findings"]:
        if finding["status"] == "open" and finding["severity"] != "info":
            r = admin.post(f"{BASE}/versions/{report['id']}/findings/{finding['id']}/resolution",
                           json={"decision": "accepted" if finding["acceptable"] else "false_positive",
                                 "rationale": "Reviewed synthetic fixture value"})
            assert r.status_code == 201, r.text
            report = r.json()
    return report


def test_upgrade_keeps_ml_approvals_and_gives_them_no_infrastructure_access(env, caplog) -> None:
    analyst, admin, admin2, modeler = (client(n) for n in ("analyst", "admin", "admin2", "modeler"))
    content = SAMPLE + f"component,ds-extra-{secrets.token_hex(3)},Synthetic {MARKER},application,low,,,,,,,,,,,,\n".encode()

    # ---- before 0015: ML approval (V14.5) and a regular import waiting for commit
    report = resolve_open(admin, profiled(analyst, "pre-0015", content))
    version_id = report["id"]
    assert analyst.post(f"{BASE}/versions/{version_id}/provenance", json=PROVENANCE).status_code == 201
    assert analyst.post(f"{BASE}/versions/{version_id}/review-submission").status_code == 201
    for reviewer in (admin, admin2):
        assert reviewer.post(f"{BASE}/versions/{version_id}/review-decisions",
                             json={"decision": "approved", "rationale": "Independent governance review"}).status_code == 201
    assert analyst.get(f"{BASE}/versions/{version_id}").json()["status"] == "approved"
    uploaded = modeler.post("/api/v1/imports", files={"files": ("pre.json", IMPORT_PACKAGE, "application/json")})
    assert uploaded.status_code == 201, uploaded.text
    pending = uploaded.json()["import_id"]
    assert modeler.post(f"/api/v1/imports/{pending}/validate").json()["status"] == "valid"
    ml_rows = sql(env["db_dsn"], """
        SELECT s.status::text, count(d.*) FROM ml_dataset_review_submission s
          LEFT JOIN ml_dataset_approval d ON d.review_submission_id = s.id
         WHERE s.dataset_version_id = %s GROUP BY s.status""", (UUID(version_id),))
    history_before = analyst.get(f"{BASE}/versions/{version_id}/review-history").json()

    # ---- apply 0015 on the existing schema
    sql(env["db_dsn"], (ROOT / "migrations" / M15).read_text(encoding="utf-8"))
    versions = sql(env["db_dsn"], "SELECT string_agg(version, ',' ORDER BY version) FROM schema_migrations")[0][0]
    assert versions.endswith(",0014,0015")

    # ML approval unchanged
    assert analyst.get(f"{BASE}/versions/{version_id}").json()["status"] == "approved"
    assert analyst.get(f"{BASE}/versions/{version_id}/review-history").json() == history_before
    assert sql(env["db_dsn"], """
        SELECT s.status::text, count(d.*) FROM ml_dataset_review_submission s
          LEFT JOIN ml_dataset_approval d ON d.review_submission_id = s.id
         WHERE s.dataset_version_id = %s GROUP BY s.status""", (UUID(version_id),)) == ml_rows
    # ... and it gives no infrastructure access
    state = analyst.get(f"{BASE}/versions/{version_id}/infrastructure-approval").json()
    assert state["review"] is None and state["active"] is False
    refused = modeler.post("/api/v1/imports/from-dataset-version", json={"dataset_version_id": version_id})
    assert refused.status_code == 409 and refused.json()["code"] == "infrastructure_dataset.not_approved"
    assert sql(env["db_dsn"], "SELECT count(*) FROM ml_dataset_infrastructure_review")[0][0] == 0

    # the import created before 0015 (no dataset source) still commits
    committed = modeler.post(f"/api/v1/imports/{pending}/commit")
    assert committed.status_code == 201, committed.text

    # the ML-approved version gets its own infrastructure_model approval only through the new cycle
    assert analyst.post(f"{BASE}/versions/{version_id}/infrastructure-approval/submission").status_code == 201
    assert admin.post(f"{BASE}/versions/{version_id}/infrastructure-approval/decisions",
                      json={"decision": "approved", "rationale": "Independent infrastructure review"}).status_code == 201
    second = admin2.post(f"{BASE}/versions/{version_id}/infrastructure-approval/decisions",
                         json={"decision": "approved", "rationale": "Independent infrastructure review"})
    assert second.status_code == 201 and second.json()["active"] is True
    created = modeler.post("/api/v1/imports/from-dataset-version", json={"dataset_version_id": version_id})
    assert created.status_code == 201, created.text

    # no CSV value in responses, the audit trail or the application log
    with caplog.at_level(logging.DEBUG):
        bad = profiled(analyst, "pre-0015-bad", f"record_type,name\nserver,{MARKER}\n".encode())
        bad = resolve_open(admin, bad)
        assert analyst.post(f"{BASE}/versions/{bad['id']}/provenance", json=PROVENANCE).status_code == 201
        schema = analyst.post(f"{BASE}/versions/{bad['id']}/infrastructure-approval/submission")
        assert schema.status_code == 422 and MARKER not in schema.text
        assert MARKER not in created.text and MARKER not in refused.text
    assert MARKER not in caplog.text
    audit = sql(env["db_dsn"], "SELECT coalesce(string_agg(details::text, ''), '') FROM audit_event")[0][0]
    assert MARKER not in audit


def test_application_role_has_only_the_narrow_privileges_of_0015(env) -> None:
    import psycopg

    review = sql(env["db_dsn"], "SELECT id FROM ml_dataset_infrastructure_review ORDER BY submitted_at LIMIT 1")
    assert review, "the upgrade test creates a review"
    review_id = review[0][0]
    for statement in (
        "UPDATE ml_dataset_infrastructure_review SET source_sha256 = repeat('0', 64) WHERE id = %s",
        "UPDATE ml_dataset_infrastructure_review SET summary = '{}' WHERE id = %s",
        "DELETE FROM ml_dataset_infrastructure_review WHERE id = %s",
        "DELETE FROM ml_dataset_infrastructure_decision WHERE review_id = %s",
        "UPDATE ml_dataset_infrastructure_decision SET decision = 'rejected' WHERE review_id = %s",
    ):
        with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.CheckViolation)):
            sql(env["app_dsn"], statement, (review_id,))
    # the status transition is the only column the application may change, and the trigger rules it
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env["app_dsn"], "UPDATE ml_dataset_infrastructure_review SET status = 'pending' WHERE id = %s", (review_id,))
    # the source of an import is immutable
    job = sql(env["db_dsn"], "SELECT id FROM import_job WHERE source_dataset_version_id IS NOT NULL LIMIT 1")[0][0]
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env["app_dsn"], "UPDATE import_job SET source_sha256 = repeat('0', 64) WHERE id = %s", (job,))
    # function is executable by the application, not by PUBLIC
    acl = sql(env["db_dsn"], "SELECT proacl::text FROM pg_proc WHERE proname = 'ml_dataset_infrastructure_approval'")[0][0]
    entries = acl.strip("{}").split(",")
    assert any(e.startswith("aegis_app=X") for e in entries), acl
    assert not any(e.startswith("=") for e in entries), acl  # no PUBLIC entry
