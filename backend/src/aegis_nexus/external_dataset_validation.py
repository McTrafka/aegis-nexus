from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import json
from math import isfinite
import re
from typing import Any, Iterable, Iterator


PROFILER_VERSION = "external-profiler-1.0"
MAX_PROFILE_ROWS = 1_000_000
MAX_COLUMNS = 512
MAX_CELL_CHARACTERS = 1_000_000
MAX_DISTINCT_TRACKED = 100_000

_EMAIL = re.compile(r"(?i)\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b")
_KZ_IIN = re.compile(r"(?<!\d)\d{12}(?!\d)")
_PHONE = re.compile(r"(?<!\d)(?:\+?7|8)[\s()-]*\d{3}[\s()-]*\d{3}[\s-]*\d{2}[\s-]*\d{2}(?!\d)")
_PRIVATE_KEY = re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----")
_JWT = re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\b")
_AWS_KEY = re.compile(r"\bAKIA[0-9A-Z]{16}\b")
_PASSWORD = re.compile(r"(?i)\b(?:password|passwd|pwd)\s*[:=]\s*\S+")
_SECRET_COLUMN = re.compile(r"(?i)(?:password|passwd|secret|token|private[_ -]?key|api[_ -]?key)")
_PERSONAL_COLUMN = re.compile(r"(?i)(?:iin|иин|email|e-mail|phone|телефон|mobile|фио|full[_ -]?name)")


class DatasetValidationError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Finding:
    finding_type: str
    severity: str
    column_name: str | None
    occurrence_count: int
    value_fingerprint: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "finding_type": self.finding_type,
            "severity": self.severity,
            "column_name": self.column_name,
            "occurrence_count": self.occurrence_count,
            "value_fingerprint": self.value_fingerprint,
        }


def _canonical_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, bool | int | str):
        return value
    if isinstance(value, float):
        if not isfinite(value):
            return str(value)
        return value
    if isinstance(value, datetime | date):
        return value.isoformat()
    return str(value)


def _fingerprint(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _value_type(value: Any) -> str:
    if value is None or value == "":
        return "missing"
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, int):
        return "integer"
    if isinstance(value, float):
        return "number"
    if isinstance(value, datetime):
        return "datetime"
    if isinstance(value, date):
        return "date"
    return "string"


def _resolved_type(counts: Counter[str]) -> str:
    present = {name for name, count in counts.items() if name != "missing" and count}
    if not present:
        return "string"
    if present <= {"integer"}:
        return "integer"
    if present <= {"integer", "number"}:
        return "number"
    if len(present) == 1:
        return next(iter(present))
    return "string"


def _finding_matches(column: str, value: str) -> Iterator[tuple[str, str]]:
    if _SECRET_COLUMN.search(column):
        yield "secret", "critical"
    if _PRIVATE_KEY.search(value) or _JWT.search(value) or _AWS_KEY.search(value) or _PASSWORD.search(value):
        yield "secret", "critical"
    if _PERSONAL_COLUMN.search(column):
        yield "personal_data", "warning"
    if _EMAIL.search(value) or _PHONE.search(value) or _KZ_IIN.search(value):
        yield "personal_data", "warning"


