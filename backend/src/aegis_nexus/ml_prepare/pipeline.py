"""V14.6b ``prepare`` pipeline: checksum chain, load, group split, preprocessing, accounting.

Pure function of its inputs: no database, no network, nothing persisted. The
result holds only counts, widths and checksums (design section 4.4). Every
check fails closed with a code from ``FAILURE_CODES``; no model is trained.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence
from uuid import UUID

from aegis_nexus import canonical
from aegis_nexus.external_dataset_profiling import verify_quarantined_file
from aegis_nexus.ml_prepare.errors import PrepareFailure
from aegis_nexus.ml_prepare.load import LoadSpec, load_columns
from aegis_nexus.ml_prepare.preprocess import FeatureSpec, fit_preprocessing
from aegis_nexus.ml_prepare.split import assign_groups, check_split, is_split_key_id
from aegis_nexus.ml_prepare.split import split_key_id as compute_split_key_id

IMPLEMENTATION = "prep-python-1"
SUPPORTED_FEATURE_TYPES = frozenset({"numeric", "categorical", "boolean"})


@dataclass(frozen=True)
class PinnedChecksums:
    mapping: str
    profile: str
    policy_snapshot: str
    asset: str


@dataclass(frozen=True)
class PrepJobInput:
    job_id: UUID
    organization_id: UUID
    mapping_id: UUID
    mapping_status: str               # current status of the mapping
    blockers: tuple[str, ...]         # current ml_external_training_blockers()
    row_count: int                    # profiled row count of the dataset version
    asset_format: str
    path: Path
    profile_columns: tuple[str, ...]
    mapping_document: Mapping[str, Any]
    pinned: PinnedChecksums           # fixed when the job was enqueued
    current: PinnedChecksums          # read again when the job is claimed
    config_checksum: str              # pinned at enqueue


def python_version() -> str:
    return f"{sys.version_info.major}.{sys.version_info.minor}"


def build_config(*, mapping_checksum: str, max_rows: int, timeout_seconds: int,
                 split_key_id: str) -> tuple[dict[str, Any], str]:
    """Job parameters pinned at enqueue; ``split_key_id`` identifies the split key (never the key)."""
    if not is_split_key_id(split_key_id):
        raise ValueError("split_key_id must be 64 lowercase hex characters")
    config = {
        "implementation": IMPLEMENTATION,
        "python": python_version(),
        "mapping_checksum": mapping_checksum,
        "max_rows": max_rows,
        "timeout_seconds": timeout_seconds,
        "split_key_id": split_key_id,
    }
    return config, canonical.digest(canonical.PREP_CONFIG_DOMAIN, config)


def unsupported_reason(mapping_document: Mapping[str, Any]) -> str | None:
    """Why this approved mapping cannot be prepared in V14.6b, or None."""
    split = mapping_document.get("split", {})
    if split.get("strategy") != "group":
        return "split strategy must be group"
    if split.get("dedup", "none") != "none":
        return "deduplication is not supported"
    roles = [column.get("role") for column in mapping_document.get("columns", [])]
    if roles.count("group") != 1 or "time" in roles:
        return "exactly one group column and no time column are required"
    for column in mapping_document.get("columns", []):
        if column.get("role") != "feature":
            continue
        if column.get("feature_type") not in SUPPORTED_FEATURE_TYPES:
            return "only numeric, categorical and boolean features are supported"
        transform = column.get("transform") or {}
        if transform.get("kind") == "numeric" and transform.get("outliers", "none") != "none":
            return "numeric outlier handling other than none is not supported"
    return None


def _spec(job: PrepJobInput) -> tuple[LoadSpec, tuple[int, int, int], float, float]:
    document = job.mapping_document
    if unsupported_reason(document) is not None:
        raise PrepareFailure("mapping.unsupported")
    columns: Sequence[Mapping[str, Any]] = document["columns"]
    features = tuple(
        FeatureSpec(column=c["column"], feature_type=c["feature_type"], transform=c["transform"])
        for c in columns
        if c["role"] == "feature"
    )
    group = next(c["column"] for c in columns if c["role"] == "group")
    split = document["split"]
    fractions = split["fractions_percent"]
    train = fractions["train"] / 100
    validation = (fractions["train"] + fractions["validation"]) / 100
    minimums = split["min_rows"]
    spec = LoadSpec(
        profile_columns=job.profile_columns,
        features=features,
        target=document["target"]["column"],
        group=group,
    )
    return spec, (minimums["train"], minimums["validation"], minimums["test"]), train, validation


def verify_chain(job: PrepJobInput, *, split_key: bytes, max_rows: int, timeout_seconds: int) -> None:
    """Checks 1-5 of design section 4.1, in order, before any row is read.

    The config check recomputes ``split_key_id`` from the key this worker holds:
    a job pinned with another key's ID fails with checksum_drift.config.
    """
    if job.mapping_status != "approved":
        raise PrepareFailure("mapping.not_approved")
    for field in ("mapping", "profile", "policy_snapshot", "asset"):
        if getattr(job.pinned, field) != getattr(job.current, field):
            raise PrepareFailure(f"checksum_drift.{field}")
    if canonical.digest(canonical.FEATURE_MAPPING_DOMAIN, dict(job.mapping_document)) != job.pinned.mapping:
        raise PrepareFailure("checksum_drift.mapping")
    _, config_checksum = build_config(
        mapping_checksum=job.pinned.mapping, max_rows=max_rows, timeout_seconds=timeout_seconds,
        split_key_id=compute_split_key_id(split_key),
    )
    if config_checksum != job.config_checksum:
        raise PrepareFailure("checksum_drift.config")
    if job.blockers:
        raise PrepareFailure("policy.blocked")
    try:
        verify_quarantined_file(job.path, job.pinned.asset)
    except Exception as error:  # integrity mismatch or unreadable file
        raise PrepareFailure("checksum_drift.asset") from error


def run_prepare(job: PrepJobInput, *, split_key: bytes, max_rows: int, timeout_seconds: int) -> dict[str, Any]:
    verify_chain(job, split_key=split_key, max_rows=max_rows, timeout_seconds=timeout_seconds)
    spec, minimums, train, validation = _spec(job)
    data, rows_read = load_columns(job.path, job.asset_format, spec, max_rows=max_rows)
    if rows_read != job.row_count:
        raise PrepareFailure("accounting.row_count_mismatch")
    outcome = assign_groups(
        data.group, key=split_key, organization_id=job.organization_id, mapping_id=job.mapping_id,
        train=train, validation=validation,
    )
    check_split(outcome, minimums)
    summary = fit_preprocessing(data, outcome.part, spec.features)
    excluded: dict[str, int] = {}
    if sum(outcome.rows) + sum(excluded.values()) != rows_read:
        raise PrepareFailure("accounting.sum_mismatch")
    _, config_checksum = build_config(
        mapping_checksum=job.pinned.mapping, max_rows=max_rows, timeout_seconds=timeout_seconds,
        split_key_id=compute_split_key_id(split_key),
    )
    result: dict[str, Any] = {
        "rows_read": rows_read,
        "rows": {"train": outcome.rows[0], "validation": outcome.rows[1], "test": outcome.rows[2]},
        "excluded": excluded,
        "groups": {
            "total": sum(outcome.groups),
            "train": outcome.groups[0],
            "validation": outcome.groups[1],
            "test": outcome.groups[2],
        },
        "group_overlap": outcome.overlap,
        "design_width": summary.design_width,
        "levels_per_categorical": summary.levels_per_categorical,
        "split_checksum": outcome.checksum,
        "preprocessing_checksum": summary.checksum,
        "config_checksum": config_checksum,
    }
    result["result_checksum"] = canonical.digest(canonical.PREP_RESULT_DOMAIN, result)
    return result
