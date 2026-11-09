"""End-to-end tests for V14.3.2 validation jobs on a real PostgreSQL.

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection
(CI provides one); otherwise the module is skipped. A throw-away database is
created, all migrations are applied in release order, and the API is driven
through real login, CSRF and RBAC.
"""

from __future__ import annotations

from hashlib import sha256
import json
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
]
PASSWORD = "it-" + secrets.token_hex(12)
APP_PASSWORD = "app-" + secrets.token_hex(8)
MAX_ROWS = 50
IIN = "990101300123"
BASE = "/api/v1/ml/external-datasets"


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_it_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute(
            "DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$"
        )
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((ROOT / "migrations" / migration).read_text(encoding="utf-8"))

    work = tmp_path_factory.mktemp("v14-validation")
    (work / "db_password").write_text(APP_PASSWORD, encoding="utf-8")
    (work / "fingerprint_key").write_bytes(secrets.token_bytes(32).hex().encode())
    quarantine = work / "quarantine"
    quarantine.mkdir()
    overrides = {
        "AEGIS_DB_HOST": params.get("host", "localhost"),
        "AEGIS_DB_PORT": str(params.get("port", "5432")),
        "AEGIS_DB_NAME": db_name,
        "AEGIS_DB_USER": "aegis_app",
        "AEGIS_DB_PASSWORD_FILE": str(work / "db_password"),
        "AEGIS_COOKIE_SECURE": "false",
        "AEGIS_ML_DATASET_QUARANTINE_ROOT": str(quarantine),
        "AEGIS_ML_PROFILE_MAX_ROWS": str(MAX_ROWS),
        "AEGIS_ML_FINGERPRINT_KEY_FILE": str(work / "fingerprint_key"),
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)

    from aegis_nexus.database import get_engine
    from aegis_nexus.security import hash_password
    from aegis_nexus.settings import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()

    org_a, org_b = uuid4(), uuid4()
    users = {"analyst": (uuid4(), "Analyst"), "viewer": (uuid4(), "Viewer")}
    foreign_user = uuid4()
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO organization (id, name, organization_type, timezone, status) VALUES "
            "(%s, 'Org A', 'bank', 'UTC', 'active'), (%s, 'Org B', 'bank', 'UTC', 'inactive')",
            (org_a, org_b),
        )
        for username, (user_id, role) in users.items():
            connection.execute(
                "INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                "VALUES (%s, %s, %s, %s, 'active')",
                (user_id, org_a, username, hash_password(PASSWORD)),
            )
            connection.execute(
                "INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role)
            )
        connection.execute(
            "INSERT INTO app_user (id, organization_id, username, password_hash, status) "
            "VALUES (%s, %s, 'foreign', %s, 'active')",
            (foreign_user, org_b, hash_password(PASSWORD)),
        )

    yield {
        "db_dsn": db_dsn,
        "quarantine": quarantine,
        "org_a": org_a,
        "org_b": org_b,
        "foreign_user": foreign_user,
    }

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

    client = TestClient(app, client=("127.0.0.1", 50000))
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 204, response.text
    from aegis_nexus.settings import get_settings

    client.headers["X-CSRF-Token"] = client.cookies.get(get_settings().csrf_cookie_name)
    return client


@pytest.fixture(scope="module")
def analyst(env):
    return _client("analyst")


@pytest.fixture(scope="module")
def viewer(env):
    return _client("viewer")


def sql(env, query: str, params=()):
    import psycopg

    with psycopg.connect(env["db_dsn"], autocommit=True) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


def upload(client, name: str, content: bytes) -> dict:
    response = client.post(f"{BASE}/uploads", files={"file": (name, content)})
    assert response.status_code == 201, response.text
    return response.json()


def start(client, asset_id: str, dataset_name: str = "customers"):
    return client.post(
        f"{BASE}/uploads/{asset_id}/validation-jobs", json={"dataset_name": dataset_name}
    )


