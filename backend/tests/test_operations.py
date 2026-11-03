from fastapi.testclient import TestClient

from aegis_nexus.main import app


client = TestClient(app, base_url="https://testserver")


def test_live() -> None:
    response = client.get("/api/v1/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-correlation-id"]


def test_version() -> None:
    response = client.get("/api/v1/version")
    assert response.status_code == 200
    body = response.json()
    assert body["name"] == "AEGIS NEXUS API"
    assert body["version"] == "0.9.0-working"
    assert body["document_status"] == "IN REVIEW"


def test_auth_me_requires_session() -> None:
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401
    assert response.headers["content-type"].startswith("application/problem+json")
    assert response.json()["code"] == "auth.required"


def test_infrastructure_contract_is_registered() -> None:
    document = app.openapi()
    paths = document["paths"]
    assert "/api/v1/models" in paths
    assert set(paths["/api/v1/models"]) >= {"get", "post"}
    assert "/api/v1/models/{model_id}/publish" in paths
    assert "/api/v1/models/{model_id}/validate" in paths
    assert "/api/v1/models/{model_id}/submit" in paths
    assert "/api/v1/models/{model_id}/archive" in paths
    assert "/api/v1/models/{model_id}/versions" in paths
    assert "/api/v1/models/{model_id}/components" in paths
    assert "/api/v1/models/{model_id}/dependencies" in paths

    publish_parameters = paths["/api/v1/models/{model_id}/publish"]["post"]["parameters"]
    assert any(
        item["name"] == "If-Match" and item["in"] == "header"
        for item in publish_parameters
    )


def test_import_contract_is_registered() -> None:
    paths = app.openapi()["paths"]
    assert set(paths["/api/v1/imports"]) >= {"post"}
    assert set(paths["/api/v1/imports/{import_id}/validate"]) >= {"post"}
    assert set(paths["/api/v1/imports/{import_id}/preview"]) >= {"get"}
    assert set(paths["/api/v1/imports/{import_id}/commit"]) >= {"post"}


def test_simulation_contract_is_registered() -> None:
    paths = app.openapi()["paths"]
    assert "/api/v1/simulation-capabilities" in paths
    assert set(paths["/api/v1/scenarios"]) >= {"post"}
    assert set(paths["/api/v1/parameter-sets"]) >= {"post"}
    assert set(paths["/api/v1/simulation-runs"]) >= {"post"}
    assert set(paths["/api/v1/simulation-runs/{run_id}"]) >= {"get"}
    assert set(paths["/api/v1/simulation-runs/{run_id}/result"]) >= {"get"}
    assert set(paths["/api/v1/simulation-runs/{run_id}/cascade-trace"]) >= {"get"}
    assert set(paths["/api/v1/protective-controls"]) >= {"post"}
    assert set(paths["/api/v1/control-sets"]) >= {"post"}
    assert set(paths["/api/v1/simulation-comparisons"]) >= {"post"}

    run_parameters = paths["/api/v1/simulation-runs"]["post"]["parameters"]
    assert any(
        item["name"] == "Idempotency-Key" and item["required"]
        for item in run_parameters
    )


def test_import_request_size_is_rejected_before_multipart_parsing() -> None:
    response = client.post(
        "/api/v1/imports",
        content=b"",
        headers={"Content-Length": str(28 * 1024 * 1024)},
    )
    assert response.status_code == 413
    assert response.json()["code"] == "import.too_large"

