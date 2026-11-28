"""LLM draft: the audited accept step on a real PostgreSQL (job -> result -> accept -> audit_event).

Runs when ``AEGIS_TEST_PG_DSN`` points to a PostgreSQL superuser connection (CI provides one);
otherwise the module is skipped. The model is replaced by a canned answer; everything else
(login, CSRF, RBAC, the SELECT on import_job, the audit_event insert) is real.
"""

from __future__ import annotations

import json
import os
import secrets
import time
from hashlib import sha256
from uuid import uuid4

import pytest

PG_DSN = os.environ.get("AEGIS_TEST_PG_DSN")
pytestmark = pytest.mark.skipif(not PG_DSN, reason="AEGIS_TEST_PG_DSN is not set")

URL = "/api/v1/imports/llm-draft"
PASSWORD = "it-" + secrets.token_hex(12)
APP_PASSWORD = "app-" + secrets.token_hex(8)
TEXT = "Платёжный шлюз зависит от процессинга. Процессинг зависит от БД."


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    import psycopg
    from psycopg.conninfo import conninfo_to_dict, make_conninfo

    from test_external_dataset_validation_api import MIGRATIONS, ROOT

    db_name = "aegis_llm_" + secrets.token_hex(4)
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

    work = tmp_path_factory.mktemp("llm-pg")
    (work / "db_password").write_text(APP_PASSWORD, encoding="utf-8")
    overrides = {
        "AEGIS_DB_HOST": params.get("host", "localhost"),
        "AEGIS_DB_PORT": str(params.get("port", "5432")),
        "AEGIS_DB_NAME": db_name,
        "AEGIS_DB_USER": "aegis_app",
        "AEGIS_DB_PASSWORD_FILE": str(work / "db_password"),
        "AEGIS_COOKIE_SECURE": "false",
        "AEGIS_LLM_DRAFT_ENABLED": "true",
        "AEGIS_LLM_BASE_URL": "http://ollama:11434",
        "AEGIS_LLM_MODEL": "m:1",
    }
    previous = {key: os.environ.get(key) for key in overrides}
    os.environ.update(overrides)

    from aegis_nexus.database import get_engine
    from aegis_nexus.security import hash_password
    from aegis_nexus.settings import get_settings

    get_settings.cache_clear()
    get_engine.cache_clear()

    org_a, org_b = uuid4(), uuid4()
    users = {"modeler": (uuid4(), org_a, "Modeler"), "other": (uuid4(), org_a, "Modeler"),
             "viewer": (uuid4(), org_a, "Viewer"), "foreign": (uuid4(), org_b, "Modeler")}
    with psycopg.connect(db_dsn, autocommit=True) as connection:
        connection.execute(
            "INSERT INTO organization (id, name, organization_type, timezone, status) VALUES "
            "(%s, 'Org A', 'bank', 'UTC', 'active'), (%s, 'Org B', 'bank', 'UTC', 'inactive')",
            (org_a, org_b),
        )
        for username, (user_id, org, role) in users.items():
            connection.execute(
                "INSERT INTO app_user (id, organization_id, username, password_hash, status) "
                "VALUES (%s, %s, %s, %s, 'active')",
                (user_id, org, username, hash_password(PASSWORD)),
            )
            connection.execute("INSERT INTO user_role (user_id, role) VALUES (%s, %s)", (user_id, role))

    yield {"db_dsn": db_dsn, "users": {k: v[0] for k, v in users.items()}, "org_a": org_a}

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


@pytest.fixture(autouse=True)
def fake_model(monkeypatch, env):
    from aegis_nexus.llm_draft import generate_draft
    from aegis_nexus.llm_draft_jobs import QUEUE
    from test_llm_draft import GOOD_RAW

    QUEUE.reset()
    monkeypatch.setattr(
        "aegis_nexus.routers.llm_draft.generate_draft",
        lambda text, **kwargs: generate_draft(text, chat=lambda *a: json.dumps(GOOD_RAW), **kwargs),
    )
    yield
    QUEUE.reset()


def _client(username: str):
    from fastapi.testclient import TestClient

    from aegis_nexus.main import app
    from aegis_nexus.settings import get_settings

    client = TestClient(app, client=("127.0.0.1", 50000))
    response = client.post("/api/v1/auth/login", json={"username": username, "password": PASSWORD})
    assert response.status_code == 204, response.text
    client.headers["X-CSRF-Token"] = client.cookies.get(get_settings().csrf_cookie_name)
    return client


def _sql(env, query, params=()):
    import psycopg

    with psycopg.connect(env["db_dsn"], autocommit=True) as connection:
        cursor = connection.execute(query, params)
        return cursor.fetchall() if cursor.description else None


def _import(env, owner: str, org=None) -> tuple[str, str]:
    import_id, digest = uuid4(), sha256(secrets.token_bytes(8)).hexdigest()
    _sql(
        env,
        "INSERT INTO import_job (id, organization_id, requested_by, format, original_filename, "
        "stored_object_ref, content_sha256, size_bytes) VALUES (%s, %s, %s, 'json', 'draft.json', 'ref', %s, 10)",
        (import_id, org or env["org_a"], env["users"][owner], digest),
    )
    return str(import_id), digest


def _finished_job(client) -> str:
    response = client.post(URL, json={"text": TEXT})
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        body = client.get(f"{URL}/{job_id}").json()
        if body["status"] in {"succeeded", "failed"}:
            assert body["status"] == "succeeded", body
            return job_id
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def _accept(client, job_id, import_id):
    return client.post(
        f"{URL}/{job_id}/accept",
        json={"import_id": import_id, "components_kept": 3, "dependencies_kept": 2,
              "dependencies_removed": 1, "dependencies_reversed": 0},
    )


