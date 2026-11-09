from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Iterator

from aegis_nexus.external_dataset_validation import DatasetValidationError


MAX_CSV_FIELD_SIZE = 1_000_000
MAX_JSON_PROFILE_BYTES = 25 * 1024 * 1024


def _object(value: Any, *, location: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DatasetValidationError(
            "schema.record_invalid",
            f"{location} must contain a JSON object",
        )
    return {str(key): item for key, item in value.items()}


def read_csv_records(path: Path) -> Iterator[dict[str, Any]]:
    previous_limit = csv.field_size_limit()
    csv.field_size_limit(MAX_CSV_FIELD_SIZE)
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.DictReader(source)
            if not reader.fieldnames:
                raise DatasetValidationError(
                    "schema.columns_missing",
                    "CSV dataset must contain a header row",
                )
            if any(name is None or not str(name).strip() for name in reader.fieldnames):
                raise DatasetValidationError(
                    "schema.column_name_invalid",
                    "CSV column names cannot be empty",
                )
            if len(set(reader.fieldnames)) != len(reader.fieldnames):
                raise DatasetValidationError(
                    "schema.duplicate_column",
                    "CSV column names must be unique",
                )
            for row_number, row in enumerate(reader, start=2):
                if None in row:
                    raise DatasetValidationError(
                        "schema.row_too_wide",
                        f"CSV row {row_number} contains more values than the header",
                    )
                yield {str(key): value for key, value in row.items()}
    except UnicodeDecodeError as exc:
        raise DatasetValidationError(
            "schema.encoding_invalid",
            "CSV dataset must use UTF-8",
        ) from exc
    except csv.Error as exc:
        raise DatasetValidationError(
            "schema.csv_invalid",
            f"CSV parsing failed: {str(exc)[:500]}",
        ) from exc
    finally:
        csv.field_size_limit(previous_limit)


def read_ndjson_records(path: Path) -> Iterator[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8-sig") as source:
            for line_number, line in enumerate(source, start=1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise DatasetValidationError(
                        "schema.json_invalid",
                        f"NDJSON line {line_number} is invalid JSON",
                    ) from exc
                yield _object(value, location=f"NDJSON line {line_number}")
    except UnicodeDecodeError as exc:
        raise DatasetValidationError(
            "schema.encoding_invalid",
            "NDJSON dataset must use UTF-8",
        ) from exc


def read_json_records(path: Path) -> Iterator[dict[str, Any]]:
    if path.stat().st_size > MAX_JSON_PROFILE_BYTES:
        raise DatasetValidationError(
            "profile.json_size_limit",
            f"JSON profiling is limited to {MAX_JSON_PROFILE_BYTES} bytes",
        )
    try:
        with path.open("r", encoding="utf-8-sig") as source:
            document = json.load(source)
    except UnicodeDecodeError as exc:
        raise DatasetValidationError(
            "schema.encoding_invalid",
            "JSON dataset must use UTF-8",
        ) from exc
    except json.JSONDecodeError as exc:
        raise DatasetValidationError(
            "schema.json_invalid",
            "Dataset is not valid JSON",
        ) from exc

    if isinstance(document, list):
        for index, value in enumerate(document):
            yield _object(value, location=f"JSON row {index}")
        return
    yield _object(document, location="JSON document")


def records_for_asset(path: Path, asset_format: str) -> Iterator[dict[str, Any]]:
    if asset_format == "csv":
        return read_csv_records(path)
    if asset_format == "json":
        return read_json_records(path)
    if asset_format == "ndjson":
        return read_ndjson_records(path)
    raise DatasetValidationError(
        "profile.format_not_ready",
        "Profiling for this quarantined format is not enabled yet",
    )
