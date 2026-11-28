"""Tests for the experimental LLM draft (text -> import batch). No real model is used."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
import time
from uuid import uuid4

from fastapi.testclient import TestClient
import pytest

from aegis_nexus import llm_draft
from aegis_nexus.auth import AuthenticatedUser, current_user_from_request
from aegis_nexus.llm_draft import (
    LlmDraftError,
    assert_local_endpoint,
    build_draft,
    generate_draft,
    normalize_name,
    validate_draft,
)
from aegis_nexus.llm_draft_jobs import QUEUE
from aegis_nexus.main import app
from aegis_nexus.permissions import Role
from aegis_nexus.security import hash_token
from aegis_nexus.settings import Settings


GOOD_RAW = {
    "components": [
        {"name": "Платёжный шлюз", "type": "gateway", "criticality": "critical"},
        {"name": "Процессинг", "type": "application", "criticality": "critical"},
        {"name": "Антифрод", "type": "security", "criticality": "high"},
        {"name": "БД процессинга", "type": "database", "criticality": "critical"},
    ],
    "dependencies": [
        {"provider": "Процессинг", "dependent": "Платёжный шлюз", "type": "hard"},
        {"provider": "Антифрод", "dependent": "Процессинг", "type": "soft"},
        {"provider": "БД процессинга", "dependent": "Процессинг", "type": "data"},
    ],
    "services": [
        {
            "name": "Приём платежей",
            "criticality": "critical",
            "rto_minutes": 30,
            "rpo_minutes": None,
            "component_names": ["Платёжный шлюз", "Процессинг", "Неизвестный узел"],
        }
    ],
}


# ------------------------------------------------------------------ endpoint guard


@pytest.mark.parametrize(
    "url",
    [
        "http://localhost:11434",
        "http://127.0.0.1:11434",
        "http://10.1.2.3:11434",
        "http://192.168.1.192:11434",
        "http://ollama:11434",
        "http://host.docker.internal:11434",
        "https://llm.bank.lan",
    ],
)
def test_local_endpoints_are_accepted(url: str) -> None:
    assert assert_local_endpoint(url + "/") == url


@pytest.mark.parametrize(
    "url",
    [
        "https://api.openai.com",
        "http://8.8.8.8:11434",
        "https://example.com",
        "ftp://ollama:11434",
        "http://user:pass@ollama:11434",
        "not-a-url",
    ],
)
def test_external_endpoints_are_refused(url: str) -> None:
    with pytest.raises(LlmDraftError) as caught:
        assert_local_endpoint(url)
    assert caught.value.status == 503


# ------------------------------------------------------------------ normalisation


def test_good_model_output_becomes_a_valid_import_draft() -> None:
    draft, warnings, defaults = build_draft(GOOD_RAW, draft_name="Тест", llm_model="m:1")
    keys = {item["external_key"] for item in draft["components"]}
    assert keys == {"platezhnyy-shlyuz", "protsessing", "antifrod", "bd-protsessinga"}
    assert len(draft["components"]) == 4
    # direction: provider = needed component, dependent = component that needs it
    first = draft["dependencies"][0]
    assert first["dependent_id"] == "platezhnyy-shlyuz"
    assert first["provider_id"] == "protsessing"
    assert first["weight"] == 0.9 and first["propagation_probability"] == 0.5
    # the unknown component of the service is skipped and reported
    assert any("Неизвестный узел" in item for item in warnings)
    assert len(draft["service_components"]) == 2
    assert draft["business_services"][0]["rto_target_minutes"] == 30
    assert draft["business_services"][0]["rpo_target_minutes"] is None
    assert defaults, "defaults must be reported to the reviewer"
    assert validate_draft(draft)["status"] == "valid"


def test_every_entity_has_unverified_derived_provenance() -> None:
    draft, _, _ = build_draft(GOOD_RAW, draft_name="Тест", llm_model="m:1")
    expected = len(draft["components"]) + len(draft["business_services"]) + len(draft["dependencies"])
    assert len(draft["provenance"]) == expected
    for item in draft["provenance"]:
        assert item["source_type"] == "derived"
        assert item["verification_status"] == "unverified"
        assert item["confidence"] == 0
        assert item["verified_by_role"] is None
        assert item["source_ref"].startswith("llm:m:1")


def test_hallucinated_and_malformed_items_are_dropped_not_invented() -> None:
    raw = {
        "components": [
            {"name": "A", "type": "x", "criticality": "ultra"},
            {"name": "a", "type": "x", "criticality": "low"},  # duplicate (case)
            {"name": "  ", "type": "x", "criticality": "low"},
            "garbage",
            {"name": "B", "type": "", "criticality": "low"},
        ],
        "dependencies": [
            {"provider": "A", "dependent": "A", "type": "hard"},  # self loop
            {"provider": "A", "dependent": "Z", "type": "hard"},  # unknown component
            {"provider": "A", "dependent": "B", "type": "weird"},  # invalid type -> hard
            {"provider": "A", "dependent": "B", "type": "hard"},  # duplicate after fix
            "garbage",
        ],
        "services": [{"name": "S", "criticality": "low", "rto_minutes": -5, "rpo_minutes": True, "component_names": []}],
    }
    draft, warnings, _ = build_draft(raw, draft_name="x", llm_model="m")
    assert [c["name"] for c in draft["components"]] == ["A", "B"]
    assert draft["components"][0]["criticality"] == "medium"
    assert draft["components"][1]["component_type"] == "other"
    assert len(draft["dependencies"]) == 1
    assert draft["dependencies"][0]["dependency_type"] == "hard"
    assert draft["business_services"][0]["rto_target_minutes"] is None
    assert draft["business_services"][0]["rpo_target_minutes"] is None
    assert warnings
    assert validate_draft(draft)["status"] == "valid"


def test_cycle_in_model_output_is_reported_as_invalid_not_hidden() -> None:
    raw = {
        "components": [
            {"name": "A", "type": "x", "criticality": "low"},
            {"name": "B", "type": "x", "criticality": "low"},
        ],
        "dependencies": [
            {"provider": "A", "dependent": "B", "type": "hard"},
            {"provider": "B", "dependent": "A", "type": "hard"},
        ],
        "services": [],
    }
    draft, _, _ = build_draft(raw, draft_name="x", llm_model="m")
    report = validate_draft(draft)
    assert report["status"] == "invalid"
    assert any(issue["code"].startswith("graph.") for issue in report["issues"])


def test_non_object_output_is_rejected() -> None:
    with pytest.raises(LlmDraftError) as caught:
        build_draft([1, 2], draft_name="x", llm_model="m")
    assert caught.value.status == 502


def test_normalize_name_is_case_quote_and_yo_insensitive() -> None:
    assert normalize_name("«Платёжный  шлюз»") == normalize_name("платежный шлюз")


# ------------------------------------------------------------------ generate_draft


def _kwargs(**override):
    base = dict(
        base_url="http://ollama:11434",
        llm_model="m:1",
        timeout_seconds=5,
        max_input_chars=1000,
    )
    base.update(override)
    return base


def test_generate_draft_with_fake_model_never_touches_network() -> None:
    seen: dict[str, object] = {}

    def fake_chat(base_url: str, model: str, text: str, timeout: int) -> str:
        seen.update(base_url=base_url, model=model, text=text, timeout=timeout)
        return json.dumps(GOOD_RAW)

    result = generate_draft("Шлюз зависит от процессинга, процессинг от БД.", chat=fake_chat, **_kwargs())
    assert seen["base_url"] == "http://ollama:11434"
    assert result.validation["status"] == "valid"
    assert result.counts["components"] == 4
    assert len(result.input_sha256) == 64


def test_generate_draft_refuses_external_endpoint_before_calling_the_model() -> None:
    def boom(*args: object) -> str:
        raise AssertionError("model must not be called")

    with pytest.raises(LlmDraftError) as caught:
        generate_draft("x" * 30, chat=boom, **_kwargs(base_url="https://api.openai.com"))
    assert caught.value.code == "llm_draft.external_endpoint_refused"


def test_generate_draft_input_limits_and_bad_json() -> None:
    with pytest.raises(LlmDraftError) as short:
        generate_draft("мало", chat=lambda *a: "{}", **_kwargs())
    assert short.value.code == "llm_draft.text_too_short"
    with pytest.raises(LlmDraftError) as long:
        generate_draft("я" * 1001, chat=lambda *a: "{}", **_kwargs())
    assert long.value.code == "llm_draft.text_too_long"
    with pytest.raises(LlmDraftError) as bad:
        generate_draft("я" * 30, chat=lambda *a: "not json", **_kwargs())
    assert bad.value.status == 502


# ------------------------------------------------------------------ ollama client


class _Handler(BaseHTTPRequestHandler):
    captured: dict[str, object] = {}
    status = 200
    reply: dict[str, object] = {"message": {"content": json.dumps(GOOD_RAW)}}

    def do_POST(self) -> None:  # noqa: N802
        length = int(self.headers["Content-Length"])
        type(self).captured = {"path": self.path, "body": json.loads(self.rfile.read(length))}
        payload = json.dumps(type(self).reply).encode()
        self.send_response(type(self).status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def log_message(self, *args: object) -> None:
        return


@pytest.fixture
def ollama_stub():
    server = HTTPServer(("127.0.0.1", 0), _Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    _Handler.status = 200
    _Handler.reply = {"message": {"content": json.dumps(GOOD_RAW)}}
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def test_ollama_request_is_deterministic_and_schema_constrained(ollama_stub, monkeypatch) -> None:
    # A proxy in the environment must not be used for the internal model server.
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    content = llm_draft.ollama_chat(ollama_stub, "m:1", "текст про шлюз", 5)
    assert json.loads(content)["components"]
    body = _Handler.captured["body"]
    assert _Handler.captured["path"] == "/api/chat"
    assert body["stream"] is False
    assert body["options"]["temperature"] == 0
    assert body["options"]["seed"] == llm_draft.SEED
    assert body["format"] == llm_draft.OUTPUT_SCHEMA
    assert body["messages"][0]["content"] == llm_draft.SYSTEM_PROMPT
    assert body["messages"][1] == {"role": "user", "content": "текст про шлюз"}


def test_ollama_missing_model_and_unreachable_server(ollama_stub) -> None:
    _Handler.status = 404
    with pytest.raises(LlmDraftError) as missing:
        llm_draft.ollama_chat(ollama_stub, "m:1", "x", 5)
    assert missing.value.code == "llm_draft.model_missing"
    with pytest.raises(LlmDraftError) as down:
        llm_draft.ollama_chat("http://127.0.0.1:9", "m:1", "x", 2)
    assert down.value.code == "llm_draft.unavailable"


# ------------------------------------------------------------------ HTTP endpoint

CSRF = "csrf-token-for-tests"
URL = "/api/v1/imports/llm-draft"
BODY = {"text": "Платёжный шлюз зависит от процессинга. Процессинг зависит от БД."}


def _user(role: Role) -> AuthenticatedUser:
    return AuthenticatedUser(
        id=uuid4(),
        organization_id=uuid4(),
        username="tester",
        roles=frozenset({role}),
        session_id=uuid4(),
        csrf_token_hash=hash_token(CSRF),
    )


@pytest.fixture
def api(monkeypatch):
    audit: list[dict] = []
    settings = Settings(llm_draft_enabled=True, llm_base_url="http://ollama:11434", llm_model="m:1")
    monkeypatch.setattr("aegis_nexus.routers.llm_draft.get_settings", lambda: settings)
    monkeypatch.setattr("aegis_nexus.authorization.audit_permission_denied", lambda **kw: None)
    QUEUE.reset()

    def fake_generate(text, **kwargs):
        return generate_draft(text, chat=lambda *a: json.dumps(GOOD_RAW), **kwargs)

    monkeypatch.setattr("aegis_nexus.routers.llm_draft.generate_draft", fake_generate)
    monkeypatch.setattr(
        "aegis_nexus.routers.llm_draft._audit",
        lambda user, correlation_id, *, action, object_type, object_id, result, details: audit.append(
            {"action": action, "result": result, "details": details}
        ),
    )
    state = {"role": Role.MODELER, "user": _user(Role.MODELER)}

    def current():
        user = state["user"]
        return AuthenticatedUser(
            id=user.id, organization_id=user.organization_id, username=user.username,
            roles=frozenset({state["role"]}), session_id=user.session_id,
            csrf_token_hash=user.csrf_token_hash,
        )

    app.dependency_overrides[current_user_from_request] = current
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(settings.csrf_cookie_name, CSRF)
    yield client, audit, state, settings
    app.dependency_overrides.clear()
    QUEUE.reset()


HEADERS = {"X-CSRF-Token": CSRF}


def _submit(client, body=BODY):
    response = client.post(URL, json=body, headers=HEADERS)
    assert response.status_code == 202, response.text
    return response.json()["job_id"]


def _wait(client, job_id, timeout=5.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        body = client.get(f"{URL}/{job_id}").json()
        if body["status"] in {"succeeded", "failed"}:
            return body
        time.sleep(0.02)
    raise AssertionError("job did not finish")


def test_post_returns_202_and_the_job_yields_a_labelled_draft(api) -> None:
    client, audit, _, _ = api
    response = client.post(URL, json=BODY, headers=HEADERS)
    assert response.status_code == 202
    accepted = response.json()
    assert accepted["status"] == "queued"
    assert accepted["status_url"].endswith(accepted["job_id"])
    body = _wait(client, accepted["job_id"])
    assert body["status"] == "succeeded" and body["ai_generated"] is True
    result = body["result"]
    assert result["ai_generated"] is True and result["llm_model"] == "m:1"
    assert result["validation"]["status"] == "valid"
    assert result["draft"]["schema_version"] == "1.0"
    assert result["defaults_applied"]
    assert audit[0]["action"] == "imports.llm_draft" and audit[0]["result"] == "success"
    assert BODY["text"] not in json.dumps(audit)
    assert audit[0]["details"]["input_sha256"] == result["input_sha256"]


def test_job_failure_is_reported_and_audited(api, monkeypatch) -> None:
    client, audit, _, _ = api

    def down(text, **kwargs):
        raise LlmDraftError(status=503, code="llm_draft.unavailable", title="t", detail="d")

    monkeypatch.setattr("aegis_nexus.routers.llm_draft.generate_draft", down)
    body = _wait(client, _submit(client))
    assert body["status"] == "failed" and body["result"] is None
    assert body["error"]["code"] == "llm_draft.unavailable"
    assert audit[-1]["result"] == "failed" and audit[-1]["details"]["error"] == "llm_draft.unavailable"


def test_unexpected_worker_error_does_not_kill_the_worker(api, monkeypatch) -> None:
    client, _, _, _ = api

    def boom(text, **kwargs):
        raise RuntimeError("secret internals")

    monkeypatch.setattr("aegis_nexus.routers.llm_draft.generate_draft", boom)
    body = _wait(client, _submit(client))
    assert body["status"] == "failed"
    assert "secret internals" not in json.dumps(body)
    monkeypatch.setattr(
        "aegis_nexus.routers.llm_draft.generate_draft",
        lambda text, **kw: generate_draft(text, chat=lambda *a: json.dumps(GOOD_RAW), **kw),
    )
    assert _wait(client, _submit(client))["status"] == "succeeded"


def test_post_does_not_block_on_the_model(api, monkeypatch) -> None:
    client, _, _, _ = api
    gate = threading.Event()

    def slow(text, **kwargs):
        gate.wait(5)
        return generate_draft(text, chat=lambda *a: json.dumps(GOOD_RAW), **kwargs)

    monkeypatch.setattr("aegis_nexus.routers.llm_draft.generate_draft", slow)
    job_id = _submit(client)
    assert client.get(f"{URL}/{job_id}").json()["status"] in {"queued", "running"}
    gate.set()
    assert _wait(client, job_id)["status"] == "succeeded"


def test_queue_limit_returns_429(api, monkeypatch) -> None:
    client, _, _, settings = api
    gate = threading.Event()
    monkeypatch.setattr(
        "aegis_nexus.routers.llm_draft.generate_draft",
        lambda text, **kw: (gate.wait(5), generate_draft(text, chat=lambda *a: json.dumps(GOOD_RAW), **kw))[1],
    )
    ids = [_submit(client) for _ in range(settings.llm_max_active_jobs)]
    busy = client.post(URL, json=BODY, headers=HEADERS)
    assert busy.status_code == 429 and busy.json()["code"] == "llm_draft.busy"
    gate.set()
    for job_id in ids:
        _wait(client, job_id)
    assert client.post(URL, json=BODY, headers=HEADERS).status_code == 202


def test_job_is_visible_only_to_its_creator(api) -> None:
    client, _, state, _ = api
    job_id = _submit(client)
    _wait(client, job_id)
    state["user"] = _user(Role.MODELER)
    response = client.get(f"{URL}/{job_id}")
    assert response.status_code == 404 and response.json()["code"] == "llm_draft.job_not_found"
    assert client.get(f"{URL}/{uuid4()}").status_code == 404


def test_endpoints_require_csrf_and_import_upload_permission(api) -> None:
    client, _, state, _ = api
    assert client.post(URL, json=BODY).status_code == 403
    for role in (Role.VIEWER, Role.ANALYST):
        state["role"] = role
        assert client.post(URL, json=BODY, headers=HEADERS).status_code == 403
        assert client.get(f"{URL}/{uuid4()}").status_code == 403
    state["role"] = Role.ADMIN
    assert client.post(URL, json=BODY, headers=HEADERS).status_code == 202


def test_input_is_checked_before_queueing(api) -> None:
    client, _, _, _ = api
    short = client.post(URL, json={"text": "коротко"}, headers=HEADERS)
    assert short.status_code == 422 and short.json()["code"] == "llm_draft.text_length_invalid"
    long = client.post(URL, json={"text": "а" * 12001}, headers=HEADERS)
    assert long.status_code == 422


def test_external_endpoint_is_refused_before_queueing(api, monkeypatch) -> None:
    client, _, _, _ = api
    external = Settings(llm_draft_enabled=True, llm_base_url="https://api.example.com")
    monkeypatch.setattr("aegis_nexus.routers.llm_draft.get_settings", lambda: external)
    response = client.post(URL, json=BODY, headers=HEADERS)
    assert response.status_code in {400, 422, 503}
    assert response.json()["code"].startswith("llm_draft.")


def test_endpoints_are_disabled_by_default(api, monkeypatch) -> None:
    client, _, _, _ = api
    monkeypatch.setattr("aegis_nexus.routers.llm_draft.get_settings", lambda: Settings())
    for response in (client.post(URL, json=BODY, headers=HEADERS), client.get(f"{URL}/{uuid4()}")):
        assert response.status_code == 503 and response.json()["code"] == "llm_draft.disabled"
    assert Settings().llm_draft_enabled is False


class _FakeEngine:
    """Stands in for the database in the accept tests; records executed audit rows."""

    def __init__(self, import_row) -> None:
        self.import_row = import_row
        self.audits: list[dict] = []

    def begin(self):
        engine = self

        class Connection:
            def __enter__(self_inner):
                return self_inner

            def __exit__(self_inner, *args):
                return False

            def execute(self_inner, statement, params=None):
                class Result:
                    def first(_):
                        return engine.import_row

                return Result()

        return Connection()


def _patch_accept_db(monkeypatch, import_row):
    engine = _FakeEngine(import_row)
    monkeypatch.setattr("aegis_nexus.routers.llm_draft.get_engine", lambda: engine)
    monkeypatch.setattr(
        "aegis_nexus.routers.llm_draft.append_audit",
        lambda connection, **kw: engine.audits.append(kw),
    )
    return engine


ACCEPT = {
    "import_id": str(uuid4()), "components_kept": 4, "dependencies_kept": 2,
    "dependencies_removed": 1, "dependencies_reversed": 1,
}


def test_accept_audits_the_link_between_draft_and_import(api, monkeypatch) -> None:
    client, _, _, _ = api
    job_id = _submit(client)
    result = _wait(client, job_id)["result"]
    engine = _patch_accept_db(monkeypatch, ("a" * 64,))
    response = client.post(f"{URL}/{job_id}/accept", json=ACCEPT, headers=HEADERS)
    assert response.status_code == 200, response.text
    event = engine.audits[0]
    assert event["action"] == "imports.llm_draft.accept"
    assert str(event["object_id"]) == ACCEPT["import_id"]
    assert event["details"]["input_sha256"] == result["input_sha256"]
    assert event["details"]["import_content_sha256"] == "a" * 64
    assert event["details"]["ai_counts"] == result["counts"]
    assert event["details"]["reviewer_reported"]["dependencies_reversed"] == 1
    assert BODY["text"] not in json.dumps(event, default=str)


def test_accept_rejects_foreign_import_unfinished_job_and_missing_csrf(api, monkeypatch) -> None:
    client, _, _, _ = api
    job_id = _submit(client)
    _wait(client, job_id)
    _patch_accept_db(monkeypatch, None)
    missing = client.post(f"{URL}/{job_id}/accept", json=ACCEPT, headers=HEADERS)
    assert missing.status_code == 404 and missing.json()["code"] == "llm_draft.import_not_found"
    assert client.post(f"{URL}/{job_id}/accept", json=ACCEPT).status_code == 403
    assert client.post(f"{URL}/{uuid4()}/accept", json=ACCEPT, headers=HEADERS).status_code == 404
    extra = client.post(f"{URL}/{job_id}/accept", json={**ACCEPT, "x": 1}, headers=HEADERS)
    assert extra.status_code == 422


def test_endpoints_are_part_of_the_published_contract() -> None:
    paths = app.openapi()["paths"]
    assert "post" in paths["/api/v1/imports/llm-draft"]
    assert "get" in paths["/api/v1/imports/llm-draft/{job_id}"]
    assert "post" in paths["/api/v1/imports/llm-draft/{job_id}/accept"]


# ------------------------------------------------------------------ P0: audit first, one worker


def test_draft_is_withheld_when_its_audit_cannot_be_written(api, monkeypatch) -> None:
    client, _, _, _ = api

    def broken_audit(*args, **kwargs):
        raise RuntimeError("audit database down")

    monkeypatch.setattr("aegis_nexus.routers.llm_draft._audit", broken_audit)
    body = _wait(client, _submit(client))
    assert body["status"] == "failed" and body["result"] is None
    assert body["error"]["code"] == "llm_draft.audit_unavailable"
    assert "audit database down" not in json.dumps(body)


def test_audit_is_written_before_the_result_becomes_visible(api, monkeypatch) -> None:
    client, _, _, _ = api
    seen: list[str] = []
    gate = threading.Event()

    def slow_audit(user, correlation_id, **kwargs):
        seen.append("audit-start")
        gate.wait(5)
        seen.append("audit-done")

    monkeypatch.setattr("aegis_nexus.routers.llm_draft._audit", slow_audit)
    job_id = _submit(client)
    deadline = time.monotonic() + 5
    while "audit-start" not in seen and time.monotonic() < deadline:
        time.sleep(0.01)
    # The model has finished, the audit is still pending: no result may be visible yet.
    assert client.get(f"{URL}/{job_id}").json()["result"] is None
    gate.set()
    assert _wait(client, job_id)["status"] == "succeeded"


def test_failure_audit_error_does_not_hide_the_failure(api, monkeypatch) -> None:
    client, _, _, _ = api

    def down(text, **kwargs):
        raise LlmDraftError(status=503, code="llm_draft.unavailable", title="t", detail="d")

    def broken_audit(*args, **kwargs):
        raise RuntimeError("audit down")

    monkeypatch.setattr("aegis_nexus.routers.llm_draft.generate_draft", down)
    monkeypatch.setattr("aegis_nexus.routers.llm_draft._audit", broken_audit)
    body = _wait(client, _submit(client))
    assert body["error"]["code"] == "llm_draft.unavailable"


def test_second_process_cannot_take_the_single_worker_lock(tmp_path) -> None:
    import subprocess
    import sys

    from aegis_nexus.llm_draft_jobs import (
        SingleWorkerError, acquire_single_worker_lock, release_single_worker_lock,
    )

    lock = tmp_path / "sub" / "llm.lock"
    release_single_worker_lock()
    acquire_single_worker_lock(lock)
    acquire_single_worker_lock(lock)  # idempotent in the owning process
    code = (
        "import sys; from aegis_nexus.llm_draft_jobs import acquire_single_worker_lock, SingleWorkerError\n"
        "try:\n    acquire_single_worker_lock(sys.argv[1])\nexcept SingleWorkerError as e:\n"
        "    print('refused'); sys.exit(3)\nprint('acquired')"
    )
    other = subprocess.run([sys.executable, "-c", code, str(lock)], capture_output=True, text=True)
    assert other.returncode == 3 and "refused" in other.stdout, other
    release_single_worker_lock()
    again = subprocess.run([sys.executable, "-c", code, str(lock)], capture_output=True, text=True)
    assert again.returncode == 0 and "acquired" in again.stdout, again


def test_unwritable_lock_location_fails_closed(tmp_path) -> None:
    from aegis_nexus.llm_draft_jobs import SingleWorkerError, acquire_single_worker_lock, release_single_worker_lock

    release_single_worker_lock()
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(SingleWorkerError):
        acquire_single_worker_lock(blocker / "llm.lock")


def test_enabled_app_takes_the_lock_and_disabled_app_does_not(tmp_path, monkeypatch) -> None:
    from aegis_nexus import main as main_module
    from aegis_nexus.llm_draft_jobs import release_single_worker_lock

    taken: list[object] = []
    monkeypatch.setattr(main_module, "acquire_single_worker_lock", lambda path: taken.append(path))
    lock = tmp_path / "x.lock"
    monkeypatch.setattr(main_module, "get_settings", lambda: Settings(llm_draft_enabled=True, llm_lock_path=lock))
    main_module.create_app()
    assert taken == [lock]
    taken.clear()
    monkeypatch.setattr(main_module, "get_settings", lambda: Settings())
    main_module.create_app()
    assert taken == []
    release_single_worker_lock()


def test_audit_result_values_match_the_audit_event_check() -> None:
    """audit_event.result is CHECK (result IN ('success','denied','failed')); a failed
    draft written with any other value would be rejected by PostgreSQL and lost."""
    import re
    from pathlib import Path

    source = (Path(__file__).resolve().parents[1] / "src" / "aegis_nexus" / "routers" / "llm_draft.py").read_text()
    values = set(re.findall(r'\bresult="([a-z_]+)"', source))
    assert values and values <= {"success", "denied", "failed"}, values