def test_accept_writes_one_audit_event_linking_draft_and_import(env) -> None:
    client = _client("modeler")
    job_id = _finished_job(client)
    import_id, digest = _import(env, "modeler")
    response = _accept(client, job_id, import_id)
    assert response.status_code == 200, response.text
    rows = _sql(
        env,
        "SELECT actor_user_id, action, object_type, object_id, result, details FROM audit_event "
        "WHERE action = 'imports.llm_draft.accept' AND object_id = %s",
        (import_id,),
    )
    assert len(rows) == 1
    actor, _, object_type, _, result, details = rows[0]
    assert str(actor) == str(env["users"]["modeler"]) and object_type == "import_job" and result == "success"
    assert details["draft_job_id"] == job_id and details["import_content_sha256"] == digest
    assert details["reviewer_reported"]["dependencies_removed"] == 1
    assert TEXT not in json.dumps(details)  # only the hash of the input is stored
    # the draft job itself was audited, also without the text
    job_rows = _sql(env, "SELECT details FROM audit_event WHERE action = 'imports.llm_draft' AND result = 'success'")
    assert job_rows and TEXT not in json.dumps([r[0] for r in job_rows])


def test_accept_refuses_another_users_and_another_orgs_import(env) -> None:
    client = _client("modeler")
    job_id = _finished_job(client)
    foreign_owner, _ = _import(env, "other")                        # same org, other user
    foreign_org, _ = _import(env, "foreign", org=_org_b(env))       # other organization
    for import_id in (foreign_owner, foreign_org, str(uuid4())):
        response = _accept(client, job_id, import_id)
        assert response.status_code == 404, response.text
        assert response.json()["code"] == "llm_draft.import_not_found"
    assert not _sql(
        env,
        "SELECT 1 FROM audit_event WHERE action = 'imports.llm_draft.accept' AND object_id = ANY(%s::uuid[])",
        ([foreign_owner, foreign_org],),
    )


def _org_b(env):
    return _sql(env, "SELECT organization_id FROM app_user WHERE id = %s", (env["users"]["foreign"],))[0][0]


def test_job_is_private_to_its_creator_and_viewer_is_forbidden(env) -> None:
    owner, other, viewer = _client("modeler"), _client("other"), _client("viewer")
    job_id = _finished_job(owner)
    assert other.get(f"{URL}/{job_id}").status_code == 404
    import_id, _ = _import(env, "other")
    assert _accept(other, job_id, import_id).status_code == 404
    assert viewer.post(URL, json={"text": TEXT}).status_code == 403


def _failed_job(client) -> dict:
    response = client.post(URL, json={"text": TEXT})
    assert response.status_code == 202, response.text
    job_id = response.json()["job_id"]
    deadline = time.monotonic() + 20
    while time.monotonic() < deadline:
        body = client.get(f"{URL}/{job_id}").json()
        if body["status"] in {"succeeded", "failed"}:
            assert body["status"] == "failed", body
            return body
        time.sleep(0.05)
    raise AssertionError("job did not finish")


def _unreachable_model(text, **kwargs):
    """The real Ollama HTTP call (llm_draft.ollama_chat) against a closed local port: connection refused."""
    from aegis_nexus.llm_draft import generate_draft, ollama_chat

    return generate_draft(text, chat=lambda _url, model, user_text, _timeout: ollama_chat("http://127.0.0.1:9", model, user_text, 5), **kwargs)


def _non_json_model(text, **kwargs):
    from aegis_nexus.llm_draft import generate_draft

    return generate_draft(text, chat=lambda *_a: "The payment gateway depends on processing.", **kwargs)


@pytest.mark.parametrize(
    ("model", "expected_code"),
    [(_unreachable_model, "llm_draft.unavailable"), (_non_json_model, None)],
    ids=["model-unreachable", "model-answers-free-text"],
)
def test_failed_draft_is_audited_as_failed_on_postgresql(env, monkeypatch, model, expected_code) -> None:
    """Issue #89 regression: the real failure path of the draft job (POST -> queued job -> generate_draft ->
    LlmDraftError -> _audit) stores one imports.llm_draft record with result='failed' and the error code,
    accepted by the audit_event CHECK (success | denied | failed), without the input text."""
    monkeypatch.setattr("aegis_nexus.routers.llm_draft.generate_draft", model)
    client = _client("modeler")
    job = _failed_job(client)
    code = job["error"]["code"]
    assert code.startswith("llm_draft.") and (expected_code is None or code == expected_code), job["error"]
    assert job["result"] is None

    rows = _sql(
        env,
        "SELECT actor_user_id, object_type, result, details FROM audit_event "
        "WHERE action = 'imports.llm_draft' AND object_id = %s",
        (job["job_id"],),
    )
    assert len(rows) == 1, rows
    actor, object_type, result, details = rows[0]
    assert str(actor) == str(env["users"]["modeler"]) and object_type == "import_draft"
    assert result == "failed"
    assert details == {"llm_model": "m:1", "error": code, "input_chars": len(TEXT)}
    # the input text is stored nowhere in the audit log, neither in this record nor in any other
    assert TEXT not in json.dumps(details, ensure_ascii=False)
    everything = _sql(env, "SELECT details::text FROM audit_event")
    assert not [row for row in everything if TEXT in row[0]]