def profile_records(
    records: Iterable[dict[str, Any]],
    *,
    max_rows: int = MAX_PROFILE_ROWS,
    distinct_budget: int | None = None,
) -> dict[str, Any]:
    """Profile records.

    ``distinct_budget`` bounds the total number of distinct-value fingerprints
    kept across all columns; it is split evenly between columns. ``None`` keeps
    the per-column limit of ``MAX_DISTINCT_TRACKED``.
    """
    if not 1 <= max_rows <= MAX_PROFILE_ROWS:
        raise DatasetValidationError("profile.row_limit_invalid", "Invalid profiling row limit")
    if distinct_budget is not None and distinct_budget < 1:
        raise DatasetValidationError("profile.distinct_budget_invalid", "Invalid distinct budget")
    distinct_limit = MAX_DISTINCT_TRACKED

    columns: list[str] | None = None
    type_counts: dict[str, Counter[str]] = {}
    missing_counts: Counter[str] = Counter()
    distinct: dict[str, set[str]] = {}
    duplicate_hashes: set[str] = set()
    duplicate_rows = 0
    finding_counts: Counter[tuple[str, str, str | None]] = Counter()
    finding_fingerprints: dict[tuple[str, str, str | None], str] = {}
    row_count = 0

    for record in records:
        row_count += 1
        if row_count > max_rows:
            raise DatasetValidationError(
                "profile.row_limit_exceeded",
                f"Dataset exceeds the profiling limit of {max_rows} rows",
            )
        if not isinstance(record, dict):
            raise DatasetValidationError(
                "schema.record_invalid",
                "Every dataset record must be an object with named columns",
            )

        record_columns = [str(name) for name in record]
        if columns is None:
            columns = record_columns
            if not columns:
                raise DatasetValidationError("schema.columns_missing", "Dataset has no columns")
            if len(columns) > MAX_COLUMNS:
                raise DatasetValidationError(
                    "schema.column_limit_exceeded",
                    f"Dataset exceeds the limit of {MAX_COLUMNS} columns",
                )
            if len(set(columns)) != len(columns):
                raise DatasetValidationError(
                    "schema.duplicate_column",
                    "Dataset column names must be unique",
                )
            if distinct_budget is not None:
                distinct_limit = max(1, min(MAX_DISTINCT_TRACKED, distinct_budget // len(columns)))
            type_counts = {column: Counter() for column in columns}
            distinct = {column: set() for column in columns}
        elif set(record_columns) != set(columns):
            raise DatasetValidationError(
                "schema.inconsistent_columns",
                "All dataset records must contain the same columns",
            )

        canonical_row: dict[str, Any] = {}
        for column in columns:
            value = _canonical_value(record.get(column))
            canonical_row[column] = value
            value_type = _value_type(value)
            type_counts[column][value_type] += 1
            if value_type == "missing":
                missing_counts[column] += 1
                continue

            serialized = json.dumps(value, ensure_ascii=False, sort_keys=True)
            if len(serialized) > MAX_CELL_CHARACTERS:
                raise DatasetValidationError(
                    "schema.cell_too_large",
                    f"Column {column} contains a value exceeding the safety limit",
                )
            if len(distinct[column]) < distinct_limit:
                distinct[column].add(_fingerprint(serialized))

            text_value = str(value)
            for finding_type, severity in set(_finding_matches(column, text_value)):
                key = (finding_type, severity, column)
                finding_counts[key] += 1
                finding_fingerprints.setdefault(key, _fingerprint(text_value))

        row_hash = _fingerprint(
            json.dumps(canonical_row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        )
        if row_hash in duplicate_hashes:
            duplicate_rows += 1
        else:
            duplicate_hashes.add(row_hash)

    if row_count == 0 or columns is None:
        raise DatasetValidationError("schema.dataset_empty", "Dataset contains no records")

    findings = [
        Finding(
            finding_type=kind,
            severity=severity,
            column_name=column,
            occurrence_count=count,
            value_fingerprint=finding_fingerprints[(kind, severity, column)],
        )
        for (kind, severity, column), count in sorted(finding_counts.items())
    ]
    if duplicate_rows:
        findings.append(
            Finding(
                finding_type="duplicate",
                severity="warning",
                column_name=None,
                occurrence_count=duplicate_rows,
                value_fingerprint=None,
            )
        )

    profile_columns = []
    total_missing = 0
    for ordinal, column in enumerate(columns):
        missing = missing_counts[column]
        total_missing += missing
        profile_columns.append(
            {
                "ordinal_no": ordinal,
                "name": column,
                "inferred_type": _resolved_type(type_counts[column]),
                "nullable": missing > 0,
                "missing_count": missing,
                "missing_ratio": round(missing / row_count, 8),
                "distinct_count_lower_bound": len(distinct[column]),
                "distinct_count_capped": len(distinct[column]) >= distinct_limit,
            }
        )

    summary = {
        "profiler_version": PROFILER_VERSION,
        "row_count": row_count,
        "column_count": len(columns),
        "missing_cell_count": total_missing,
        "duplicate_row_count": duplicate_rows,
        "columns": profile_columns,
        "findings": [finding.as_dict() for finding in findings],
    }
    summary["checksum"] = _fingerprint(
        json.dumps(summary, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    )
    return summary
