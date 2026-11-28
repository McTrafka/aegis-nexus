"""Issue #83 on a real PostgreSQL: approval of a dataset version for infrastructure_model and the import.

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection (CI provides PostgreSQL 17);
otherwise the module is skipped. All migrations are applied in release order and the API is driven
through real login, CSRF and RBAC. Only synthetic data is used.
"""

from __future__ import annotations

import os
from pathlib import Path
import secrets
from uuid import UUID, uuid4

import pytest

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

ROOT = Path(__file__).resolve().parents[2]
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
    "0015_infrastructure_dataset_approval.sql",
]
PASSWORD = "it-" + secrets.token_hex(12)
APP_PASSWORD = "app-" + secrets.token_hex(8)
BASE = "/api/v1/ml/external-datasets"
SAMPLE = (ROOT / "examples" / "pilot" / "pilot_infrastructure_records.csv").read_bytes()
PROVENANCE = {
    "source_owner": "Synthetic Infrastructure Office",
    "source_uri": "https://data.example.internal/datasets/synthetic-infrastructure",
    "lawful_basis": "no_personal_data",
    "permitted_purposes": ["cyber_risk_modelling"],
    "license_or_terms": "Internal synthetic test data",
    "contains_personal_data": False,
    "retention_until": "2030-12-31",
}
ML_ONLY_PROVENANCE = {**PROVENANCE, "permitted_purposes": ["model_validation"]}


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_it_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))

    work = tmp_path_factory.mktemp("issue-83")
    (work / "db_password").write_text(APP_PASSWORD, encoding="utf-8")
    (work / "fingerprint_key").write_bytes(secrets.token_bytes(32).hex().encode())
    (work / "quarantine").mkdir()
    (work / "import").mkdir()
    overrides = {
        "AEGIS_DB_HOST": params.get("host", "localhost"),
        "AEGIS_DB_PORT": str(params.get("port", "5432")),
        "AEGIS_DB_NAME": db_name,
        "AEGIS_DB_USER": "aegis_app",
        "AEGIS_DB_PASSWORD_FILE": str(work / "db_password"),
        "AEGIS_COOKIE_SECURE": "false",
        "AEGIS_ML_DATASET_QUARANTINE_ROOT": str(work / "quarantine"),
        "AEGIS_ML_FINGERPRINT_KEY_FILE": str(work / "fingerprint_key"),
        "AEGIS_IMPORT_ROOT": str(work / "import"),
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)

    from aegis_nexus.database import get_engine
    from aegis_nexus.security import hash_password
    from aegis_nexus.settings import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()

    org_a, org_b = uuid4(), uuid4()
    users = {
        "analyst": (uuid4(), "Analyst", org_a),
        "admin": (uuid4(), "Admin", org_a),
        "admin2": (uuid4(), "Admin", org_a),
        "modeler": (uuid4(), "Modeler", org_a),
        "viewer": (uuid4(), "Viewer", org_a),
        "foreign": (uuid4(), "Admin", org_b),
    }
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO organization (id, name, organization_type, timezone, status) VALUES "
            "(%s, 'Org A', 'bank', 'UTC', 'active'), (%s, 'Org B', 'bank', 'UTC', 'inactive')",
            (org_a, org_b),
        )
        for username, (user_id, role, org) in users.items():
            connection.execute(
                "INSERT INTO app_user (id, organization_id, username, password_hash, status) VALUES (%s, %s, %s, %s, 'active')",
                (user_id, org, username, hash_password(PASSWORD)),
            )
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role))

    yield {"users": {name: value[0] for name, value in users.items()}, "db_dsn": db_dsn, "org_a": org_a,
           "org_b": org_b, "quarantine": work / "quarantine"}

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


def _client(username: str):
    from fastapi.testclient import TestClient

    from aegis_nexus.main import app
    from aegis_nexus.settings import get_settings

    client = TestClient(app, client=("127.0.0.1", 50000))
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 204, response.text
    client.headers["X-CSRF-Token"] = client.cookies.get(get_settings().csrf_cookie_name)
    return client


@pytest.fixture(scope="module")
def clients(env):
    return {name: _client(name) for name in ("analyst", "admin", "admin2", "modeler", "viewer")}


def sql(env, query: str, params=()):
    import psycopg

    with psycopg.connect(env["db_dsn"], autocommit=True) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


def unique_sample(extra_component_name: str | None = None) -> bytes:
    """The synthetic sample with a random component, so every upload has a new sha256."""
    marker = secrets.token_hex(4)
    name = extra_component_name or f"Synthetic node {marker}"
    return SAMPLE + f"component,ds-extra-{marker},{name},application,low,,,,,,,,,,,,\n".encode()


