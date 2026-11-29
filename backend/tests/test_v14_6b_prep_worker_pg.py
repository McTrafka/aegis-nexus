"""V14.6b prepare worker and prepare-job API on a real PostgreSQL.

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection (CI
provides one). All data is synthetic and generated here. The API runs as
``aegis_app``; the worker runs in-process through ``ml_worker.run_once`` on an
engine connected as ``aegis_worker`` (the role created by migration 0012), so
grants, SECURITY DEFINER functions and triggers apply exactly as in production.
No model is trained: ``ml_training_run`` must stay empty.
"""

from __future__ import annotations

import hashlib
import os
import re
import secrets
import time
from types import SimpleNamespace
from uuid import UUID, uuid4

import pytest

import test_external_training_api as base

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

MIGRATIONS = base.MIGRATIONS  # 0001-0013: the preparation suite runs on the hardened schema
APP_PASSWORD = "app-" + secrets.token_hex(8)
WORKER_PASSWORD = "wrk-" + secrets.token_hex(8)
TRAINING = base.TRAINING
USERS = base.USERS
GROUPS = 20
ROWS = 80


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    db_name = "aegis_it6b_" + secrets.token_hex(4)
    with psycopg.connect(PG_DSN, autocommit=True) as admin:
        admin.execute(f'CREATE DATABASE "{db_name}"')
        admin.execute("DO $$BEGIN CREATE ROLE aegis_app LOGIN; EXCEPTION WHEN duplicate_object THEN NULL; END$$")
        admin.execute(f"ALTER ROLE aegis_app PASSWORD '{APP_PASSWORD}'")
    params = conninfo_to_dict(PG_DSN)
    db_dsn = make_conninfo(PG_DSN, dbname=db_name)
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        for migration in MIGRATIONS:
            connection.execute((base.ROOT / "migrations" / migration).read_text(encoding="utf-8"))
        # Test-only activation of the worker role (migration 0012 creates it NOLOGIN).
        connection.execute(f"ALTER ROLE aegis_worker LOGIN PASSWORD '{WORKER_PASSWORD}'")

    work = tmp_path_factory.mktemp("v14-6b")
    (work / "db_password").write_text(APP_PASSWORD, encoding="utf-8")
    (work / "fingerprint_key").write_bytes(secrets.token_bytes(32).hex().encode())
    (work / "split_key").write_bytes(secrets.token_bytes(32).hex().encode())
    from aegis_nexus.ml_prepare.split import split_key_id

    key_id = split_key_id((work / "split_key").read_bytes().strip())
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
        "AEGIS_ML_PROFILE_MAX_ROWS": "500",
        "AEGIS_ML_FINGERPRINT_KEY_FILE": str(work / "fingerprint_key"),
        "AEGIS_ML_WORKER_ENABLED": "true",
        "AEGIS_ML_SPLIT_KEY_FILE": str(work / "split_key"),
        "AEGIS_ML_SPLIT_KEY_ID": key_id,
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)

    from sqlalchemy import URL, create_engine

    from aegis_nexus.database import get_engine
    from aegis_nexus.security import hash_password
    from aegis_nexus.settings import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()

    org = uuid4()
    ids = {name: uuid4() for name in USERS}
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO organization (id, name, organization_type, timezone, status) "
            "VALUES (%s, 'Org A', 'bank', 'UTC', 'active')", (org,),
        )
        for name, role in USERS.items():
            connection.execute(
                "INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                "VALUES (%s, %s, %s, %s, 'active')", (ids[name], org, name, hash_password(base.PASSWORD)),
            )
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (ids[name], role))

    worker_engine = create_engine(URL.create(
        "postgresql+psycopg", username="aegis_worker", password=WORKER_PASSWORD,
        host=params.get("host", "localhost"), port=int(params.get("port", 5432)), database=db_name,
    ))
    yield {
        "users": ids,
        "db_dsn": db_dsn,
        "worker_dsn": make_conninfo(PG_DSN, dbname=db_name, user="aegis_worker", password=WORKER_PASSWORD),
        "app_dsn": make_conninfo(PG_DSN, dbname=db_name, user="aegis_app", password=APP_PASSWORD),
        "quarantine": quarantine,
        "split_key": (work / "split_key").read_bytes().strip(),
        "split_key_id": key_id,
        "worker_engine": worker_engine,
        "org": org,
    }

    worker_engine.dispose()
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
        admin.execute("ALTER ROLE aegis_worker NOLOGIN PASSWORD NULL")