def unique_csv(header: str, rows: list[str]) -> bytes:
    # A random comment-free column keeps SHA-256 unique across tests.
    marker = secrets.token_hex(4)
    lines = [f"{header},batch"] + [f"{row},{marker}" for row in rows]
    return ("\n".join(lines) + "\n").encode()


def test_upload_quarantine_validation_profiling_persisted_report(env, analyst) -> None:
    asset = upload(
        analyst,
        "clients.csv",
        unique_csv("client_iin,load,status", [f"{IIN},10,ok", "990101300124,20,", f"{IIN},10,ok"]),
    )
    assert asset["status"] == "quarantined"

    created = start(analyst, asset["id"])
    assert created.status_code == 202, created.text
    job = created.json()
    assert job["training_eligible"] is False
    assert created.headers["Location"].endswith(job["id"])

    detail = analyst.get(f"{BASE}/validation-jobs/{job['id']}")
    assert detail.status_code == 200
    body = detail.json()
    assert body["status"] == "completed" and body["outcome"] == "review_required"
    report = body["report"]
    assert report["status"] == "review_required" and report["training_eligible"] is False
    assert report["row_count"] == 3 and report["duplicate_row_count"] == 1
    types = {c["source_name"]: c["inferred_type"] for c in report["columns"]}
    assert types["load"] == "integer"
    sensitivity = {c["source_name"]: c["sensitivity"] for c in report["columns"]}
    assert sensitivity["client_iin"] == "personal"
    kinds = {(f["finding_type"], f["column_name"]) for f in report["findings"]}
    assert {("personal_data", "client_iin"), ("duplicate", None), ("missing_value", "status")} <= kinds

    assert analyst.get(f"{BASE}/uploads/{asset['id']}").json()["status"] == "review_required"
    assert [v["id"] for v in analyst.get(f"{BASE}/uploads/{asset['id']}/profiles").json()] == [report["id"]]
    assert analyst.get(f"{BASE}/versions/{report['id']}").json()["id"] == report["id"]

    # No raw value or unkeyed fingerprint anywhere: API, findings, profile, audit.
    assert IIN not in detail.text
    plain = sha256(IIN.encode()).hexdigest()
    stored = sql(
        env,
        "SELECT coalesce(string_agg(f.value_fingerprint || f.location_document::text, ''), '') "
        "|| (SELECT summary::text FROM ml_dataset_profile WHERE dataset_version_id = %s) "
        "|| (SELECT string_agg(details::text, '') FROM audit_event) "
        "FROM ml_data_finding f WHERE f.dataset_version_id = %s",
        (UUID(report["id"]), UUID(report["id"])),
    )[0][0]
    assert IIN not in stored and plain not in stored

    actions = {row[0] for row in sql(env, "SELECT action FROM audit_event WHERE object_id = %s", (UUID(job["id"]),))}
    assert actions == {
        "ml.external_datasets.validation_job.create",
        "ml.external_datasets.validation_job.complete",
    }

    # Idempotent repeat: same job, HTTP 200, nothing new created.
    repeat = start(analyst, asset["id"])
    assert repeat.status_code == 200 and repeat.json()["id"] == job["id"]
    assert sql(env, "SELECT count(*) FROM ml_dataset_validation_job WHERE asset_id = %s", (UUID(asset["id"]),))[0][0] == 1
    conflict = start(analyst, asset["id"], "other-name")
    assert conflict.status_code == 409
    assert conflict.json()["code"] == "ml.dataset.validation_job_exists"


