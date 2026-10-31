import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from aegis_nexus.import_validation import (
    ImportEnvelope,
    load_csv_package,
    package_sha256,
    validate_envelope,
)


def valid_payload() -> dict:
    return {
        "schema_version": "1.0",
        "model": {"name": "Synthetic import"},
        "business_services": [
            {
                "external_key": "payments",
                "name": "Payments",
                "criticality": "critical",
                "rto_target_minutes": 30,
                "rpo_target_minutes": 5,
            }
        ],
        "components": [
            {
                "external_key": "db",
                "name": "Database",
                "component_type": "database",
                "criticality": "critical",
                "capacity": 100,
            },
            {
                "external_key": "api",
                "name": "API",
                "component_type": "application",
                "criticality": "high",
                "capacity": 100,
            },
        ],
        "dependencies": [
            {
                "provider_id": "db",
                "dependent_id": "api",
                "dependency_type": "hard",
                "weight": 0.8,
                "propagation_probability": 0.3,
                "delay_steps": 1,
            }
        ],
        "service_components": [
            {
                "service_id": "payments",
                "component_id": "api",
                "mandatory": True,
                "weight": 1.0,
                "redundancy_group_id": None,
            }
        ],
        "redundancy_groups": [],
        "provenance": [
            {
                "entity_type": "component",
                "entity_key": "db",
                "field_name": None,
                "source_type": "synthetic",
                "source_ref": "demo-v05",
                "observed_at": "2026-11-01T00:00:00Z",
                "confidence": 0.8,
                "verified_by_role": None,
                "verification_status": "unverified",
                "note": "Synthetic test value",
            }
        ],
    }


def test_valid_json_semantics() -> None:
    envelope = ImportEnvelope.model_validate(valid_payload())
    report = validate_envelope(envelope)
    assert report["status"] == "valid"
    assert report["summary"]["components"] == 2
    assert report["summary"]["errors"] == 0


def test_cycle_is_reported_with_external_keys() -> None:
    payload = valid_payload()
    payload["dependencies"].append(
        {
            "provider_id": "api",
            "dependent_id": "db",
            "dependency_type": "hard",
            "weight": 0.5,
            "propagation_probability": None,
            "delay_steps": 0,
        }
    )
    report = validate_envelope(ImportEnvelope.model_validate(payload))
    assert report["status"] == "invalid"
    cycle = next(item for item in report["issues"] if item["code"] == "graph.cycle_detected")
    assert set(cycle["node_ids"]) == {"db", "api"}
    assert cycle["cycle_path"][0] == cycle["cycle_path"][-1]


def test_missing_reference_is_invalid() -> None:
    payload = valid_payload()
    payload["dependencies"][0]["provider_id"] = "missing-db"
    report = validate_envelope(ImportEnvelope.model_validate(payload))
    assert report["status"] == "invalid"
    assert any(item["code"] == "reference.not_found" for item in report["issues"])


def write(path: Path, name: str, content: str) -> None:
    (path / name).write_text(content, encoding="utf-8")


def test_csv_batch_parses_and_hashes(tmp_path: Path) -> None:
    write(
        tmp_path,
        "manifest.json",
        json.dumps({"schema_version": "1.0", "model": {"name": "CSV model"}}),
    )
    write(
        tmp_path,
        "business_services.csv",
        "external_key,name,criticality,rto_target_minutes,rpo_target_minutes\n"
        "payments,Payments,critical,30,5\n",
    )
    write(
        tmp_path,
        "components.csv",
        "external_key,name,component_type,criticality,capacity\n"
        "db,Database,database,critical,100\n"
        "api,API,application,high,100\n",
    )
    write(
        tmp_path,
        "dependencies.csv",
        "provider_id,dependent_id,dependency_type,weight,propagation_probability,delay_steps\n"
        "db,api,hard,0.8,0.3,1\n",
    )
    envelope = load_csv_package(tmp_path)
    assert validate_envelope(envelope)["status"] == "valid"
    assert len(package_sha256(tmp_path)) == 64


def test_common_cause_field_is_not_silently_discarded() -> None:
    payload = valid_payload()
    payload["redundancy_groups"] = [
        {
            "external_key": "db-ha",
            "mode": "active_active",
            "members": ["db", "api"],
            "min_required": None,
            "failover_delay_steps": 1,
            "common_cause_group_id": "unsupported-in-infrastructure-model",
        }
    ]
    report = validate_envelope(ImportEnvelope.model_validate(payload))
    assert report["status"] == "invalid"
    assert any(item["code"] == "schema.unsupported_field" for item in report["issues"])


def test_explicit_null_model_description_is_rejected() -> None:
    payload = valid_payload()
    payload["model"]["description"] = None
    with pytest.raises(ValidationError):
        ImportEnvelope.model_validate(payload)


def test_provenance_timestamp_requires_timezone() -> None:
    payload = valid_payload()
    payload["provenance"][0]["observed_at"] = "2026-11-01T00:00:00"
    with pytest.raises(ValidationError):
        ImportEnvelope.model_validate(payload)