def profiled(client, name: str, content: bytes) -> dict:
    upload = client.post(f"{BASE}/uploads", files={"file": (f"{name}.csv", content, "text/csv")})
    assert upload.status_code == 201, upload.text
    job = client.post(f"{BASE}/uploads/{upload.json()['id']}/validation-jobs", json={"dataset_name": name})
    assert job.status_code == 202, job.text
    detail = client.get(f"{BASE}/validation-jobs/{job.json()['id']}").json()
    assert detail["status"] == "completed", detail
    return detail["report"]


def resolve_open(admin, report: dict) -> dict:
    for finding in report["findings"]:
        if finding["status"] != "open" or finding["severity"] == "info":
            continue
        decision = "accepted" if finding["acceptable"] else "false_positive"
        response = admin.post(f"{BASE}/versions/{report['id']}/findings/{finding['id']}/resolution",
                              json={"decision": decision, "rationale": "Reviewed synthetic fixture value"})
        assert response.status_code == 201, response.text
        report = response.json()
    return report


def ready_version(clients, name: str, provenance: dict = PROVENANCE) -> dict:
    report = resolve_open(clients["admin"], profiled(clients["analyst"], name, unique_sample()))
    created = clients["analyst"].post(f"{BASE}/versions/{report['id']}/provenance", json=provenance)
    assert created.status_code == 201, created.text
    return clients["analyst"].get(f"{BASE}/versions/{report['id']}").json()


def approval(version_id: str) -> str:
    return f"{BASE}/versions/{version_id}/infrastructure-approval"


def vote(client, version_id: str, decision: str = "approved", rationale: str = "Independent infrastructure review"):
    return client.post(f"{approval(version_id)}/decisions", json={"decision": decision, "rationale": rationale})


def approved_version(clients, name: str) -> dict:
    version = ready_version(clients, name)
    submitted = clients["analyst"].post(f"{approval(version['id'])}/submission")
    assert submitted.status_code == 201, submitted.text
    assert vote(clients["admin"], version["id"]).status_code == 201
    second = vote(clients["admin2"], version["id"])
    assert second.status_code == 201, second.text
    assert second.json()["active"] is True
    return version


def import_from(client, version_id: str, model_name: str = "Model from dataset"):
    return client.post("/api/v1/imports/from-dataset-version",
                       json={"dataset_version_id": version_id, "model_name": model_name})


def test_two_reviewers_then_validate_preview_commit_with_provenance(env, clients) -> None:
    version = ready_version(clients, "infra-happy")
    state = clients["viewer"].get(approval(version["id"])).json()
    assert state == {"purpose": "infrastructure_model", "records_schema": "infrastructure-records-1.0", "review": None,
                     "decisions": [], "active": False, "active_review_id": None, "previous_reviews": 0}
    assert import_from(clients["modeler"], version["id"]).json()["code"] == "infrastructure_dataset.not_approved"

    submitted = clients["analyst"].post(f"{approval(version['id'])}/submission")
    assert submitted.status_code == 201, submitted.text
    review = submitted.json()["review"]
    assert review["status"] == "pending"
    assert review["summary"] == {"component": 4, "dependency": 2, "business_service": 1, "service_component": 2}
    first = vote(clients["admin"], version["id"])
    assert first.status_code == 201 and first.json()["active"] is False
    assert vote(clients["admin"], version["id"]).status_code == 409  # the same reviewer twice
    second = vote(clients["admin2"], version["id"])
    assert second.status_code == 201
    body = second.json()
    assert body["review"]["status"] == "approved" and body["active"] is True
    assert body["active_review_id"] == review["id"]
    assert len({d["decided_by"] for d in body["decisions"]}) == 2

    # The ML review of the same version is untouched: no ML submission exists.
    assert sql(env, "SELECT count(*) FROM ml_dataset_review_submission WHERE dataset_version_id = %s",
               (UUID(version["id"]),))[0][0] == 0
    assert clients["analyst"].get(f"{BASE}/versions/{version['id']}").json()["status"] != "approved"

    created = import_from(clients["modeler"], version["id"], "Synthetic dataset model")
    assert created.status_code == 201, created.text
    imported = created.json()
    assert imported["source_dataset_version_id"] == version["id"] and imported["source_review_id"] == review["id"]
    sha = review["source_sha256"]
    assert imported["source_sha256"] == sha
    modeler = clients["modeler"]
    validated = modeler.post(imported["validate_url"])
    assert validated.status_code == 202 and validated.json()["status"] == "valid", validated.text
    preview = modeler.get(imported["preview_url"]).json()
    assert preview["validation_report"]["status"] == "valid"
    committed = modeler.post(f"/api/v1/imports/{imported['import_id']}/commit")
    assert committed.status_code == 201, committed.text
    model_id = committed.json()["model_id"]

    components = modeler.get(f"/api/v1/models/{model_id}/components").json()["items"]
    db = next(c for c in components if c["external_key"] == "ds-db")
    sources = modeler.get(f"/api/v1/models/{model_id}/components/{db['id']}/provenance").json()["items"]
    assert len(sources) == 1
    assert sources[0]["source_dataset_version_id"] == version["id"] and sources[0]["source_sha256"] == sha
    assert sources[0]["source_type"] == "csv" and sources[0]["verification_status"] == "reviewed"
    assert sql(env, "SELECT source_dataset_version_id, source_sha256 FROM import_job WHERE id = %s",
               (UUID(imported["import_id"]),))[0] == (UUID(version["id"]), sha)
    actions = {row[0] for row in sql(env, "SELECT action FROM audit_event WHERE object_id IN (%s, %s)",
                                     (UUID(version["id"]), UUID(imported["import_id"])))}
    assert {"ml.external_datasets.infrastructure_review.submit", "ml.external_datasets.infrastructure_review.approved",
            "imports.from_dataset_version", "imports.commit"} <= actions
    # Audit holds identifiers and counts, never dataset values.
    audit = sql(env, "SELECT string_agg(details::text, '') FROM audit_event")[0][0]
    assert "Synthetic node" not in audit and "ds-gateway" not in audit
    assert sql(env, "SELECT count(*) FROM ml_training_run")[0][0] == 0