@pytest.fixture(scope="module")
def clients(env):
    return {name: base._client(name) for name in USERS}


def sql(env, query: str, params=(), *, bypass_triggers: bool = False):
    return base.sql(env, query, params, bypass_triggers=bypass_triggers)


def as_role(env, role: str, query: str, params=()):
    import psycopg

    with psycopg.connect(env[f"{role}_dsn"], autocommit=True) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


def worker_settings(env, **overrides) -> SimpleNamespace:
    values = {
        "ml_worker_lease_seconds": 120, "ml_worker_heartbeat_seconds": 30, "ml_worker_timeout_seconds": 600,
        "ml_worker_max_rows": 50_000, "ml_dataset_quarantine_root": env["quarantine"],
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def work(env, **overrides) -> str | None:
    from aegis_nexus import ml_worker

    return ml_worker.run_once(env["worker_engine"], worker_settings(env, **overrides),
                              worker_id="it-worker", split_key=env["split_key"])


def prep_csv(marker: str) -> bytes:
    zones = ("core", "edge", "dmz")
    lines = ["component_ref,zone,load_level,contact_email,incident,incident_copy,batch"]
    for i in range(ROWS):
        zone = "" if i == 7 else zones[i % 3]
        lines.append(f"cmp-{i % GROUPS},{zone},{(i * 7) % 13}.5,user{i}.{marker}@example.invalid,"
                     f"{i % 2},{i % 2},{marker}")
    return ("\n".join(lines) + "\n").encode()


def control_csv(marker: str) -> bytes:
    """Shape of the Stage 2C control mapping: 384 rows, 16 groups of 24 rows (synthetic)."""
    zones = ("core", "edge", "dmz")
    lines = ["component_ref,zone,load_level,contact_email,incident,incident_copy,batch"]
    for i in range(384):
        lines.append(f"cmp-{i // 24},{zones[i % 3]},{(i * 7) % 13}.5,user{i}.{marker}@example.invalid,"
                     f"{i % 2},{i % 2},{marker}")
    return ("\n".join(lines) + "\n").encode()


def ready(clients, name: str, *, content=prep_csv) -> tuple[str, dict, str]:
    """Approved dataset version + approved group-split mapping (synthetic)."""
    marker = secrets.token_hex(5)
    report, _ = base.profiled(clients["analyst"], name, content=content(marker))
    base.govern(clients, report)
    mapping = base.submitted_mapping(clients, report["id"])
    assert base.vote(clients["admin"], mapping).status_code == 201
    approved = base.vote(clients["admin2"], mapping)
    assert approved.status_code == 201 and approved.json()["status"] == "approved", approved.text
    return report["id"], approved.json(), marker


def enqueue(client, version_id: str, mapping: dict):
    return client.post(f"{TRAINING}/dataset-versions/{version_id}/preparations", json={"mapping_id": mapping["id"]})


def job_row(env, job_id) -> dict:
    row = sql(env, "SELECT status::text, attempt, failure_code, result, lease_token FROM ml_training_prep_job "
                   "WHERE id = %s", (UUID(str(job_id)),))[0]
    return dict(zip(("status", "attempt", "failure_code", "result", "lease_token"), row))


def asset_path(env, version_id: str):
    key = sql(env, "SELECT a.storage_key FROM ml_dataset_asset a JOIN ml_external_dataset_version v "
                   "ON v.asset_id = a.id WHERE v.id = %s", (UUID(version_id),))[0][0]
    return env["quarantine"] / key


def no_queued_jobs(env) -> None:
    assert sql(env, "SELECT count(*) FROM ml_training_prep_job WHERE status IN ('queued', 'running')")[0][0] == 0


# ----------------------------------------------------------------- happy path


def test_capabilities_and_rbac_and_prepare_succeeds(env, clients) -> None:
    capabilities = clients["viewer"].get("/api/v1/ml-capabilities").json()
    assert capabilities["approved_external"]["worker"] is True
    assert capabilities["approved_external"]["training"] is False
    assert capabilities["synthetic_only"] is True

    version_id, mapping, marker = ready(clients, "prep-happy")
    for name in ("analyst", "analyst2", "viewer", "modeler"):
        refused = enqueue(clients[name], version_id, mapping)
        assert refused.status_code == 403, (name, refused.text)
    created = enqueue(clients["admin"], version_id, mapping)
    assert created.status_code == 201, created.text
    job = created.json()
    assert job["kind"] == "prepare" and job["status"] == "queued"
    assert created.headers["Location"].endswith(f"/preparations/{job['id']}")
    duplicate = enqueue(clients["admin2"], version_id, mapping)
    assert duplicate.status_code == 409 and duplicate.json()["code"] == "ml.prep_job.active_exists"

    path = asset_path(env, version_id)
    before = (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns)
    assert work(env) == "succeeded"
    assert (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns) == before

    read = clients["viewer"].get(f"{TRAINING}/preparations/{job['id']}")
    assert read.status_code == 200
    body = read.json()
    assert body["status"] == "succeeded" and body["attempt"] == 1
    result = body["result"]
    assert result["rows_read"] == ROWS
    assert sum(result["rows"].values()) + sum(result["excluded"].values()) == ROWS
    assert result["group_overlap"] == 0
    assert result["groups"]["total"] == GROUPS
    assert sum(result["groups"][part] for part in ("train", "validation", "test")) == GROUPS
    assert all(result["rows"][part] > 0 for part in ("train", "validation", "test"))
    text = read.text
    for leaked in (marker, "cmp-", "example.invalid", "core", "edge", "dmz"):
        assert leaked not in text, leaked

    listing = clients["viewer"].get(f"{TRAINING}/dataset-versions/{version_id}/preparations")
    assert listing.status_code == 200 and [item["id"] for item in listing.json()["items"]] == [job["id"]]

    audit = sql(env, "SELECT action, row_to_json(a)::text FROM audit_event a WHERE object_type = "
                     "'ml_training_prep_job' AND object_id = %s", (UUID(job["id"]),))
    actions = {row[0] for row in audit}
    assert {"ml.external_training.prep_job.enqueue", "ml.external_training.prep_job.claim",
            "ml.external_training.prep_job.complete"} <= actions
    for _, row in audit:
        assert marker not in row and "cmp-" not in row and "example.invalid" not in row

    eligibility = base.eligibility(clients["viewer"], version_id)
    assert eligibility["training_enabled"] is False
    assert sql(env, "SELECT count(*) FROM ml_training_run")[0][0] == 0
    no_queued_jobs(env)


def test_result_is_deterministic_for_the_same_inputs(env, clients) -> None:
    version_id, mapping, _ = ready(clients, "prep-repeat")
    first = enqueue(clients["admin"], version_id, mapping).json()
    assert work(env) == "succeeded"
    second = enqueue(clients["admin"], version_id, mapping).json()
    assert work(env) == "succeeded"
    one, two = job_row(env, first["id"])["result"], job_row(env, second["id"])["result"]
    assert one["split_checksum"] == two["split_checksum"]
    assert one["preprocessing_checksum"] == two["preprocessing_checksum"]
    assert one["result_checksum"] == two["result_checksum"]


# ------------------------------------------------------------ fail-closed paths


def test_asset_tamper_fails_with_checksum_drift(env, clients) -> None:
    version_id, mapping, _ = ready(clients, "prep-tamper")
    job = enqueue(clients["admin"], version_id, mapping).json()
    path = asset_path(env, version_id)
    path.write_bytes(path.read_bytes() + b"cmp-0,core,1.5,x@example.invalid,1,1,x\n")
    assert work(env) == "failed"
    row = job_row(env, job["id"])
    assert row["failure_code"] == "checksum_drift.asset" and row["result"] is None and row["attempt"] == 1
    no_queued_jobs(env)


def test_mapping_document_drift_fails_closed(env, clients) -> None:
    version_id, mapping, _ = ready(clients, "prep-mapping-drift")
    job = enqueue(clients["admin"], version_id, mapping).json()
    sql(env, "UPDATE ml_feature_mapping SET mapping_document = jsonb_set(mapping_document, "
             "'{feature_schema_version}', '\"ext-fs-x\"') WHERE id = %s", (UUID(mapping["id"]),),
        bypass_triggers=True)
    assert work(env) == "failed"
    assert job_row(env, job["id"])["failure_code"].startswith("checksum_drift.")
    no_queued_jobs(env)


def test_unapproved_mapping_cannot_be_enqueued(env, clients) -> None:
    marker = secrets.token_hex(5)
    report, _ = base.profiled(clients["analyst"], "prep-unapproved", content=prep_csv(marker))
    base.govern(clients, report)
    mapping = base.submitted_mapping(clients, report["id"])
    refused = enqueue(clients["admin"], report["id"], mapping)
    assert refused.status_code == 409 and refused.json()["code"] == "ml.prep_job.mapping_not_approved"


def test_timeout_fails_without_retry(env, clients, monkeypatch) -> None:
    from aegis_nexus import ml_worker

    version_id, mapping, _ = ready(clients, "prep-timeout")
    job = enqueue(clients["admin"], version_id, mapping).json()
    monkeypatch.setattr(ml_worker, "run_prepare", lambda *_a, **_k: time.sleep(5))
    assert work(env, ml_worker_timeout_seconds=1) == "failed"
    row = job_row(env, job["id"])
    assert row["failure_code"] == "limits.timeout" and row["attempt"] == 1
    no_queued_jobs(env)


def test_memory_error_is_retried_then_succeeds(env, clients, monkeypatch) -> None:
    from aegis_nexus import ml_worker

    version_id, mapping, _ = ready(clients, "prep-memory")
    job = enqueue(clients["admin"], version_id, mapping).json()
    real = ml_worker.run_prepare

    def exhausted(*_args, **_kwargs):
        raise MemoryError

    monkeypatch.setattr(ml_worker, "run_prepare", exhausted)
    assert work(env) == "queued"
    assert job_row(env, job["id"])["status"] == "queued"
    monkeypatch.setattr(ml_worker, "run_prepare", real)
    assert work(env) == "succeeded"
    assert job_row(env, job["id"])["attempt"] == 2


def test_lease_loss_is_reaped_and_stale_token_is_rejected(env, clients) -> None:
    import json

    version_id, mapping, _ = ready(clients, "prep-reap")
    job = enqueue(clients["admin"], version_id, mapping).json()
    # A worker claims the job and dies (no heartbeat, no completion).
    claimed = as_role(env, "worker", "SELECT job_id, lease_token FROM ml_prep_job_claim('dead-worker', 10)")
    assert str(claimed[0][0]) == job["id"]
    stale_token = claimed[0][1]
    assert as_role(env, "worker", "SELECT ml_prep_job_reap()")[0][0] == 0  # lease still valid
    sql(env, "UPDATE ml_training_prep_job SET lease_expires_at = clock_timestamp() - interval '1 second' "
             "WHERE id = %s", (UUID(job["id"]),), bypass_triggers=True)
    assert as_role(env, "worker", "SELECT ml_prep_job_reap()")[0][0] == 1
    assert job_row(env, job["id"])["status"] == "queued"
    assert as_role(env, "worker", "SELECT ml_prep_job_heartbeat(%s, %s, 30)", (UUID(job["id"]), stale_token))[0][0] is False
    assert work(env) == "succeeded"
    assert job_row(env, job["id"])["attempt"] == 2
    result = job_row(env, job["id"])["result"]  # a contract-valid result, replayed with the dead lease
    late = as_role(env, "worker", "SELECT ml_prep_job_complete(%s, %s, %s::jsonb, %s)",
                   (UUID(job["id"]), stale_token, json.dumps(result), result["result_checksum"]))
    assert late[0][0] is False
    assert job_row(env, job["id"])["status"] == "succeeded"


def test_retries_are_bounded(env, clients) -> None:
    version_id, mapping, _ = ready(clients, "prep-bounded")
    job = enqueue(clients["admin"], version_id, mapping).json()
    for attempt in (1, 2, 3):
        claimed = as_role(env, "worker", "SELECT job_id, lease_token FROM ml_prep_job_claim('flaky', 10)")
        assert str(claimed[0][0]) == job["id"]
        status = as_role(env, "worker", "SELECT ml_prep_job_fail(%s, %s, 'internal_error')",
                         (claimed[0][0], claimed[0][1]))[0][0]
        assert status == ("failed" if attempt == 3 else "queued")
    row = job_row(env, job["id"])
    assert row["status"] == "failed" and row["attempt"] == 3 and row["failure_code"] == "internal_error"
    assert as_role(env, "worker", "SELECT count(*) FROM ml_prep_job_claim('flaky', 10)")[0][0] == 0


def test_cancel_is_admin_only_and_terminal(env, clients) -> None:
    version_id, mapping, _ = ready(clients, "prep-cancel")
    job = enqueue(clients["admin"], version_id, mapping).json()
    assert clients["analyst"].post(f"{TRAINING}/preparations/{job['id']}/cancel").status_code == 403
    cancelled = clients["admin2"].post(f"{TRAINING}/preparations/{job['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    again = clients["admin"].post(f"{TRAINING}/preparations/{job['id']}/cancel")
    assert again.status_code == 409 and again.json()["code"] == "ml.prep_job.not_cancellable"
    assert work(env) is None
    missing = clients["admin"].get(f"{TRAINING}/preparations/{uuid4()}")
    assert missing.status_code == 404
    no_queued_jobs(env)


def test_disabled_flag_refuses_enqueue(env, clients, monkeypatch) -> None:
    from aegis_nexus.settings import get_settings

    version_id, mapping, _ = ready(clients, "prep-flag-off")
    monkeypatch.setenv("AEGIS_ML_WORKER_ENABLED", "false")
    get_settings.cache_clear()
    try:
        refused = enqueue(clients["admin"], version_id, mapping)
        assert refused.status_code == 403 and refused.json()["code"] == "ml.worker.disabled"
        assert clients["viewer"].get("/api/v1/ml-capabilities").json()["approved_external"]["worker"] is False
    finally:
        monkeypatch.setenv("AEGIS_ML_WORKER_ENABLED", "true")
        get_settings.cache_clear()


def test_split_key_id_is_required_and_pinned_in_config(env, clients, monkeypatch) -> None:
    """C0.7: flag on without a valid AEGIS_ML_SPLIT_KEY_ID refuses (fail-closed); the ID is in config."""
    from aegis_nexus.settings import get_settings

    version_id, mapping, _ = ready(clients, "prep-key-id")
    for bad in ("", "A" * 64, "0" * 63):
        monkeypatch.setenv("AEGIS_ML_SPLIT_KEY_ID", bad)
        get_settings.cache_clear()
        try:
            refused = enqueue(clients["admin"], version_id, mapping)
            assert refused.status_code == 403 and refused.json()["code"] == "ml.worker.disabled", bad
            assert clients["viewer"].get("/api/v1/ml-capabilities").json()["approved_external"]["worker"] is False
        finally:
            monkeypatch.setenv("AEGIS_ML_SPLIT_KEY_ID", env["split_key_id"])
            get_settings.cache_clear()
    job = enqueue(clients["admin"], version_id, mapping).json()
    config = sql(env, "SELECT config FROM ml_training_prep_job WHERE id = %s", (UUID(job["id"]),))[0][0]
    assert config["split_key_id"] == env["split_key_id"]
    assert "split_key" not in config and env["split_key"].decode() not in str(config)
    assert work(env) == "succeeded"
    assert job_row(env, job["id"])["result"]["config_checksum"] == job["config_checksum"]


def test_split_key_rotation_without_api_update_fails_with_config_drift(env, clients) -> None:
    """A worker holding another key than the one pinned at enqueue stops with checksum_drift.config, no retry."""
    from aegis_nexus import ml_worker

    version_id, mapping, _ = ready(clients, "prep-key-rotated")
    job = enqueue(clients["admin"], version_id, mapping).json()
    rotated = secrets.token_bytes(32).hex().encode()
    assert ml_worker.run_once(env["worker_engine"], worker_settings(env), worker_id="it-worker",
                              split_key=rotated) == "failed"
    row = job_row(env, job["id"])
    assert row["failure_code"] == "checksum_drift.config" and row["attempt"] == 1 and row["result"] is None
    no_queued_jobs(env)


# ----------------------------------------------- C0.5 control smoke, end to end


@pytest.fixture
def live_api(env):
    """The application on a real HTTP port (uvicorn in a thread), for the stdlib smoke script."""
    import socket
    import threading

    import uvicorn

    from aegis_nexus.main import app

    probe = socket.socket()
    probe.bind(("127.0.0.1", 0))
    port = probe.getsockname()[1]
    probe.close()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", lifespan="off"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.monotonic() + 15
    while not server.started and time.monotonic() < deadline:
        time.sleep(0.05)
    assert server.started, "uvicorn did not start"
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


def run_smoke(base_url: str, tmp_path, version_id: str, mapping_id: str, *args: str):
    import subprocess
    import sys

    password = tmp_path / "admin.password"
    password.write_text(base.PASSWORD, encoding="utf-8")
    password.chmod(0o600)
    smoke_env = {
        "PATH": os.environ.get("PATH", ""), "AEGIS_SMOKE_BASE_URL": base_url, "AEGIS_SMOKE_ALLOW_DIRECT_API": "1",
        "AEGIS_SMOKE_USER": "admin", "AEGIS_SMOKE_USER_PASSWORD_FILE": str(password),
        "AEGIS_SMOKE_VERSION_ID": version_id, "AEGIS_SMOKE_MAPPING_ID": mapping_id,
        "AEGIS_SMOKE_HOLD_SECONDS": "2", "AEGIS_SMOKE_TIMEOUT_SECONDS": "30",
    }
    script = base.ROOT / "scripts" / "v14_6b_prepare_smoke.py"
    return subprocess.run([sys.executable, "-I", str(script), *args], capture_output=True, text=True,
                          env=smoke_env, check=False, timeout=120)


def test_control_smoke_two_phases_against_the_real_api_and_worker(env, clients, live_api, tmp_path) -> None:
    """Plan 6.2: enqueue while no worker runs (stays queued, duplicate 409), run the worker, verify 288/48/48."""
    version_id, mapping, marker = ready(clients, "prep-control", content=control_csv)
    enqueued = run_smoke(live_api, tmp_path, version_id, mapping["id"], "--phase", "enqueue")
    assert enqueued.returncode == 0, enqueued.stdout + enqueued.stderr
    assert "PASS worker stopped: after 2 s the job is still queued, attempt 0" in enqueued.stdout
    assert "PASS duplicate enqueue: 409 ml.prep_job.active_exists" in enqueued.stdout
    job_id = re.search(r"^JOB_ID=(\S+)$", enqueued.stdout, re.MULTILINE).group(1)
    assert job_row(env, job_id)["status"] == "queued"

    assert work(env) == "succeeded"  # the worker, started only now (in-process, as aegis_worker)

    verified = run_smoke(live_api, tmp_path, version_id, mapping["id"], "--phase", "verify", "--job", job_id)
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert "rows_read 384, split 288/48/48, excluded 0, groups 16" in verified.stdout
    config = sql(env, "SELECT config FROM ml_training_prep_job WHERE id = %s", (UUID(job_id),))[0][0]
    assert config["split_key_id"] == env["split_key_id"]
    for output in (enqueued.stdout + enqueued.stderr, verified.stdout + verified.stderr):
        for leaked in (marker, "cmp-", "example.invalid", base.PASSWORD):
            assert leaked not in output, leaked
    assert sql(env, "SELECT count(*) FROM ml_training_run")[0][0] == 0
    no_queued_jobs(env)


# ------------------------------------------------------------------ privileges


GOVERNANCE_TABLES = [
    "ml_training_prep_job", "ml_feature_mapping", "ml_external_dataset_version", "ml_dataset_asset",
    "ml_dataset_profile", "ml_dataset_column", "ml_dataset_review_submission", "ml_dataset_approval",
    "ml_dataset_provenance",
]


@pytest.mark.parametrize("table", GOVERNANCE_TABLES)
def test_worker_cannot_select_governance_tables(env, table) -> None:
    import psycopg

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_role(env, "worker", f"SELECT 1 FROM {table} LIMIT 1")


@pytest.mark.parametrize("query", [
    "INSERT INTO ml_training_prep_job (id) VALUES (gen_random_uuid())",
    "UPDATE ml_training_prep_job SET attempt = attempt",
    "DELETE FROM ml_training_prep_job",
    "UPDATE ml_feature_mapping SET updated_at = updated_at",
    "UPDATE ml_external_dataset_version SET status = status",
    "SELECT count(*) FROM audit_event",
    "SELECT count(*) FROM ml_training_run",
    "INSERT INTO ml_training_run DEFAULT VALUES",
    "SELECT count(*) FROM app_user",
    "SELECT ml_prep_job_enqueue(gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), "
    "repeat('0', 64), '{}'::jsonb, repeat('0', 64), 'x')",
])
def test_worker_role_has_no_write_or_audit_access(env, query) -> None:
    import psycopg

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_role(env, "worker", query)


@pytest.mark.parametrize("query", [
    "UPDATE ml_training_prep_job SET attempt = attempt",
    "DELETE FROM ml_training_prep_job",
    "INSERT INTO ml_training_prep_job (id) VALUES (gen_random_uuid())",
    "SELECT * FROM ml_prep_job_claim('app', 30)",
])
def test_app_role_uses_functions_only(env, query) -> None:
    import psycopg

    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        as_role(env, "app", query)


def test_worker_has_no_privilege_on_any_table_or_sequence(env) -> None:
    privileges = ("SELECT", "INSERT", "UPDATE", "DELETE", "TRUNCATE", "REFERENCES", "TRIGGER")
    checks = " OR ".join(f"has_table_privilege('aegis_worker', c.oid, '{p}')" for p in privileges)
    rows = sql(env, f"""
        SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relkind IN ('r', 'p', 'v', 'm', 'f') AND ({checks})""")
    assert rows == []
    sequences = sql(env, """
        SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
         WHERE n.nspname = 'public' AND c.relkind = 'S'
           AND (has_sequence_privilege('aegis_worker', c.oid, 'USAGE')
             OR has_sequence_privilege('aegis_worker', c.oid, 'SELECT'))""")
    assert sequences == []


def test_worker_executes_only_the_lease_interface(env) -> None:
    rows = sql(env, """
        SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
         WHERE n.nspname = 'public' AND left(p.proname, 3) = 'ml_'
           AND has_function_privilege('aegis_worker', p.oid, 'EXECUTE')
           AND NOT has_function_privilege('public', p.oid, 'EXECUTE')""")
    assert sorted(row[0] for row in rows) == sorted([
        "ml_prep_job_claim", "ml_prep_job_heartbeat", "ml_prep_job_input",
        "ml_prep_job_complete", "ml_prep_job_fail", "ml_prep_job_reap",
        # issue #93 (0017): the lease interface of experimental training runs, same pattern
        "ml_train_job_claim", "ml_train_job_heartbeat", "ml_train_job_input",
        "ml_train_job_complete", "ml_train_job_fail", "ml_train_job_reap",
    ])


# ------------------------------------------------------------- job input (§1.2)


def job_input(env, job_id, token):
    return as_role(env, "worker", "SELECT ml_prep_job_input(%s, %s)", (UUID(str(job_id)), token))[0][0]


def claim(env, owner: str = "it-input"):
    rows = as_role(env, "worker", "SELECT job_id, lease_token FROM ml_prep_job_claim(%s, 30)", (owner,))
    assert rows, "nothing to claim"
    return rows[0]


def finish(env, job_id, token) -> None:
    """Close a manually claimed job with a non-retryable code so no job leaks into later tests."""
    as_role(env, "worker", "SELECT ml_prep_job_fail(%s, %s, 'policy.blocked')", (job_id, token))


def test_job_input_opens_only_the_claimed_job_with_its_live_lease(env, clients) -> None:
    from aegis_nexus.external_training import policy_snapshot, policy_snapshot_from_input
    from aegis_nexus.database import get_engine

    first_version, first_mapping, marker = ready(clients, "prep-input-a")
    second_version, second_mapping, _ = ready(clients, "prep-input-b")
    first = enqueue(clients["admin"], first_version, first_mapping).json()
    second = enqueue(clients["admin"], second_version, second_mapping).json()
    # Before a claim nobody can read the inputs, whatever token is offered.
    assert job_input(env, first["id"], uuid4()) is None
    a_id, a_token = claim(env)
    b_id, b_token = claim(env)
    assert {str(a_id), str(b_id)} == {first["id"], second["id"]}

    document = job_input(env, a_id, a_token)
    assert document["job_id"] == str(a_id)
    assert set(document) == {
        "job_id", "organization_id", "dataset_version_id", "mapping_id", "pinned", "current", "mapping_status",
        "mapping_document", "row_count", "storage_key", "asset_format", "profile_columns", "policy",
    }
    assert document["row_count"] == ROWS and document["mapping_status"] == "approved"
    text = str(document)
    for leaked in (marker, "cmp-", "example.invalid", "password", "session"):
        assert leaked not in text, leaked
    # The worker recomputes exactly the policy snapshot the API pinned at enqueue time.
    version_id = UUID(document["dataset_version_id"])
    with get_engine().connect() as connection:
        _, api_checksum = policy_snapshot(connection, version_id, UUID(document["organization_id"]))
    _, worker_checksum = policy_snapshot_from_input(version_id, document["policy"])
    assert worker_checksum == api_checksum == document["pinned"]["policy_snapshot"].strip()

    # Wrong token, a token of another running job, and a random token: nothing.
    assert job_input(env, a_id, b_token) is None
    assert job_input(env, b_id, a_token) is None
    assert job_input(env, a_id, uuid4()) is None
    assert job_input(env, b_id, b_token)["job_id"] == str(b_id)

    # Expired lease: nothing, even with the right token.
    sql(env, "UPDATE ml_training_prep_job SET lease_expires_at = clock_timestamp() - interval '1 second' "
             "WHERE id = %s", (a_id,), bypass_triggers=True)
    assert job_input(env, a_id, a_token) is None

    # Re-claimed after the reaper: the old token stays dead, the new one works.
    assert as_role(env, "worker", "SELECT ml_prep_job_reap()")[0][0] == 1
    c_id, c_token = claim(env)
    assert c_id == a_id and c_token != a_token
    assert job_input(env, a_id, a_token) is None
    assert job_input(env, a_id, c_token)["job_id"] == str(a_id)

    finish(env, a_id, c_token)
    finish(env, b_id, b_token)
    # Terminal jobs expose nothing.
    assert job_input(env, a_id, c_token) is None and job_input(env, b_id, b_token) is None
    no_queued_jobs(env)
    assert sql(env, "SELECT count(*) FROM ml_training_run")[0][0] == 0


def test_lost_lease_discards_the_run_without_reading_input(env, clients, monkeypatch) -> None:
    from aegis_nexus import ml_worker

    version_id, mapping, _ = ready(clients, "prep-input-lost")
    job = enqueue(clients["admin"], version_id, mapping).json()
    real = ml_worker.load_job_input

    def expire_then_load(connection, job_id, token, root):
        sql(env, "UPDATE ml_training_prep_job SET lease_expires_at = clock_timestamp() - interval '1 second' "
                 "WHERE id = %s", (job_id,), bypass_triggers=True)
        return real(connection, job_id, token, root)

    monkeypatch.setattr(ml_worker, "load_job_input", expire_then_load)
    assert work(env) == "lost"
    assert job_row(env, job["id"])["result"] is None
    monkeypatch.setattr(ml_worker, "load_job_input", real)
    assert as_role(env, "worker", "SELECT ml_prep_job_reap()")[0][0] == 1
    assert work(env) == "succeeded"
    assert job_row(env, job["id"])["attempt"] == 2
    no_queued_jobs(env)


def test_training_run_table_stays_empty_after_the_module(env) -> None:
    assert sql(env, "SELECT count(*) FROM ml_training_run")[0][0] == 0
    assert sql(env, "SELECT has_table_privilege('aegis_worker', 'ml_training_run', 'SELECT')")[0][0] is False
