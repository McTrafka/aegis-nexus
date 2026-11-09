import json
from pathlib import Path

import pytest

from aegis_nexus.external_dataset_readers import records_for_asset
from aegis_nexus.external_dataset_validation import DatasetValidationError


def write(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def test_csv_reader_preserves_named_records(tmp_path: Path) -> None:
    path = write(tmp_path / "dataset.csv", "feature,target\n1,2\n3,4\n")
    assert list(records_for_asset(path, "csv")) == [
        {"feature": "1", "target": "2"},
        {"feature": "3", "target": "4"},
    ]


def test_csv_reader_rejects_duplicate_headers(tmp_path: Path) -> None:
    path = write(tmp_path / "dataset.csv", "feature,feature\n1,2\n")
    with pytest.raises(DatasetValidationError) as error:
        list(records_for_asset(path, "csv"))
    assert error.value.code == "schema.duplicate_column"


def test_csv_reader_rejects_wider_rows(tmp_path: Path) -> None:
    path = write(tmp_path / "dataset.csv", "feature,target\n1,2,3\n")
    with pytest.raises(DatasetValidationError) as error:
        list(records_for_asset(path, "csv"))
    assert error.value.code == "schema.row_too_wide"


def test_json_array_reader_requires_objects(tmp_path: Path) -> None:
    path = write(
        tmp_path / "dataset.json",
        json.dumps([{"feature": 1}, {"feature": 2}]),
    )
    assert list(records_for_asset(path, "json")) == [
        {"feature": 1},
        {"feature": 2},
    ]

    path.write_text("[1, 2]", encoding="utf-8")
    with pytest.raises(DatasetValidationError) as error:
        list(records_for_asset(path, "json"))
    assert error.value.code == "schema.record_invalid"


def test_ndjson_reader_reports_invalid_line_without_raw_content(tmp_path: Path) -> None:
    path = write(
        tmp_path / "dataset.ndjson",
        '{"feature": 1}\nnot-a-secret-but-invalid\n',
    )
    with pytest.raises(DatasetValidationError) as error:
        list(records_for_asset(path, "ndjson"))
    assert error.value.code == "schema.json_invalid"
    assert "not-a-secret-but-invalid" not in error.value.detail


def test_unimplemented_binary_profiler_is_explicit(tmp_path: Path) -> None:
    path = tmp_path / "dataset.parquet"
    path.write_bytes(b"PAR1PAR1")
    with pytest.raises(DatasetValidationError) as error:
        records_for_asset(path, "parquet")
    assert error.value.code == "profile.format_not_ready"