def test_ml_only_approval_does_not_permit_an_infrastructure_import(env, clients) -> None:
    version = ready_version(clients, "infra-ml-only")
    assert clients["analyst"].post(f"{BASE}/versions/{version['id']}/review-submission").status_code == 201
    for client in (clients["admin"], clients["admin2"]):
        response = client.post(f"{BASE}/versions/{version['id']}/review-decisions",
                               json={"decision": "approved", "rationale": "Independent governance review"})
        assert response.status_code == 201, response.text
    assert clients["analyst"].get(f"{BASE}/versions/{version['id']}").json()["status"] == "approved"
    refused = import_from(clients["modeler"], version["id"])
    assert refused.status_code == 409 and refused.json()["code"] == "infrastructure_dataset.not_approved"
    assert clients["viewer"].get(approval(version["id"])).json()["active"] is False

    import psycopg

    with pytest.raises(psycopg.errors.CheckViolation):  # the database refuses it too
        sql(env, "INSERT INTO import_job (id, organization_id, requested_by, format, original_filename, stored_object_ref, "
                 "content_sha256, size_bytes, status, source_dataset_version_id, source_infrastructure_review_id, source_sha256) "
                 "SELECT %s, organization_id, created_by, 'json', 'x.json', 'x', repeat('a', 64), 1, 'uploaded', id, NULL, NULL "
                 "FROM ml_external_dataset_version WHERE id = %s", (uuid4(), UUID(version["id"])))
    # The ML approval itself still works as before: the existing ML endpoints are unchanged.
    history = clients["analyst"].get(f"{BASE}/versions/{version['id']}/review-history")
    assert history.status_code == 200


def test_revocation_blocks_new_imports_and_pending_commits(env, clients) -> None:
    version = approved_version(clients, "infra-revoke")
    pending = import_from(clients["modeler"], version["id"]).json()
    assert clients["modeler"].post(pending["validate_url"]).json()["status"] == "valid"
    assert clients["analyst"].post(f"{approval(version['id'])}/revocation",
                                   json={"reason": "Source owner withdrew consent"}).status_code == 403
    revoked = clients["admin"].post(f"{approval(version['id'])}/revocation", json={"reason": "Source owner withdrew the file"})
    assert revoked.status_code == 201, revoked.text
    assert revoked.json()["review"]["status"] == "revoked" and revoked.json()["active"] is False
    refused = import_from(clients["modeler"], version["id"])
    assert refused.status_code == 409 and refused.json()["code"] == "infrastructure_dataset.not_approved"
    commit = clients["modeler"].post(f"/api/v1/imports/{pending['import_id']}/commit")
    assert commit.status_code == 409 and commit.json()["code"] == "infrastructure_dataset.not_approved"
    assert sql(env, "SELECT status FROM import_job WHERE id = %s", (UUID(pending["import_id"]),))[0][0] == "valid"
    # A new submission is possible; the history counts the revoked review.
    again = clients["analyst"].post(f"{approval(version['id'])}/submission")
    assert again.status_code == 201 and again.json()["previous_reviews"] == 1