def test_clean_dataset_is_profiled(analyst) -> None:
    asset = upload(analyst, "clean.json", json.dumps([{"load": i, "nonce": secrets.token_hex(4)} for i in range(5)]).encode())
    job = start(analyst, asset["id"], "clean").json()
    body = analyst.get(f"{BASE}/validation-jobs/{job['id']}").json()
    assert body["outcome"] == "profiled"
    assert analyst.get(f"{BASE}/uploads/{asset['id']}").json()["status"] == "profiled"


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("broken.ndjson", b'{"a": 1}\n{"b": "SECRET-RAW-1"}\n', "schema.inconsistent_columns"),
        ("dup.json", b'[{"a": 1, "a": "SECRET-RAW-2"}]', "schema.duplicate_key"),
        ("narrow.csv", b"a,b\n1,SECRET-RAW-3\n2\n", "schema.row_too_narrow"),
        ("quote.csv", b'a\n"SECRET-RAW-4\n', "schema.csv_invalid"),
        ("big.csv", ("a\n" + "".join(f"{i}\n" for i in range(MAX_ROWS + 5))).encode(), "profile.row_limit_exceeded"),
    ],
)
def test_invalid_input_gets_safe_failed_report(analyst, name: str, content: bytes, code: str) -> None:
    asset = upload(analyst, name, content)
    job = start(analyst, asset["id"], f"bad-{name}").json()
    response = analyst.get(f"{BASE}/validation-jobs/{job['id']}")
    body = response.json()
    assert body["status"] == "completed" and body["outcome"] == "failed"
    assert body["failure_code"] == code and body["report"]["failure_code"] == code
    assert "SECRET-RAW" not in response.text
    assert analyst.get(f"{BASE}/uploads/{asset['id']}").json()["status"] == "failed"


def test_invalid_utf8_is_rejected_at_upload_without_echo(analyst) -> None:
    response = analyst.post(f"{BASE}/uploads", files={"file": ("bad.csv", b"a\n\xff\xfeSECRET-RAW-5\n")})
    assert response.status_code == 422
    assert response.json()["code"] == "ml.dataset.encoding_invalid"
    assert "SECRET-RAW" not in response.text


def test_binary_formats_are_never_profiled(env, analyst) -> None:
    parquet = upload(analyst, "data.parquet", b"PAR1" + secrets.token_bytes(16) + b"PAR1")
    response = start(analyst, parquet["id"], "binary")
    assert response.status_code == 422
    assert response.json()["code"] == "ml.dataset.format_not_ready"
    assert analyst.get(f"{BASE}/uploads/{parquet['id']}").json()["status"] == "quarantined"
    assert sql(env, "SELECT count(*) FROM ml_dataset_validation_job WHERE asset_id = %s", (UUID(parquet["id"]),))[0][0] == 0


def test_tampered_quarantine_file_errors_and_restores_status(env, analyst) -> None:
    asset = upload(analyst, "tamper.csv", unique_csv("a", ["1"]))
    storage_key = sql(env, "SELECT storage_key FROM ml_dataset_asset WHERE id = %s", (UUID(asset["id"]),))[0][0]
    path = env["quarantine"] / storage_key
    path.chmod(0o600)
    path.write_bytes(b"a\n2\n")
    job = start(analyst, asset["id"], "tamper").json()
    body = analyst.get(f"{BASE}/validation-jobs/{job['id']}").json()
    assert body["status"] == "error" and body["failure_code"] == "ml.dataset.integrity_mismatch"
    assert body["report"] is None
    assert analyst.get(f"{BASE}/uploads/{asset['id']}").json()["status"] == "quarantined"


def test_rbac_and_csrf(analyst, viewer) -> None:
    asset = upload(analyst, "rbac.csv", unique_csv("a", ["1"]))
    denied = start(viewer, asset["id"], "rbac")
    assert denied.status_code == 403
    assert viewer.get(f"{BASE}/uploads/{asset['id']}/validation-jobs").status_code == 200

    token = analyst.headers.pop("X-CSRF-Token")
    try:
        assert start(analyst, asset["id"], "rbac").status_code == 403
    finally:
        analyst.headers["X-CSRF-Token"] = token


