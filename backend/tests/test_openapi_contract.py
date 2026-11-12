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


def test_v14_runtime_snapshot_matches_application() -> None:
    snapshot = Path(aegis_nexus.__file__).with_name("openapi-v1.4.json")
    expected = json.loads(snapshot.read_text(encoding="utf-8"))
    assert expected == app.openapi()
    assert expected["info"]["version"] == "0.14.1-working"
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


def test_v14_validation_job_contract_is_privacy_safe() -> None:
    current = app.openapi()
    paths = current["paths"]
    jobs = paths["/api/v1/ml/external-datasets/uploads/{asset_id}/validation-jobs"]
    assert set(jobs) >= {"post", "get"}
    create = jobs["post"]
    assert create["requestBody"]["content"]["application/json"]["schema"] == {
        "$ref": "#/components/schemas/ExternalDatasetValidationJobCreate"
    }
    assert {"200", "202"} <= set(create["responses"])
    assert "get" in paths["/api/v1/ml/external-datasets/validation-jobs/{job_id}"]
    assert "get" in paths["/api/v1/ml/external-datasets/versions/{version_id}"]
    # Profiling only through validation jobs; the direct V14.3.2 draft endpoint is gone.
    assert set(paths["/api/v1/ml/external-datasets/uploads/{asset_id}/profiles"]) == {"get"}

    schemas = current["components"]["schemas"]
    body = schemas["ExternalDatasetValidationJobCreate"]
    assert body["additionalProperties"] is False
    assert set(body["properties"]) == {"dataset_name", "target_column"}
    assert body["required"] == ["dataset_name"]
    for name in (
        "ExternalDatasetValidationJobRead",
        "ExternalDatasetValidationJobDetail",
    ):
        assert schemas[name]["properties"]["training_eligible"]["const"] is False
    assert schemas["ExternalDatasetVersionRead"]["properties"]["training_eligible"]["type"] == "boolean"
    for name in (
        "ExternalDatasetFindingRead",
        "ExternalDatasetColumnRead",
        "ExternalDatasetVersionRead",
        "ExternalDatasetValidationJobDetail",
    ):
        properties = schemas[name]["properties"]
        assert "value_fingerprint" not in properties
        assert "raw_value" not in properties
        assert "summary" not in properties
    assert {"approved", "rejected"} <= set(
        schemas["ExternalDatasetAssetRead"]["properties"]["status"]["enum"]
    )


def test_v14_4_governance_contract() -> None:
    current = app.openapi()
    paths = current["paths"]
    prefix = "/api/v1/ml/external-datasets"
    assert "post" in paths[f"{prefix}/versions/{{version_id}}/findings/{{finding_id}}/resolution"]
    assert {"post", "get"} <= set(paths[f"{prefix}/versions/{{version_id}}/provenance"])
    assert "get" in paths[f"{prefix}/detector-rules"]
    schemas = current["components"]["schemas"]
    resolution = schemas["ExternalDatasetFindingResolutionCreate"]
    assert set(resolution["properties"]) == {"decision", "rationale"}
    assert resolution["properties"]["decision"]["enum"] == ["accepted", "false_positive"]
    provenance = schemas["ExternalDatasetProvenanceCreate"]
    assert provenance["additionalProperties"] is False
    assert "recorded_by" not in provenance["properties"]
    finding = schemas["ExternalDatasetFindingRead"]["properties"]
    assert {"code", "blocking", "acceptable", "resolution"} <= set(finding)
    assert "value_fingerprint" not in finding
    version = schemas["ExternalDatasetVersionRead"]["properties"]
    assert {"policy", "report_format", "detector_ruleset", "target_column"} <= set(version)


def test_v14_5_approval_contract() -> None:
    current = app.openapi()
    paths = current["paths"]
    prefix = "/api/v1/ml/external-datasets"
    assert "get" in paths[f"{prefix}/uploads"]
    assert "post" in paths[f"{prefix}/versions/{{version_id}}/review-submission"]
    assert "get" in paths[f"{prefix}/versions/{{version_id}}/review-history"]
    assert "post" in paths[f"{prefix}/versions/{{version_id}}/review-decisions"]
    schemas = current["components"]["schemas"]
    decision = schemas["ExternalDatasetReviewDecisionCreate"]
    assert decision["additionalProperties"] is False
    assert decision["properties"]["decision"]["enum"] == ["approved", "rejected"]
    history = schemas["ExternalDatasetReviewHistoryRead"]
    assert "rationale" not in str(history)