def test_open_finding_missing_purpose_and_reviewer_rules(env, clients) -> None:
    # A personal-data-like value (synthetic e-mail) opens a privacy finding: no submission until resolved.
    report = profiled(clients["analyst"], "infra-finding", unique_sample("Owner synthetic.person@example.com"))
    assert any(f["status"] == "open" and f["severity"] != "info" for f in report["findings"]), report["findings"]
    assert clients["analyst"].post(f"{BASE}/versions/{report['id']}/provenance", json=PROVENANCE).status_code == 201
    refused = clients["analyst"].post(f"{approval(report['id'])}/submission")
    assert refused.status_code == 409 and refused.json()["code"] == "infrastructure_dataset.policy_violation"

    ml_only = ready_version(clients, "infra-ml-purpose", ML_ONLY_PROVENANCE)
    refused = clients["analyst"].post(f"{approval(ml_only['id'])}/submission")
    assert refused.status_code == 409 and "cyber_risk_modelling" in refused.json()["detail"]

    version = ready_version(clients, "infra-rules")
    assert clients["admin"].post(f"{approval(version['id'])}/submission").status_code == 403  # not the creator
    assert clients["viewer"].post(f"{approval(version['id'])}/submission").status_code == 403
    assert clients["analyst"].post(f"{approval(version['id'])}/submission").status_code == 201
    assert clients["analyst"].post(f"{approval(version['id'])}/submission").status_code == 409
    assert vote(clients["analyst"], version["id"]).status_code == 403  # no approve permission
    rejected = vote(clients["admin"], version["id"], "rejected", "Records do not match the CMDB")
    assert rejected.status_code == 201 and rejected.json()["review"]["status"] == "rejected"
    assert vote(clients["admin2"], version["id"]).status_code == 409  # no pending review any more
    no_csrf = clients["admin2"].post(f"{approval(version['id'])}/decisions",
                                     json={"decision": "approved", "rationale": "Independent review"},
                                     headers={"X-CSRF-Token": "wrong"})
    assert no_csrf.status_code == 403


def test_schema_invalid_dataset_cannot_be_submitted(env, clients) -> None:
    content = f"name,load,batch\nsynthetic,1,{secrets.token_hex(4)}\n".encode()
    report = resolve_open(clients["admin"], profiled(clients["analyst"], "infra-not-records", content))
    assert clients["analyst"].post(f"{BASE}/versions/{report['id']}/provenance", json=PROVENANCE).status_code == 201
    refused = clients["analyst"].post(f"{approval(report['id'])}/submission")
    assert refused.status_code == 422 and refused.json()["code"] == "infrastructure_dataset.schema_invalid"
    assert "synthetic" not in refused.json()["detail"]


def test_foreign_organization_is_invisible(env, clients) -> None:
    version = approved_version(clients, "infra-foreign")
    # Only one organization can be active; switch for the duration of the check.
    sql(env, "UPDATE organization SET status = 'inactive' WHERE id = %s", (env["org_a"],))
    sql(env, "UPDATE organization SET status = 'active' WHERE id = %s", (env["org_b"],))
    try:
        foreign = _client("foreign")
        assert foreign.get(approval(version["id"])).status_code == 404
        assert foreign.post(f"{approval(version['id'])}/decisions",
                            json={"decision": "approved", "rationale": "Foreign review attempt"}).status_code == 404
        assert foreign.post(f"{approval(version['id'])}/revocation", json={"reason": "Foreign revocation"}).status_code == 404
        refused = import_from(foreign, version["id"])
        assert refused.status_code == 404 and refused.json()["code"] == "ml.dataset.version_not_found"
    finally:
        sql(env, "UPDATE organization SET status = 'inactive' WHERE id = %s", (env["org_b"],))
        sql(env, "UPDATE organization SET status = 'active' WHERE id = %s", (env["org_a"],))
    assert clients["viewer"].get(approval(version["id"])).json()["active"] is True


def test_uploader_cannot_review_even_with_approve_permission(env, clients) -> None:
    """The four-eyes rule holds for an Admin who uploaded and created the version."""
    admin = clients["admin"]
    report = resolve_open(clients["admin2"], profiled(admin, "infra-admin-upload", unique_sample()))
    assert admin.post(f"{BASE}/versions/{report['id']}/provenance", json=PROVENANCE).status_code == 201
    assert admin.post(f"{approval(report['id'])}/submission").status_code == 201
    refused = vote(admin, report["id"])
    assert refused.status_code == 409 and refused.json()["code"] == "infrastructure_dataset.policy_violation"
