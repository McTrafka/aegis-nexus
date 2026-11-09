"""Profiling orchestration for quarantined external datasets.

This module is persistence-free: it verifies the quarantined file, runs the
bounded readers and the profiling core, and turns the result into rows that the
API layer stores in the migration ``0005`` tables. It never approves a dataset
and never makes it training-eligible.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from hashlib import sha256
from pathlib import Path
import re
from typing import Any

from aegis_nexus.external_dataset_readers import records_for_asset
from aegis_nexus.external_dataset_validation import (
    MAX_PROFILE_ROWS,
    DatasetValidationError,
    profile_records,
)


PROFILE_READY_FORMATS = frozenset({"csv", "json", "ndjson"})
_CHUNK_SIZE = 1024 * 1024
_MAX_NAME_LENGTH = 255
_NON_IDENTIFIER = re.compile(r"[^\w]+", re.UNICODE)
_SENSITIVITY_RANK = {"none": 0, "personal": 1, "secret": 2}
_FINDING_SENSITIVITY = {"personal_data": "personal", "secret": "secret"}


class QuarantineAccessError(ValueError):
    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = detail


@dataclass(frozen=True)
class ColumnRow:
    ordinal_no: int
    source_name: str
    normalized_name: str
    inferred_type: str
    nullable: bool
    sensitivity: str
    column_role: str = "feature"


@dataclass(frozen=True)
class FindingRow:
    finding_type: str
    severity: str
    column_name: str | None
    occurrence_count: int
    value_fingerprint: str | None
    location_document: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class ProfileOutcome:
    status: str
    summary: dict[str, Any] | None
    columns: tuple[ColumnRow, ...]
    findings: tuple[FindingRow, ...]
    failure_code: str | None = None

    @property
    def row_count(self) -> int | None:
        return None if self.summary is None else int(self.summary["row_count"])

    @property
    def column_count(self) -> int | None:
        return None if self.summary is None else int(self.summary["column_count"])

    @property
    def checksum(self) -> str | None:
        return None if self.summary is None else str(self.summary["checksum"])


def resolve_quarantined_path(root: Path, storage_key: str) -> Path:
    """Return the quarantined file path, refusing anything outside ``root``."""
    resolved_root = root.resolve()
    candidate = (resolved_root / storage_key).resolve()
    if resolved_root not in candidate.parents:
        raise QuarantineAccessError(
            "ml.dataset.storage_key_invalid",
            "The stored dataset location is outside the quarantine root",
        )
    if not candidate.is_file():
        raise QuarantineAccessError(
            "ml.dataset.asset_unavailable",
            "The quarantined dataset file is not available",
        )
    return candidate


def verify_quarantined_file(path: Path, expected_sha256: str) -> None:
    digest = sha256()
    with path.open("rb") as source:
        while chunk := source.read(_CHUNK_SIZE):
            digest.update(chunk)
    if digest.hexdigest() != expected_sha256.strip().lower():
        raise QuarantineAccessError(
            "ml.dataset.integrity_mismatch",
            "The quarantined dataset no longer matches its recorded SHA-256",
        )


def normalize_column_names(names: list[str]) -> list[str]:
    """Produce unique, lower-case identifier names of at most 255 characters."""
    used: set[str] = set()
    normalized: list[str] = []
    for ordinal, name in enumerate(names):
        base = _NON_IDENTIFIER.sub("_", name.strip().lower()).strip("_")
        if not base:
            base = f"column_{ordinal}"
        base = base[:_MAX_NAME_LENGTH]
        candidate = base
        suffix = 2
        while candidate in used:
            tail = f"_{suffix}"
            candidate = base[: _MAX_NAME_LENGTH - len(tail)] + tail
            suffix += 1
        used.add(candidate)
        normalized.append(candidate)
    return normalized


def _column_sensitivity(findings: list[dict[str, Any]]) -> dict[str, str]:
    sensitivity: dict[str, str] = {}
    for finding in findings:
        column = finding.get("column_name")
        level = _FINDING_SENSITIVITY.get(finding["finding_type"])
        if column is None or level is None:
            continue
        current = sensitivity.get(column, "none")
        if _SENSITIVITY_RANK[level] > _SENSITIVITY_RANK[current]:
            sensitivity[column] = level
    return sensitivity


def outcome_from_summary(summary: dict[str, Any]) -> ProfileOutcome:
    findings = list(summary["findings"])
    sensitivity = _column_sensitivity(findings)
    source_names = [column["name"] for column in summary["columns"]]
    if any("\x00" in name for name in source_names):
        raise DatasetValidationError(
            "schema.column_name_invalid",
            "Dataset column names cannot contain NUL characters",
        )
    if any(len(name) > _MAX_NAME_LENGTH for name in source_names):
        raise DatasetValidationError(
            "schema.column_name_too_long",
            f"Dataset column names cannot exceed {_MAX_NAME_LENGTH} characters",
        )
    normalized = normalize_column_names(source_names)
    columns = tuple(
        ColumnRow(
            ordinal_no=int(column["ordinal_no"]),
            source_name=column["name"],
            normalized_name=normalized[index],
            inferred_type=column["inferred_type"],
            nullable=bool(column["nullable"]),
            sensitivity=sensitivity.get(column["name"], "none"),
        )
        for index, column in enumerate(summary["columns"])
    )
    finding_rows = tuple(
        FindingRow(
            finding_type=finding["finding_type"],
            severity=finding["severity"],
            column_name=finding["column_name"],
            occurrence_count=int(finding["occurrence_count"]),
            value_fingerprint=finding["value_fingerprint"],
        )
        for finding in findings
    )
    status = "review_required" if finding_rows else "profiled"
    return ProfileOutcome(status=status, summary=summary, columns=columns, findings=finding_rows)


def failed_outcome(error: DatasetValidationError) -> ProfileOutcome:
    return ProfileOutcome(
        status="failed",
        summary=None,
        columns=(),
        findings=(
            FindingRow(
                finding_type="schema",
                severity="critical",
                column_name=None,
                occurrence_count=1,
                value_fingerprint=None,
                location_document={
                    "code": error.code,
                    "detail": error.detail.replace("\x00", "")[:500],
                },
            ),
        ),
        failure_code=error.code,
    )


def profile_quarantined_file(
    path: Path,
    asset_format: str,
    *,
    max_rows: int = MAX_PROFILE_ROWS,
) -> ProfileOutcome:
    """Profile a verified quarantined file; validation errors become a failed outcome."""
    if asset_format not in PROFILE_READY_FORMATS:
        raise DatasetValidationError(
            "profile.format_not_ready",
            "Profiling for this quarantined format is not enabled yet",
        )
    try:
        summary = profile_records(records_for_asset(path, asset_format), max_rows=max_rows)
        return outcome_from_summary(summary)
    except DatasetValidationError as error:
        return failed_outcome(error)
