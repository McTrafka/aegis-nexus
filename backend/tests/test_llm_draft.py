"""Tests for the experimental LLM draft (text -> import batch). No real model is used."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import threading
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

    def fake_generate(text, **kwargs):
        return generate_draft(text, chat=lambda *a: json.dumps(GOOD_RAW), **kwargs)

    monkeypatch.setattr("aegis_nexus.routers.llm_draft.generate_draft", fake_generate)
    monkeypatch.setattr(
        "aegis_nexus.routers.llm_draft._audit",
        lambda user, request, *, result, details: audit.append({"result": result, "details": details}),
    )
    state = {"role": Role.MODELER}
    app.dependency_overrides[current_user_from_request] = lambda: _user(state["role"])
    client = TestClient(app, base_url="https://testserver")
    client.cookies.set(settings.csrf_cookie_name, CSRF)
    yield client, audit, state, settings
    app.dependency_overrides.clear()


def test_endpoint_returns_a_labelled_draft_and_audits_without_the_text(api) -> None:
    client, audit, _, _ = api
    response = client.post(URL, json=BODY, headers={"X-CSRF-Token": CSRF})
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ai_generated"] is True
    assert body["llm_model"] == "m:1"
    assert body["validation"]["status"] == "valid"
    assert body["draft"]["schema_version"] == "1.0"
    assert body["defaults_applied"]
    assert audit[0]["result"] == "success"
    assert BODY["text"] not in json.dumps(audit)
    assert audit[0]["details"]["input_sha256"] == body["input_sha256"]


def test_endpoint_does_not_write_anything_but_the_audit_event(api, monkeypatch) -> None:
    client, _, _, _ = api

    def no_database():
        raise AssertionError("the draft endpoint must not touch the database")

    monkeypatch.setattr("aegis_nexus.routers.llm_draft.get_engine", no_database)
    assert client.post(URL, json=BODY, headers={"X-CSRF-Token": CSRF}).status_code == 200


def test_endpoint_requires_csrf_and_import_upload_permission(api) -> None:
    client, _, state, _ = api
    assert client.post(URL, json=BODY).status_code == 403
    state["role"] = Role.VIEWER
    assert client.post(URL, json=BODY, headers={"X-CSRF-Token": CSRF}).status_code == 403
    state["role"] = Role.ANALYST
    assert client.post(URL, json=BODY, headers={"X-CSRF-Token": CSRF}).status_code == 403
    state["role"] = Role.ADMIN
    assert client.post(URL, json=BODY, headers={"X-CSRF-Token": CSRF}).status_code == 200


def test_endpoint_is_disabled_by_default(api, monkeypatch) -> None:
    client, _, _, _ = api
    monkeypatch.setattr("aegis_nexus.routers.llm_draft.get_settings", lambda: Settings())
    response = client.post(URL, json=BODY, headers={"X-CSRF-Token": CSRF})
    assert response.status_code == 503
    assert response.json()["code"] == "llm_draft.disabled"
    assert Settings().llm_draft_enabled is False


def test_endpoint_reports_busy_and_model_failure(api, monkeypatch) -> None:
    client, audit, _, _ = api
    from aegis_nexus.routers import llm_draft as router_module

    router_module._SLOT.acquire()
    try:
        busy = client.post(URL, json=BODY, headers={"X-CSRF-Token": CSRF})
        assert busy.status_code == 429
    finally:
        router_module._SLOT.release()

    def down(text, **kwargs):
        raise LlmDraftError(status=503, code="llm_draft.unavailable", title="t", detail="d")

    monkeypatch.setattr("aegis_nexus.routers.llm_draft.generate_draft", down)
    response = client.post(URL, json=BODY, headers={"X-CSRF-Token": CSRF})
    assert response.status_code == 503
    assert response.json()["code"] == "llm_draft.unavailable"
    assert audit[-1]["result"] == "failure"
    assert audit[-1]["details"]["error"] == "llm_draft.unavailable"


def test_endpoint_is_not_part_of_the_frozen_openapi_contract() -> None:
    assert "/api/v1/imports/llm-draft" not in app.openapi()["paths"]
