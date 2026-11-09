from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Iterator, TextIO

from aegis_nexus.external_dataset_validation import DatasetValidationError


MAX_JSON_PROFILE_BYTES = 25 * 1024 * 1024
# Upper bound for one physical text line, in characters. Readers never hold a
# longer line in memory, whatever the file size.
MAX_LINE_CHARACTERS = 4 * 1024 * 1024
# CSV fields above the csv module default (131072 characters) are rejected by
# the parser itself; the limit is not raised because it is process-global.


class _DuplicateKeyError(ValueError):
    pass


def _reject_constant(name: str) -> Any:
    raise ValueError(f"non-standard JSON constant {name}")


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    document: dict[str, Any] = {}
    for key, value in pairs:
        if key in document:
            raise _DuplicateKeyError("duplicate key")
        document[key] = value
    return document


def _loads(text: str) -> Any:
    return json.loads(
        text,
        object_pairs_hook=_unique_object,
        parse_constant=_reject_constant,
    )


def _json_error(exc: BaseException, location: str) -> DatasetValidationError:
    if isinstance(exc, _DuplicateKeyError):
        return DatasetValidationError(
            "schema.duplicate_key",
            f"{location} contains a duplicate object key",
        )
    if isinstance(exc, RecursionError):
        return DatasetValidationError(
            "schema.json_too_deep",
            f"{location} is nested too deeply",
        )
    return DatasetValidationError("schema.json_invalid", f"{location} is invalid JSON")


def _bounded_lines(source: TextIO, *, label: str) -> Iterator[str]:
    line_number = 0
    while True:
        line = source.readline(MAX_LINE_CHARACTERS + 1)
        if not line:
            return
        line_number += 1
        if len(line) > MAX_LINE_CHARACTERS:
            raise DatasetValidationError(
                "schema.line_too_long",
                f"{label} line {line_number} exceeds {MAX_LINE_CHARACTERS} characters",
            )
        yield line


def _object(value: Any, *, location: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise DatasetValidationError(
            "schema.record_invalid",
            f"{location} must contain a JSON object",
        )
    return {str(key): item for key, item in value.items()}


def read_csv_records(path: Path) -> Iterator[dict[str, Any]]:
    reader = None
    try:
        with path.open("r", encoding="utf-8-sig", newline="") as source:
            reader = csv.reader(_bounded_lines(source, label="CSV"), strict=True)
            header = next(reader, None)
            if not header:
                raise DatasetValidationError(
                    "schema.columns_missing",
                    "CSV dataset must contain a header row",
                )
            if any(not name.strip() for name in header):
                raise DatasetValidationError(
                    "schema.column_name_invalid",
                    "CSV column names cannot be empty",
                )
            if len(set(header)) != len(header):
                raise DatasetValidationError(
                    "schema.duplicate_column",
                    "CSV column names must be unique",
                )
            width = len(header)
            for row in reader:
                if not row:
                    continue
                if len(row) > width:
                    raise DatasetValidationError(
                        "schema.row_too_wide",
                        f"CSV record ending at line {reader.line_num} contains more values than the header",
                    )
                if len(row) < width:
                    raise DatasetValidationError(
                        "schema.row_too_narrow",
                        f"CSV record ending at line {reader.line_num} contains fewer values than the header",
                    )
                yield dict(zip(header, row))
    except UnicodeDecodeError as exc:
        raise DatasetValidationError(
            "schema.encoding_invalid",
            "CSV dataset must use UTF-8",
        ) from exc
    except csv.Error as exc:
        line = reader.line_num if reader is not None else 0
        # csv.Error text is not echoed: it is not guaranteed to be free of data.
        raise DatasetValidationError(
            "schema.csv_invalid",
            f"CSV parsing failed near line {line}",
        ) from exc


def read_ndjson_records(path: Path) -> Iterator[dict[str, Any]]:
    try:
        with path.open("r", encoding="utf-8-sig") as source:
            for line_number, line in enumerate(_bounded_lines(source, label="NDJSON"), start=1):
                if not line.strip():
                    continue
                location = f"NDJSON line {line_number}"
                try:
                    value = _loads(line)
                except (ValueError, RecursionError) as exc:
                    raise _json_error(exc, location) from exc
                yield _object(value, location=location)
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
            text = source.read(MAX_JSON_PROFILE_BYTES + 1)
        if len(text.encode("utf-8")) > MAX_JSON_PROFILE_BYTES:
            raise DatasetValidationError(
                "profile.json_size_limit",
                f"JSON profiling is limited to {MAX_JSON_PROFILE_BYTES} bytes",
            )
        document = _loads(text)
    except UnicodeDecodeError as exc:
        raise DatasetValidationError(
            "schema.encoding_invalid",
            "JSON dataset must use UTF-8",
        ) from exc
    except (ValueError, RecursionError) as exc:
        if isinstance(exc, DatasetValidationError):
            raise
        raise _json_error(exc, "JSON dataset") from exc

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
