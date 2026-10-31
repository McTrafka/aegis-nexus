from fastapi.testclient import TestClient

from aegis_nexus.main import app


client = TestClient(app)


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
    assert body["version"] == "0.2.0-working"
    assert body["document_status"] == "IN REVIEW"

