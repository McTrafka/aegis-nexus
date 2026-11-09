"""Privacy-safe validation and profiling core for external datasets.

V14.4 extends the V14.3 core with rule-coded privacy/secret detectors
(``external_dataset_detectors``), data-quality checks, target-leakage checks
and a reproducible report checksum. Raw cell values never leave this module:
the summary contains counts, types, rule codes and, only when a server-side
key is supplied, HMAC fingerprints.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from datetime import date, datetime
from hashlib import sha256
import hmac
import json
from math import isfinite, sqrt
from typing import Any, Iterable

from aegis_nexus.external_dataset_detectors import (
    DETECTOR_RULESET,
    column_name_codes,
    expected_range,
    high_entropy_secret,
    outcome_like,
    rule,
    value_codes,
)


PROFILER_VERSION = "external-profiler-2.0"
REPORT_FORMAT = "aegis-dataset-report/2"
MAX_PROFILE_ROWS = 1_000_000
MAX_COLUMNS = 512
MAX_CELL_CHARACTERS = 1_000_000
MAX_DISTINCT_TRACKED = 100_000
SMALL_SAMPLE_ROWS = 30
IDENTIFIER_MIN_ROWS = 20
LEAKAGE_MIN_ROWS = 20
LEAKAGE_CORRELATION = 0.98
DUPLICATE_WARNING_RATIO = 0.01
# Feature->target mapping is only tracked for features with at most this many
# distinct values; higher-cardinality features are not checked for
# deterministic leakage (bounded memory, documented false negative).
LEAKAGE_MAX_KEYS = 5_000


class DatasetValidationError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class Finding:
    code: str
    finding_type: str
    severity: str
    column_name: str | None
    occurrence_count: int
    value_fingerprint: str | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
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


def _digest(value: str) -> str:
    # In-memory only (distinct and duplicate tracking); never persisted.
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


def _present_types(counts: Counter[str]) -> set[str]:
    return {name for name, count in counts.items() if name != "missing" and count}


def _resolved_type(counts: Counter[str]) -> str:
    present = _present_types(counts)
    if not present:
        return "string"
    if present <= {"integer"}:
        return "integer"
    if present <= {"integer", "number"}:
        return "number"
    if len(present) == 1:
        return next(iter(present))
    return "string"


def _is_numeric(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def report_checksum(summary: dict[str, Any]) -> str:
    """SHA-256 of the canonical summary without fingerprints and checksum.

    Fingerprints are excluded so the checksum is reproducible for the same
    input and profiler version regardless of HMAC key rotation.
    """
    body = {key: value for key, value in summary.items() if key != "checksum"}
    body["findings"] = [
        {key: value for key, value in finding.items() if key != "value_fingerprint"}
        for finding in body.get("findings", [])
    ]
    return sha256(
        json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    ).hexdigest()


class _Pearson:
    __slots__ = ("n", "sx", "sy", "sxx", "syy", "sxy")

    def __init__(self) -> None:
        self.n = 0
        self.sx = self.sy = self.sxx = self.syy = self.sxy = 0.0

    def add(self, x: float, y: float) -> None:
        self.n += 1
        self.sx += x
        self.sy += y
        self.sxx += x * x
        self.syy += y * y
        self.sxy += x * y

    def value(self) -> float | None:
        if self.n < 2:
            return None
        vx = self.n * self.sxx - self.sx * self.sx
        vy = self.n * self.syy - self.sy * self.sy
        if vx <= 0 or vy <= 0:
            return None
        return (self.n * self.sxy - self.sx * self.sy) / sqrt(vx * vy)


def profile_records(
    records: Iterable[dict[str, Any]],
    *,
    max_rows: int = MAX_PROFILE_ROWS,
    distinct_budget: int | None = None,
    fingerprint_key: bytes | None = None,
    target_column: str | None = None,
) -> dict[str, Any]:
    """Profile records into a privacy-safe, reproducible quality and security report.

    ``distinct_budget`` bounds distinct-value tracking across all columns.
    ``fingerprint_key`` enables HMAC-SHA256 fingerprints of the first matched
    value per finding; without a key no fingerprint is produced.
    ``target_column`` enables target-leakage checks.
    """
    if not 1 <= max_rows <= MAX_PROFILE_ROWS:
        raise DatasetValidationError("profile.row_limit_invalid", "Invalid profiling row limit")
    if distinct_budget is not None and distinct_budget < 1:
        raise DatasetValidationError("profile.distinct_budget_invalid", "Invalid distinct budget")
    if fingerprint_key is not None and len(fingerprint_key) < 32:
        raise DatasetValidationError("profile.fingerprint_key_invalid", "Fingerprint key is too short")

    distinct_limit = MAX_DISTINCT_TRACKED
    columns: list[str] | None = None
    type_counts: dict[str, Counter[str]] = {}
    missing_counts: Counter[str] = Counter()
    distinct: dict[str, set[str]] = {}
    out_of_range: Counter[str] = Counter()
    ranges: dict[str, tuple[float | None, float | None] | None] = {}
    secret_columns: set[str] = set()
    duplicate_hashes: set[str] = set()
    duplicate_rows = 0
    finding_counts: Counter[tuple[str, str]] = Counter()
    finding_fingerprints: dict[tuple[str, str], str] = {}
    row_count = 0

    target = target_column
    target_present = False
    target_values: set[str] = set()
    equal_counts: Counter[str] = Counter()
    target_rows = 0
    functional: dict[str, dict[int, int]] = {}
    not_functional: set[str] = set()
    pearson: dict[str, _Pearson] = {}

    def fingerprint(value: str) -> str | None:
        if fingerprint_key is None:
            return None
        return hmac.new(fingerprint_key, value.encode("utf-8"), "sha256").hexdigest()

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
            ranges = {column: expected_range(column) for column in columns}
            secret_columns = {column for column in columns if "secret.column_name" in column_name_codes(column)}
            target_present = target is not None and target in columns
            if target_present:
                functional = {column: {} for column in columns if column != target}
                pearson = {column: _Pearson() for column in columns if column != target}
        elif set(record_columns) != set(columns):
            raise DatasetValidationError(
                "schema.inconsistent_columns",
                "All dataset records must contain the same columns",
            )

        canonical_row: dict[str, Any] = {}
        serialized_row: dict[str, str | None] = {}
        for column in columns:
            value = _canonical_value(record.get(column))
            canonical_row[column] = value
            value_type = _value_type(value)
            type_counts[column][value_type] += 1
            if value_type == "missing":
                missing_counts[column] += 1
                serialized_row[column] = None
                continue

            serialized = json.dumps(value, ensure_ascii=False, sort_keys=True)
            if len(serialized) > MAX_CELL_CHARACTERS:
                raise DatasetValidationError(
                    "schema.cell_too_large",
                    f"Column {column} contains a value exceeding the safety limit",
                )
            serialized_row[column] = serialized
            if len(distinct[column]) < distinct_limit:
                distinct[column].add(_digest(serialized))

            bounds = ranges[column]
            if bounds is not None and _is_numeric(value):
                low, high = bounds
                if (low is not None and value < low) or (high is not None and value > high):
                    out_of_range[column] += 1

            if isinstance(value, bool):
                continue
            text_value = str(value)
            codes = set(value_codes(text_value))
            if column in secret_columns and high_entropy_secret(column, text_value):
                codes.add("secret.high_entropy")
            for code in codes:
                key = (code, column)
                finding_counts[key] += 1
                if key not in finding_fingerprints:
                    marker = fingerprint(text_value)
                    if marker is not None:
                        finding_fingerprints[key] = marker

        if target_present:
            target_serialized = serialized_row[target]
            if target_serialized is not None:
                target_rows += 1
                if len(target_values) < distinct_limit:
                    target_values.add(_digest(target_serialized))
                target_value = canonical_row[target]
                for column in functional:
                    feature_serialized = serialized_row[column]
                    if feature_serialized is None:
                        continue
                    if feature_serialized == target_serialized:
                        equal_counts[column] += 1
                    if column not in not_functional:
                        mapping = functional[column]
                        # 64-bit in-process keys: compact, never persisted.
                        feature_key = hash(feature_serialized)
                        target_key = hash(target_serialized)
                        known = mapping.get(feature_key)
                        if known is None:
                            if len(mapping) >= LEAKAGE_MAX_KEYS:
                                not_functional.add(column)  # cannot decide within budget
                                mapping.clear()
                            else:
                                mapping[feature_key] = target_key
                        elif known != target_key:
                            not_functional.add(column)
                            mapping.clear()
                    feature_value = canonical_row[column]
                    if _is_numeric(feature_value) and _is_numeric(target_value):
                        pearson[column].add(float(feature_value), float(target_value))

        row_hash = _digest(
            json.dumps(canonical_row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        )
        if row_hash in duplicate_hashes:
            duplicate_rows += 1
        else:
            duplicate_hashes.add(row_hash)

    if row_count == 0 or columns is None:
        raise DatasetValidationError("schema.dataset_empty", "Dataset contains no records")

    findings: list[Finding] = []

    def add(code: str, column: str | None, count: int, marker: str | None = None) -> None:
        definition = rule(code)
        findings.append(
            Finding(
                code=code,
                finding_type=definition.finding_type,
                severity=definition.severity,
                column_name=column,
                occurrence_count=max(1, count),
                value_fingerprint=marker,
            )
        )

    for (code, column), count in finding_counts.items():
        add(code, column, count, finding_fingerprints.get((code, column)))

    profile_columns = []
    total_missing = 0
    for ordinal, column in enumerate(columns):
        missing = missing_counts[column]
        present = row_count - missing
        total_missing += missing
        capped = len(distinct[column]) >= distinct_limit
        distinct_count = len(distinct[column])
        resolved = _resolved_type(type_counts[column])
        present_types = _present_types(type_counts[column])

        for code in column_name_codes(column):
            add(code, column, present)
        if missing == row_count:
            add("quality.missing_all", column, missing)
        elif missing:
            add("quality.missing_partial", column, missing)
        if len(present_types) > 1 and not present_types <= {"integer", "number"}:
            add("quality.mixed_types", column, present)
        if out_of_range[column]:
            add("quality.out_of_range", column, out_of_range[column])
        if distinct_count == 1 and present >= 2 and not capped:
            add("quality.constant_column", column, present)
        if (
            not capped
            and present >= IDENTIFIER_MIN_ROWS
            and distinct_count == present
            and resolved in {"string", "integer"}
            and column != target
        ):
            add("pii.potential_identifier", column, present)

        bounds = ranges[column]
        profile_columns.append(
            {
                "ordinal_no": ordinal,
                "name": column,
                "inferred_type": resolved,
                "type_counts": {name: count for name, count in sorted(type_counts[column].items()) if count},
                "nullable": missing > 0,
                "missing_count": missing,
                "missing_ratio": round(missing / row_count, 8),
                "distinct_count_lower_bound": distinct_count,
                "distinct_count_capped": capped,
                "expected_range": None if bounds is None else list(bounds),
                "out_of_range_count": out_of_range[column],
            }
        )

    if duplicate_rows:
        ratio = duplicate_rows / row_count
        add(
            "quality.duplicate_rows" if ratio >= DUPLICATE_WARNING_RATIO else "quality.duplicate_rows_minor",
            None,
            duplicate_rows,
        )
    if row_count < SMALL_SAMPLE_ROWS:
        add("quality.small_sample", None, row_count)

    if target is not None and not target_present:
        add("leakage.target_missing", target, 1)
    if target_present:
        target_distinct = len(target_values)
        for column in functional:
            if equal_counts[column] and equal_counts[column] == target_rows:
                add("leakage.target_copy", column, equal_counts[column])
                continue
            if (
                column not in not_functional
                and target_rows >= LEAKAGE_MIN_ROWS
                and target_distinct >= 2
                and 0 < len(functional[column]) <= target_rows // 2
            ):
                add("leakage.deterministic", column, target_rows)
            correlation = pearson[column].value()
            if (
                correlation is not None
                and pearson[column].n >= LEAKAGE_MIN_ROWS
                and abs(correlation) >= LEAKAGE_CORRELATION
            ):
                add("leakage.correlation", column, pearson[column].n)
            if outcome_like(column, target):
                add("leakage.name", column, 1)

    findings.sort(key=lambda item: (item.finding_type, item.code, item.column_name or ""))
    summary = {
        "report_format": REPORT_FORMAT,
        "profiler_version": PROFILER_VERSION,
        "detector_ruleset": DETECTOR_RULESET,
        "target_column": target,
        "row_count": row_count,
        "column_count": len(columns),
        "missing_cell_count": total_missing,
        "duplicate_row_count": duplicate_rows,
        "columns": profile_columns,
        "findings": [finding.as_dict() for finding in findings],
    }
    summary["checksum"] = report_checksum(summary)
    return summary
