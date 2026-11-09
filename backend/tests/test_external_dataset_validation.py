import pytest

from aegis_nexus.external_dataset_validation import (
    DatasetValidationError,
    profile_records,
)


def test_profile_reports_types_missing_values_and_duplicates() -> None:
    profile = profile_records(
        [
            {"feature": 1, "target": 2.5, "note": None},
            {"feature": 2, "target": 3, "note": "ok"},
            {"feature": 2, "target": 3, "note": "ok"},
        ]
    )
    assert profile["row_count"] == 3
    assert profile["column_count"] == 3
    assert profile["missing_cell_count"] == 1
    assert profile["duplicate_row_count"] == 1
    columns = {item["name"]: item for item in profile["columns"]}
    assert columns["feature"]["inferred_type"] == "integer"
    assert columns["target"]["inferred_type"] == "number"
    assert columns["note"]["nullable"] is True
    assert len(profile["checksum"]) == 64
    assert any(item["finding_type"] == "duplicate" for item in profile["findings"])


def test_personal_and_secret_values_are_fingerprinted_not_returned() -> None:
    email = "employee@example.kz"
    password = "password=Correct-Horse-Battery"
    rows = [{"contact": email, "configuration": password}]
    profile = profile_records(rows)
    findings = profile["findings"]
    assert {"personal_data", "secret"} <= {item["finding_type"] for item in findings}
    serialized = str(profile)
    assert email not in serialized
    assert password not in serialized
    # Without a server-side key no fingerprint is produced at all.
    assert all(item["value_fingerprint"] is None for item in findings)

    keyed = profile_records(rows, fingerprint_key=b"k" * 32)
    detected = [item for item in keyed["findings"] if item["code"] in {"pii.email", "secret.password_assignment"}]
    assert len(detected) == 2
    assert all(len(item["value_fingerprint"]) == 64 for item in detected)
    assert keyed["checksum"] == profile["checksum"]  # reproducible across keys


def test_sensitive_column_name_is_detected_without_exposing_value() -> None:
    profile = profile_records([{"iin": "not-a-real-identifier", "risk": 1}])
    finding = next(
        item for item in profile["findings"]
        if item["finding_type"] == "personal_data"
    )
    assert finding["column_name"] == "iin"
    assert finding["occurrence_count"] == 1
    assert "not-a-real-identifier" not in str(profile)


def test_inconsistent_columns_are_rejected() -> None:
    with pytest.raises(DatasetValidationError) as error:
        profile_records([{"a": 1}, {"a": 2, "b": 3}])
    assert error.value.code == "schema.inconsistent_columns"


def test_row_limit_is_enforced() -> None:
    with pytest.raises(DatasetValidationError) as error:
        profile_records([{"a": 1}, {"a": 2}], max_rows=1)
    assert error.value.code == "profile.row_limit_exceeded"


def test_empty_dataset_is_rejected() -> None:
    with pytest.raises(DatasetValidationError) as error:
        profile_records([])
    assert error.value.code == "schema.dataset_empty"
