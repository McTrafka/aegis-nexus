import json
from pathlib import Path

import aegis_nexus
from aegis_nexus.main import app


def test_frozen_v1_paths_remain_available_in_extended_runtime() -> None:
    snapshot = Path(aegis_nexus.__file__).with_name("openapi-v1.0.json")
    expected = json.loads(snapshot.read_text(encoding="utf-8"))
    current = app.openapi()
    for path, operations in expected["paths"].items():
        assert path in current["paths"]
        for method in operations:
            if method in {"get", "post", "put", "patch", "delete"}:
                assert method in current["paths"][path]


def test_v13_runtime_snapshot_matches_application() -> None:
    snapshot = Path(aegis_nexus.__file__).with_name("openapi-v1.3.json")
    expected = json.loads(snapshot.read_text(encoding="utf-8"))
    assert expected == app.openapi()
    assert expected["info"]["version"] == "0.13.0-working"
    assert "/api/v1/risks" in expected["paths"]
    assert "/api/v1/risk-dashboard" in expected["paths"]


def test_v14_quarantine_upload_contract_is_additive() -> None:
    current = app.openapi()
    upload = current["paths"]["/api/v1/ml/external-datasets/uploads"]["post"]
    detail = current["paths"][
        "/api/v1/ml/external-datasets/uploads/{asset_id}"
    ]["get"]
    assert upload["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ExternalDatasetAssetRead"
    }
    assert upload["requestBody"]["content"]["multipart/form-data"]
    assert detail["parameters"][0]["schema"]["format"] == "uuid"
