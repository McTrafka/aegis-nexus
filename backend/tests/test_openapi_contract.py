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


def test_v14_profiling_contract_is_additive_and_privacy_safe() -> None:
    current = app.openapi()
    paths = current["paths"]
    profiles = paths["/api/v1/ml/external-datasets/uploads/{asset_id}/profiles"]
    assert set(profiles) >= {"post", "get"}
    assert profiles["post"]["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ExternalDatasetProfileCreate"
    }
    assert profiles["post"]["responses"]["201"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ExternalDatasetVersionRead"
    }
    assert "get" in paths["/api/v1/ml/external-datasets/versions/{version_id}"]

    schemas = current["components"]["schemas"]
    create = schemas["ExternalDatasetProfileCreate"]
    assert create["additionalProperties"] is False
    assert set(create["properties"]) == {"name"}

    version = schemas["ExternalDatasetVersionRead"]["properties"]
    assert version["training_eligible"] == {
        "type": "boolean",
        "const": False,
        "title": "Training Eligible",
    }
    assert set(version["status"]["enum"]) == {"profiled", "review_required", "failed"}
    for name in ("ExternalDatasetFindingRead", "ExternalDatasetColumnRead", "ExternalDatasetVersionRead"):
        properties = schemas[name]["properties"]
        assert "value_fingerprint" not in properties
        assert "raw_value" not in properties
        assert "summary" not in properties