def test_foreign_organization_data_is_invisible(env, analyst) -> None:
    foreign_asset, foreign_job, foreign_version = uuid4(), uuid4(), uuid4()
    sql(
        env,
        "INSERT INTO ml_dataset_asset (id, organization_id, original_filename, storage_key, asset_format, "
        "detected_media_type, byte_size, sha256, status, uploaded_by) VALUES "
        "(%s, %s, 'f.csv', %s, 'csv', 'text/csv', 4, %s, 'quarantined', %s)",
        (foreign_asset, env["org_b"], str(foreign_asset), "b" * 64, env["foreign_user"]),
    )
    sql(
        env,
        "INSERT INTO ml_external_dataset_version (id, organization_id, asset_id, name, version_no, status, created_by) "
        "VALUES (%s, %s, %s, 'foreign', 1, 'profiled', %s)",
        (foreign_version, env["org_b"], foreign_asset, env["foreign_user"]),
    )
    sql(
        env,
        "INSERT INTO ml_dataset_validation_job (id, organization_id, asset_id, dataset_name, status, "
        "profiler_version, max_rows, asset_status_before, requested_by, dataset_version_id, outcome, completed_at) "
        "VALUES (%s, %s, %s, 'foreign', 'completed', 'p0', 1, 'quarantined', %s, %s, 'profiled', now())",
        (foreign_job, env["org_b"], foreign_asset, env["foreign_user"], foreign_version),
    )
    assert start(analyst, str(foreign_asset), "steal").status_code == 404
    assert analyst.get(f"{BASE}/uploads/{foreign_asset}/validation-jobs").status_code == 404
    assert analyst.get(f"{BASE}/uploads/{foreign_asset}/profiles").status_code == 404
    assert analyst.get(f"{BASE}/validation-jobs/{foreign_job}").status_code == 404
    assert analyst.get(f"{BASE}/versions/{foreign_version}").status_code == 404


def test_capacity_limit_and_stale_job_recovery(env, analyst) -> None:
    blocker = upload(analyst, "blocker.csv", unique_csv("a", ["1"]))
    blocker_id = UUID(blocker["id"])
    blocker_job = uuid4()
    sql(env, "UPDATE ml_dataset_asset SET status = 'validating' WHERE id = %s", (blocker_id,))
    sql(
        env,
        "INSERT INTO ml_dataset_validation_job (id, organization_id, asset_id, dataset_name, status, "
        "profiler_version, max_rows, asset_status_before, requested_by) "
        "SELECT %s, organization_id, id, 'blocker', 'running', 'external-profiler-1.0', 1, 'quarantined', uploaded_by "
        "FROM ml_dataset_asset WHERE id = %s",
        (blocker_job, blocker_id),
    )
    waiting = upload(analyst, "waiting.csv", unique_csv("a", ["1"]))
    busy = start(analyst, waiting["id"], "waiting")
    assert busy.status_code == 429
    assert busy.json()["code"] == "ml.dataset.validation_capacity"

    sql(
        env,
        "UPDATE ml_dataset_validation_job SET created_at = now() - interval '2 hours' WHERE id = %s",
        (blocker_job,),
    )
    assert start(analyst, waiting["id"], "waiting").status_code == 202
    stale = analyst.get(f"{BASE}/validation-jobs/{blocker_job}").json()
    assert stale["status"] == "error" and stale["failure_code"] == "job.stale"
    assert analyst.get(f"{BASE}/uploads/{blocker['id']}").json()["status"] == "quarantined"


def test_no_path_to_training_or_approval(env, analyst) -> None:
    import psycopg

    asset = upload(analyst, "train.csv", unique_csv("a", ["1"]))
    job = start(analyst, asset["id"], "train").json()
    version_id = analyst.get(f"{BASE}/validation-jobs/{job['id']}").json()["dataset_version_id"]
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_external_dataset_version SET status = 'approved' WHERE id = %s", (UUID(version_id),))
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(
            env,
            "INSERT INTO ml_training_run (id, organization_id, external_dataset_version_id, algorithm, "
            "feature_schema_version, random_seed, split_strategy, hyperparameters, created_by) "
            "SELECT %s, organization_id, id, 'x', '1', 1, 'holdout', '{}', created_by "
            "FROM ml_external_dataset_version WHERE id = %s",
            (uuid4(), UUID(version_id)),
        )
    with pytest.raises(psycopg.errors.CheckViolation):
        sql(env, "UPDATE ml_dataset_asset SET status = 'approved' WHERE id = %s", (UUID(asset["id"]),))
