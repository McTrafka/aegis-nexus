"""Issue #83: the CSV records schema infrastructure-records-1.0 and its conversion (no database)."""

from __future__ import annotations

from pathlib import Path

import pytest

from aegis_nexus.infrastructure_dataset import HEADERS, RECORDS_SCHEMA, checked_package, parse_records, source_ref
from aegis_nexus.problem import ProblemException

ROOT = Path(__file__).resolve().parents[2]
SAMPLE = (ROOT / "examples" / "pilot" / "pilot_infrastructure_records.csv").read_bytes()


def _csv(*rows: str) -> bytes:
    return ("\n".join([",".join(HEADERS), *rows]) + "\n").encode("utf-8")


def test_the_synthetic_sample_is_a_valid_import_package() -> None:
    envelope, summary = checked_package(SAMPLE)
    assert RECORDS_SCHEMA == "infrastructure-records-1.0"
    assert summary == {"component": 3, "dependency": 2, "business_service": 1, "service_component": 2}
    assert {c.external_key for c in envelope.components} == {"ds-db", "ds-api", "ds-gateway"}
    assert envelope.dependencies[1].dependency_type == "hard"


@pytest.mark.parametrize(
    ("content", "fragment"),
    [
        (b"record_type,name\ncomponent,x\n", "header must be exactly"),
        (_csv("server,ds-x,Secret Box,database,critical,,,,,,,,,,,,"), "record_type must be one of"),
        (_csv("component,ds-x,,database,critical,,,,,,,,,,,,"), "component requires name"),
        (_csv("component,ds-x,Box,database,critical,,ds-y,,,,,,,,,,"), "component must leave provider_id empty"),
        (_csv("dependency,,,,,,ds-a,ds-b,data,heavy,,1,,,,,"), "weight is not a decimal number"),
        (_csv("business_service,ds-s,Svc,,critical,,,,,,,,,,,,"), "the file has no component record"),
        (_csv("component,ds-a,A,app,critical,,,,,,,,,,,,", "dependency,,,,,,ds-a,ds-missing,data,0.5,,1,,,,,"),
         "the import validator reports"),
        ("record_type".encode("utf-16"), "UTF-8"),
    ],
)
def test_schema_violations_are_refused_without_echoing_values(content: bytes, fragment: str) -> None:
    with pytest.raises(ProblemException) as caught:
        checked_package(content)
    assert caught.value.status == 422 and caught.value.code == "infrastructure_dataset.schema_invalid"
    assert fragment in caught.value.detail
    for value in ("Secret Box", "heavy", "ds-missing"):
        assert value not in caught.value.detail


def test_source_reference_carries_version_and_sha256() -> None:
    ref = source_ref("8f6b2c1e-0000-4000-8000-000000000001", "a" * 64)
    assert ref == "external-dataset-version:8f6b2c1e-0000-4000-8000-000000000001;sha256:" + "a" * 64
    assert len(ref) <= 500


def test_records_parse_counts() -> None:
    sections = parse_records(SAMPLE)
    assert len(sections["service_component"]) == 2 and sections["service_component"][0]["mandatory"] is True
