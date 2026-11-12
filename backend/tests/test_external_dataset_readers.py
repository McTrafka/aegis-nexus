import json
from pathlib import Path

import pytest

from aegis_nexus.external_dataset_readers import MAX_LINE_CHARACTERS, records_for_asset
from aegis_nexus.external_dataset_validation import DatasetValidationError


def write(path: Path, content: str) -> Path:
    path.write_text(content, encoding="utf-8")
    return path


def write_bytes(path: Path, content: bytes) -> Path:
    path.write_bytes(content)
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


def error_for(path: Path, asset_format: str) -> DatasetValidationError:
    with pytest.raises(DatasetValidationError) as error:
        list(records_for_asset(path, asset_format))
    return error.value


def test_csv_reader_rejects_narrower_rows(tmp_path: Path) -> None:
    path = write(tmp_path / "dataset.csv", "feature,target\n1\n")
    assert error_for(path, "csv").code == "schema.row_too_narrow"


def test_csv_reader_keeps_quoted_newlines_and_skips_blank_lines(tmp_path: Path) -> None:
    # Bytes make the physical LF line ending explicit on every OS.
    path = write_bytes(tmp_path / "dataset.csv", b'\xef\xbb\xbfnote,score\n"two\nlines",1\n\n"x",2\n')
    assert list(records_for_asset(path, "csv")) == [
        {"note": "two\nlines", "score": "1"},
        {"note": "x", "score": "2"},
    ]


def test_csv_reader_accepts_utf8_bom_without_prefixing_first_header(tmp_path: Path) -> None:
    path = write_bytes(tmp_path / "dataset-bom.csv", b"\xef\xbb\xbffeature,target\n1,2\n")
    assert list(records_for_asset(path, "csv")) == [{"feature": "1", "target": "2"}]


def test_csv_reader_accepts_cyrillic_and_both_record_line_endings(tmp_path: Path) -> None:
    expected = [{"система": "платёж", "оценка": "0.75"}]
    for suffix, ending in (("lf", b"\n"), ("crlf", b"\r\n")):
        path = write_bytes(
            tmp_path / f"dataset-{suffix}.csv",
            "система,оценка".encode("utf-8") + ending
            + "платёж,0.75".encode("utf-8") + ending,
        )
        assert list(records_for_asset(path, "csv")) == expected


def test_csv_reader_preserves_quoted_crlf_without_hidden_normalization(tmp_path: Path) -> None:
    path = write_bytes(tmp_path / "dataset-crlf.csv", b'note,score\r\n"two\r\nlines",1\r\n')
    assert list(records_for_asset(path, "csv")) == [{"note": "two\r\nlines", "score": "1"}]


def test_csv_reader_rejects_missing_header(tmp_path: Path) -> None:
    assert error_for(write_bytes(tmp_path / "no-header.csv", b"\r\n"), "csv").code == "schema.columns_missing"


def test_csv_reader_does_not_guess_non_comma_delimiters(tmp_path: Path) -> None:
    """A generic one-column CSV is valid; delimiter policy needs a schema contract."""
    path = write_bytes(tmp_path / "semicolon.csv", b"feature;target\n1;2\n")
    assert list(records_for_asset(path, "csv")) == [{"feature;target": "1;2"}]


def test_csv_reader_rejects_fields_above_csv_parser_limit_without_echoing_content(tmp_path: Path) -> None:
    import csv

    marker = "SECRET-LARGE-FIELD"
    path = write(
        tmp_path / "too-wide.csv",
        "feature\n" + marker + "x" * csv.field_size_limit() + "\n",
    )
    error = error_for(path, "csv")
    assert error.code == "schema.csv_invalid"
    assert marker not in error.detail


def test_csv_parser_errors_do_not_echo_values(tmp_path: Path) -> None:
    path = write(tmp_path / "dataset.csv", 'a\n"unterminated SECRET-VALUE-42\n')
    error = error_for(path, "csv")
    assert error.code == "schema.csv_invalid"
    assert "SECRET-VALUE-42" not in error.detail


@pytest.mark.parametrize(
    ("asset_format", "name", "content"),
    [
        ("csv", "dataset.csv", "a\n" + "x" * (MAX_LINE_CHARACTERS + 10) + "\n"),
        ("ndjson", "dataset.ndjson", '{"a":"' + "x" * (MAX_LINE_CHARACTERS + 10) + '"}\n'),
    ],
)
def test_line_length_is_bounded(tmp_path: Path, asset_format: str, name: str, content: str) -> None:
    path = write(tmp_path / name, content)
    error = error_for(path, asset_format)
    assert error.code == "schema.line_too_long"
    assert "xxxx" not in error.detail


@pytest.mark.parametrize("asset_format", ["json", "ndjson"])
@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_non_standard_json_constants_are_rejected(
    tmp_path: Path, asset_format: str, constant: str
) -> None:
    body = f'{{"a": {constant}}}'
    path = write(tmp_path / f"dataset.{asset_format}", f"[{body}]" if asset_format == "json" else body + "\n")
    assert error_for(path, asset_format).code == "schema.json_invalid"


@pytest.mark.parametrize("asset_format", ["json", "ndjson"])
def test_duplicate_json_keys_are_rejected_without_values(tmp_path: Path, asset_format: str) -> None:
    body = '{"a": 1, "a": "HIDDEN-SECRET"}'
    path = write(tmp_path / f"dataset.{asset_format}", f"[{body}]" if asset_format == "json" else body + "\n")
    error = error_for(path, asset_format)
    assert error.code == "schema.duplicate_key"
    assert "HIDDEN-SECRET" not in error.detail


@pytest.mark.parametrize("asset_format", ["json", "ndjson"])
def test_deep_nesting_is_a_validation_error(tmp_path: Path, asset_format: str) -> None:
    body = "[" * 100_000 + "]" * 100_000
    path = write(tmp_path / f"dataset.{asset_format}", body + "\n")
    assert error_for(path, asset_format).code == "schema.json_too_deep"


@pytest.mark.parametrize("asset_format", ["csv", "json", "ndjson"])
def test_invalid_utf8_is_rejected(tmp_path: Path, asset_format: str) -> None:
    path = tmp_path / f"dataset.{asset_format}"
    path.write_bytes(b'{"a": "\xff\xfe"}\n' if asset_format != "csv" else b"a\n\xff\xfe\n")
    assert error_for(path, asset_format).code == "schema.encoding_invalid"


def test_json_size_limit_is_enforced_before_parsing(tmp_path: Path, monkeypatch) -> None:
    from aegis_nexus import external_dataset_readers

    monkeypatch.setattr(external_dataset_readers, "MAX_JSON_PROFILE_BYTES", 16)
    path = write(tmp_path / "dataset.json", json.dumps([{"feature": "x" * 32}]))
    assert error_for(path, "json").code == "profile.json_size_limit"
