"""Validation jobs for quarantined external datasets (V14.3.2).

Flow: upload (quarantined) -> job queued (asset ``validating``) -> background
profiling -> persisted report (asset/version ``profiled``, ``review_required``
or ``failed``). Infrastructure errors put the job in ``error`` and restore the
previous asset status. No path leads to approval or training; migration 0006
enforces this in the database as well.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import logging
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.engine import Connection

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser
from aegis_nexus.database import get_engine
from aegis_nexus.external_dataset_profiling import (
    PROFILE_READY_FORMATS,
    ProfileOutcome,
    QuarantineAccessError,
    profile_quarantined_file,
    resolve_quarantined_path,
    verify_quarantined_file,
)
from aegis_nexus.external_dataset_detectors import RULES
from aegis_nexus.external_dataset_validation import PROFILER_VERSION
from aegis_nexus.problem import ProblemException
from aegis_nexus.settings import Settings


logger = logging.getLogger(__name__)

_JOB_CREATION_LOCK = "aegis.ml.validation_job.create"
_REVALIDATABLE = frozenset({"quarantined", "profiled", "review_required", "failed"})

JOB_COLUMNS = """
    j.id, j.asset_id, j.dataset_name, j.target_column, j.status, j.profiler_version, j.max_rows,
    j.outcome, j.failure_code, j.dataset_version_id, j.based_on_version_id, j.created_at,
    j.started_at, j.completed_at
"""

VERSION_COLUMNS = """
    v.id, v.asset_id, v.name, v.version_no, v.target_column, v.dataset_mode::text AS dataset_mode,
    v.status::text AS status, v.row_count, v.column_count, v.created_at,
    p.profiler_version, p.checksum AS profile_checksum, p.summary,
    p.missing_cell_count, p.duplicate_row_count, p.profiled_at
"""


@dataclass(frozen=True)
class JobContext:
    job_id: UUID
    user: AuthenticatedUser
    correlation_id: str


def not_found(kind: str) -> ProblemException:
    return ProblemException(
        status=404,
        code=f"ml.dataset.{kind}_not_found",
        title=f"Dataset {kind.replace('_', ' ')} not found",
        detail=f"The requested external dataset {kind.replace('_', ' ')} was not found",
    )


def json_document(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, str):
        return json.loads(value)
    return dict(value)


# --------------------------------------------------------------------------- reads


def job_row(connection: Connection, job_id: UUID, user: AuthenticatedUser):
    row = connection.execute(
        text(
            f"""
            SELECT {JOB_COLUMNS}
            FROM ml_dataset_validation_job j
            WHERE j.id = :id AND j.organization_id = :organization_id
            """
        ),
        {"id": job_id, "organization_id": user.organization_id},
    ).mappings().one_or_none()
    if row is None:
        raise not_found("validation_job")
    return row


def job_rows_for_asset(connection: Connection, asset_id: UUID, user: AuthenticatedUser):
    return connection.execute(
        text(
            f"""
            SELECT {JOB_COLUMNS}
            FROM ml_dataset_validation_job j
            WHERE j.asset_id = :asset_id AND j.organization_id = :organization_id
            ORDER BY j.created_at DESC, j.id
            LIMIT 100
            """
        ),
        {"asset_id": asset_id, "organization_id": user.organization_id},
    ).mappings().all()


def version_row(connection: Connection, version_id: UUID, user: AuthenticatedUser):
    row = connection.execute(
        text(
            f"""
            SELECT {VERSION_COLUMNS}
            FROM ml_external_dataset_version v
            LEFT JOIN ml_dataset_profile p ON p.dataset_version_id = v.id
            WHERE v.id = :id AND v.organization_id = :organization_id
            """
        ),
        {"id": version_id, "organization_id": user.organization_id},
    ).mappings().one_or_none()
    if row is None:
        raise not_found("version")
    return row


def version_rows_for_asset(connection: Connection, asset_id: UUID, user: AuthenticatedUser):
    return connection.execute(
        text(
            f"""
            SELECT {VERSION_COLUMNS}
            FROM ml_external_dataset_version v
            LEFT JOIN ml_dataset_profile p ON p.dataset_version_id = v.id
            WHERE v.asset_id = :asset_id AND v.organization_id = :organization_id
            ORDER BY v.created_at DESC, v.id
            LIMIT 100
            """
        ),
        {"asset_id": asset_id, "organization_id": user.organization_id},
    ).mappings().all()


def version_policy(connection: Connection, version_id: UUID) -> dict[str, Any]:
    """Evaluate the database approval policy (ml_dataset_version_blockers)."""
    blockers = [
        {"reason": row["reason"], "finding_id": row["finding_id"]}
        for row in connection.execute(
            text(
                "SELECT reason, finding_id FROM ml_dataset_version_blockers(:id) "
                "ORDER BY reason, finding_id NULLS FIRST"
            ),
            {"id": version_id},
        ).mappings()
    ]
    return {"approvable": not blockers, "blockers": blockers}


def _rule_for(finding_type: str, code: str | None):
    definition = RULES.get(code or "")
    if definition is None or definition.finding_type != finding_type:
        return RULES["schema.validation_failed"] if finding_type == "schema" else None
    return definition


def version_details(connection: Connection, row) -> dict[str, Any]:
    """Version report as plain data: no raw values, fingerprints or raw summary."""
    summary = json_document(row["summary"])
    stats = {int(item["ordinal_no"]): item for item in summary.get("columns", [])}
    policy = version_policy(connection, row["id"])
    blocking_ids = {item["finding_id"] for item in policy["blockers"] if item["finding_id"] is not None}
    columns = []
    for column in connection.execute(
        text(
            """
            SELECT ordinal_no, source_name, normalized_name, inferred_type,
                   column_role, nullable, sensitivity
            FROM ml_dataset_column
            WHERE dataset_version_id = :id
            ORDER BY ordinal_no
            """
        ),
        {"id": row["id"]},
    ).mappings():
        column_stats = stats.get(column["ordinal_no"], {})
        expected = column_stats.get("expected_range")
        columns.append(
            {
                **dict(column),
                "missing_count": int(column_stats.get("missing_count", 0)),
                "missing_ratio": float(column_stats.get("missing_ratio", 0.0)),
                "distinct_count_lower_bound": int(column_stats.get("distinct_count_lower_bound", 0)),
                "distinct_count_capped": bool(column_stats.get("distinct_count_capped", False)),
                "type_counts": {str(k): int(v) for k, v in column_stats.get("type_counts", {}).items()},
                "expected_min": None if not expected else expected[0],
                "expected_max": None if not expected else expected[1],
                "out_of_range_count": int(column_stats.get("out_of_range_count", 0)),
            }
        )
    findings = []
    failure_code = None
    for finding in connection.execute(
        text(
            """
            SELECT f.id, f.finding_type, f.severity::text AS severity, f.column_name,
                   f.occurrence_count, f.status, f.location_document,
                   r.decision, r.rationale, r.decided_by, r.decided_at
            FROM ml_data_finding f
            LEFT JOIN ml_data_finding_resolution r ON r.finding_id = f.id
            WHERE f.dataset_version_id = :id
            ORDER BY f.severity DESC, f.finding_type, f.column_name NULLS FIRST, f.id
            """
        ),
        {"id": row["id"]},
    ).mappings():
        code = json_document(finding["location_document"]).get("code")
        if row["status"] == "failed" and finding["finding_type"] == "schema" and failure_code is None:
            failure_code = code
        definition = _rule_for(finding["finding_type"], code)
        findings.append(
            {
                "id": finding["id"],
                "finding_type": finding["finding_type"],
                "severity": finding["severity"],
                "column_name": finding["column_name"],
                "occurrence_count": finding["occurrence_count"],
                "status": finding["status"],
                "code": code,
                "title": definition.title if definition else None,
                "acceptable": definition.acceptable if definition else True,
                "blocking": finding["id"] in blocking_ids,
                "resolution": None
                if finding["decision"] is None
                else {
                    "decision": finding["decision"],
                    "rationale": finding["rationale"],
                    "decided_by": finding["decided_by"],
                    "decided_at": finding["decided_at"],
                },
            }
        )
    # V14.6a: one database policy (purpose, retention, checksums, approvals,
    # blockers, target) decides training eligibility.
    training_eligible = bool(connection.execute(
        text("""
            SELECT NOT EXISTS (
                SELECT 1 FROM ml_external_training_blockers(
                    :id, (SELECT organization_id FROM ml_external_dataset_version WHERE id = :id))
            )
        """),
        {"id": row["id"]},
    ).scalar_one()) if row["status"] == "approved" else False
    return {
        "id": row["id"],
        "asset_id": row["asset_id"],
        "name": row["name"],
        "version_no": row["version_no"],
        "dataset_mode": row["dataset_mode"],
        "status": row["status"],
        "training_eligible": training_eligible,
        "target_column": row["target_column"],
        "row_count": row["row_count"],
        "column_count": row["column_count"],
        "missing_cell_count": row["missing_cell_count"],
        "duplicate_row_count": row["duplicate_row_count"],
        "profiler_version": row["profiler_version"],
        "report_format": summary.get("report_format"),
        "detector_ruleset": summary.get("detector_ruleset"),
        "profile_checksum": row["profile_checksum"],
        "failure_code": failure_code,
        "created_at": row["created_at"],
        "profiled_at": row["profiled_at"],
        "policy": policy,
        "columns": columns,
        "findings": findings,
    }


# ------------------------------------------------------------------- job creation


def _expire_stale_jobs(connection: Connection, settings: Settings) -> None:
    stale = connection.execute(
        text(
            """
            UPDATE ml_dataset_validation_job
            SET status = 'error', failure_code = 'job.stale', completed_at = clock_timestamp()
            WHERE status IN ('queued', 'running')
              AND created_at < clock_timestamp() - make_interval(mins => :minutes)
            RETURNING asset_id, asset_status_before::text AS asset_status_before
            """
        ),
        {"minutes": settings.ml_profile_job_stale_minutes},
    ).mappings().all()
    for job in stale:
        connection.execute(
            text(
                """
                UPDATE ml_dataset_asset
                SET status = CAST(:status AS ml_ingestion_status)
                WHERE id = :id AND status = 'validating'
                """
            ),
            {"id": job["asset_id"], "status": job["asset_status_before"]},
        )


def create_validation_job(
    connection: Connection,
    *,
    user: AuthenticatedUser,
    asset_id: UUID,
    dataset_name: str,
    settings: Settings,
    correlation_id: str,
    target_column: str | None = None,
) -> tuple[UUID, bool]:
    """Create or return the effective job for an asset. Returns (job_id, created)."""
    # Serializes job creation across API processes: capacity check, stale
    # cleanup and insert happen atomically.
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": _JOB_CREATION_LOCK},
    )
    asset = connection.execute(
        text(
            """
            SELECT id, asset_format::text AS asset_format, status::text AS status
            FROM ml_dataset_asset
            WHERE id = :id AND organization_id = :organization_id
            FOR UPDATE
            """
        ),
        {"id": asset_id, "organization_id": user.organization_id},
    ).mappings().one_or_none()
    if asset is None:
        raise not_found("asset")

    _expire_stale_jobs(connection, settings)

    existing = connection.execute(
        text(
            """
            SELECT id, dataset_name, target_column FROM ml_dataset_validation_job
            WHERE asset_id = :asset_id AND profiler_version = :profiler_version
              AND status IN ('queued', 'running', 'completed') AND based_on_version_id IS NULL
            """
        ),
        {"asset_id": asset_id, "profiler_version": PROFILER_VERSION},
    ).mappings().one_or_none()
    if existing is not None:
        if existing["dataset_name"] != dataset_name or existing["target_column"] != target_column:
            raise ProblemException(
                status=409,
                code="ml.dataset.validation_job_exists",
                title="Validation job already exists",
                detail="This asset already has a validation job for the current profiler with a different dataset name or target column",
            )
        return existing["id"], False

    return _enqueue_job(
        connection,
        user=user,
        asset=asset,
        dataset_name=dataset_name,
        target_column=target_column,
        settings=settings,
        correlation_id=correlation_id,
        based_on_version_id=None,
    ), True


def _enqueue_job(
    connection: Connection,
    *,
    user: AuthenticatedUser,
    asset,
    dataset_name: str,
    target_column: str | None,
    settings: Settings,
    correlation_id: str,
    based_on_version_id: UUID | None,
) -> UUID:
    """Insert a queued job for a locked asset (format, state and capacity checked here)."""
    asset_id = asset["id"]
    if asset["asset_format"] not in PROFILE_READY_FORMATS:
        raise ProblemException(
            status=422,
            code="ml.dataset.format_not_ready",
            title="Dataset format not ready for validation",
            detail="Validation is currently available for CSV, JSON and NDJSON assets only",
        )
    # Re-read after stale cleanup, which may have restored the status.
    status = connection.execute(
        text("SELECT status::text FROM ml_dataset_asset WHERE id = :id"), {"id": asset_id}
    ).scalar_one()
    if status not in _REVALIDATABLE:
        raise ProblemException(
            status=409,
            code="ml.dataset.asset_state_invalid",
            title="Dataset asset cannot be validated",
            detail=f"Assets in status {status} cannot be validated",
        )

    active = connection.execute(
        text("SELECT count(*) FROM ml_dataset_validation_job WHERE status IN ('queued', 'running')")
    ).scalar_one()
    if active >= settings.ml_profile_max_concurrent_jobs:
        raise ProblemException(
            status=429,
            code="ml.dataset.validation_capacity",
            title="Validation capacity reached",
            detail="Another dataset validation is in progress; retry later",
        )

    job_id = uuid4()
    connection.execute(
        text(
            """
            INSERT INTO ml_dataset_validation_job (
                id, organization_id, asset_id, dataset_name, target_column, status,
                profiler_version, max_rows, asset_status_before, requested_by, based_on_version_id
            ) VALUES (
                :id, :organization_id, :asset_id, :dataset_name, :target_column, 'queued',
                :profiler_version, :max_rows, CAST(:asset_status_before AS ml_ingestion_status),
                :requested_by, :based_on_version_id
            )
            """
        ),
        {
            "id": job_id,
            "organization_id": user.organization_id,
            "asset_id": asset_id,
            "dataset_name": dataset_name,
            "target_column": target_column,
            "profiler_version": PROFILER_VERSION,
            "max_rows": settings.ml_profile_max_rows,
            "asset_status_before": status,
            "requested_by": user.id,
            "based_on_version_id": based_on_version_id,
        },
    )
    connection.execute(
        text("UPDATE ml_dataset_asset SET status = 'validating' WHERE id = :id"),
        {"id": asset_id},
    )
    details = {
        "asset_id": str(asset_id),
        "profiler_version": PROFILER_VERSION,
        "max_rows": settings.ml_profile_max_rows,
        "asset_status_before": status,
        "target_column_set": target_column is not None,
    }
    if based_on_version_id is not None:
        details["based_on_version_id"] = str(based_on_version_id)
    append_audit(
        connection,
        user=user,
        action="ml.external_datasets.validation_job.reprofile"
        if based_on_version_id is not None
        else "ml.external_datasets.validation_job.create",
        object_type="ml_dataset_validation_job",
        object_id=job_id,
        result="success",
        correlation_id=correlation_id,
        details=details,
    )
    return job_id


_REPROFILE_BASE_STATUSES = frozenset({"profiled", "review_required", "approved", "rejected"})


def create_reprofile_job(
    connection: Connection,
    *,
    user: AuthenticatedUser,
    base_version_id: UUID,
    dataset_name: str,
    target_column: str,
    settings: Settings,
    correlation_id: str,
) -> tuple[UUID, bool]:
    """Re-profile the quarantined bytes of an existing version's asset into a NEW version.

    The base version is only read. The new version gets its own profile, findings,
    checksum and review history; provenance, finding resolutions, submission and
    approvals are never copied. Returns (job_id, created).
    """
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": _JOB_CREATION_LOCK},
    )
    base = connection.execute(
        text(
            """
            SELECT v.id, v.asset_id, v.status::text AS status, v.target_column
            FROM ml_external_dataset_version v
            WHERE v.id = :id AND v.organization_id = :organization_id
            """
        ),
        {"id": base_version_id, "organization_id": user.organization_id},
    ).mappings().one_or_none()
    if base is None:
        raise not_found("version")
    asset = connection.execute(
        text(
            """
            SELECT id, asset_format::text AS asset_format, status::text AS status
            FROM ml_dataset_asset
            WHERE id = :id AND organization_id = :organization_id
            FOR UPDATE
            """
        ),
        {"id": base["asset_id"], "organization_id": user.organization_id},
    ).mappings().one()

    _expire_stale_jobs(connection, settings)

    if base["status"] not in _REPROFILE_BASE_STATUSES:
        raise ProblemException(
            status=409,
            code="ml.dataset.reprofile_base_invalid",
            title="Dataset version cannot be re-profiled",
            detail="Only profiled, review-required, approved or rejected versions can be re-profiled",
        )
    profiled = connection.execute(
        text(
            """
            SELECT source_name, normalized_name FROM ml_dataset_column
            WHERE dataset_version_id = :id AND :target IN (source_name, normalized_name)
            ORDER BY (source_name = :target) DESC LIMIT 1
            """
        ),
        {"id": base["id"], "target": target_column},
    ).mappings().one_or_none()
    if profiled is None:
        raise ProblemException(
            status=422,
            code="ml.dataset.reprofile_target_unknown",
            title="Target column not found",
            detail="The target column is not a profiled column of the base version",
        )
    # The profiler matches the target against the file header: store the source name.
    target_column = profiled["source_name"]
    if base["target_column"] is not None and base["target_column"] in (
        profiled["source_name"], profiled["normalized_name"]
    ):
        raise ProblemException(
            status=409,
            code="ml.dataset.reprofile_target_unchanged",
            title="Target column unchanged",
            detail="The base version was already profiled with this target column",
        )

    existing = connection.execute(
        text(
            """
            SELECT id, dataset_name FROM ml_dataset_validation_job
            WHERE based_on_version_id = :base AND profiler_version = :profiler_version
              AND target_column = :target AND status IN ('queued', 'running', 'completed')
            """
        ),
        {"base": base["id"], "profiler_version": PROFILER_VERSION, "target": target_column},
    ).mappings().one_or_none()
    if existing is not None:
        if existing["dataset_name"] != dataset_name:
            raise ProblemException(
                status=409,
                code="ml.dataset.validation_job_exists",
                title="Validation job already exists",
                detail="This version was already re-profiled with this target column under another dataset name",
            )
        return existing["id"], False
    if connection.execute(
        text(
            "SELECT EXISTS (SELECT 1 FROM ml_dataset_validation_job "
            "WHERE asset_id = :id AND status IN ('queued', 'running'))"
        ),
        {"id": asset["id"]},
    ).scalar_one():
        raise ProblemException(
            status=409,
            code="ml.dataset.validation_job_active",
            title="Validation in progress",
            detail="Another validation of this dataset file is in progress; retry later",
        )

    return _enqueue_job(
        connection,
        user=user,
        asset=asset,
        dataset_name=dataset_name,
        target_column=target_column,
        settings=settings,
        correlation_id=correlation_id,
        based_on_version_id=base["id"],
    ), True


# ------------------------------------------------------------------ job execution


def _persist_outcome(
    connection: Connection,
    *,
    organization_id: UUID,
    created_by: UUID,
    asset_id: UUID,
    name: str,
    outcome: ProfileOutcome,
    target_column: str | None = None,
) -> UUID:
    connection.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:key))"),
        {"key": f"aegis.ml.dataset_version:{organization_id}:{name}"},
    )
    version_no = connection.execute(
        text(
            """
            SELECT COALESCE(MAX(version_no), 0) + 1
            FROM ml_external_dataset_version
            WHERE organization_id = :organization_id AND name = :name
            """
        ),
        {"organization_id": organization_id, "name": name},
    ).scalar_one()
    version_id = uuid4()
    connection.execute(
        text(
            """
            INSERT INTO ml_external_dataset_version (
                id, organization_id, asset_id, name, version_no, dataset_mode,
                status, target_column, row_count, column_count, normalized_checksum, created_by
            ) VALUES (
                :id, :organization_id, :asset_id, :name, :version_no, 'external',
                CAST(:status AS ml_ingestion_status), :target_column, :row_count, :column_count,
                :checksum, :created_by
            )
            """
        ),
        {
            "id": version_id,
            "organization_id": organization_id,
            "asset_id": asset_id,
            "name": name,
            "version_no": version_no,
            "status": outcome.status,
            "target_column": target_column,
            "row_count": outcome.row_count,
            "column_count": outcome.column_count,
            "checksum": outcome.checksum,
            "created_by": created_by,
        },
    )
    if outcome.summary is not None:
        connection.execute(
            text(
                """
                INSERT INTO ml_dataset_profile (
                    id, dataset_version_id, profiler_version, summary,
                    missing_cell_count, duplicate_row_count, checksum
                ) VALUES (
                    :id, :version_id, :profiler_version, CAST(:summary AS jsonb),
                    :missing_cell_count, :duplicate_row_count, :checksum
                )
                """
            ),
            {
                "id": uuid4(),
                "version_id": version_id,
                "profiler_version": outcome.summary["profiler_version"],
                "summary": json.dumps(outcome.summary, ensure_ascii=False, sort_keys=True),
                "missing_cell_count": outcome.summary["missing_cell_count"],
                "duplicate_row_count": outcome.summary["duplicate_row_count"],
                "checksum": outcome.checksum,
            },
        )
    for column in outcome.columns:
        connection.execute(
            text(
                """
                INSERT INTO ml_dataset_column (
                    id, dataset_version_id, ordinal_no, source_name, normalized_name,
                    inferred_type, column_role, nullable, sensitivity
                ) VALUES (
                    :id, :version_id, :ordinal_no, :source_name, :normalized_name,
                    :inferred_type, :column_role, :nullable, :sensitivity
                )
                """
            ),
            {
                "id": uuid4(),
                "version_id": version_id,
                "ordinal_no": column.ordinal_no,
                "source_name": column.source_name,
                "normalized_name": column.normalized_name,
                "inferred_type": column.inferred_type,
                "column_role": column.column_role,
                "nullable": column.nullable,
                "sensitivity": column.sensitivity,
            },
        )
    for finding in outcome.findings:
        connection.execute(
            text(
                """
                INSERT INTO ml_data_finding (
                    id, dataset_version_id, finding_type, severity, column_name,
                    location_document, occurrence_count, value_fingerprint
                ) VALUES (
                    :id, :version_id, :finding_type, CAST(:severity AS ml_finding_severity),
                    :column_name, CAST(:location_document AS jsonb), :occurrence_count,
                    :value_fingerprint
                )
                """
            ),
            {
                "id": uuid4(),
                "version_id": version_id,
                "finding_type": finding.finding_type,
                "severity": finding.severity,
                "column_name": finding.column_name,
                "location_document": json.dumps(finding.location_document, ensure_ascii=False),
                "occurrence_count": finding.occurrence_count,
                "value_fingerprint": finding.value_fingerprint,
            },
        )
    return version_id


def _fail_job(context: JobContext, code: str) -> None:
    with get_engine().begin() as connection:
        failed = connection.execute(
            text(
                """
                UPDATE ml_dataset_validation_job
                SET status = 'error', failure_code = :code, completed_at = clock_timestamp()
                WHERE id = :id AND organization_id = :organization_id AND status = 'running'
                RETURNING asset_id, asset_status_before::text AS asset_status_before
                """
            ),
            {"id": context.job_id, "organization_id": context.user.organization_id, "code": code},
        ).mappings().one_or_none()
        if failed is None:
            return
        connection.execute(
            text(
                """
                UPDATE ml_dataset_asset
                SET status = CAST(:status AS ml_ingestion_status)
                WHERE id = :id AND status = 'validating'
                """
            ),
            {"id": failed["asset_id"], "status": failed["asset_status_before"]},
        )
        append_audit(
            connection,
            user=context.user,
            action="ml.external_datasets.validation_job.error",
            object_type="ml_dataset_validation_job",
            object_id=context.job_id,
            result="failed",
            correlation_id=context.correlation_id,
            details={"asset_id": str(failed["asset_id"]), "failure_code": code},
        )


def run_validation_job(context: JobContext, settings: Settings) -> None:
    """Execute a queued job. Safe to call more than once: only one caller claims it."""
    with get_engine().begin() as connection:
        job = connection.execute(
            text(
                """
                UPDATE ml_dataset_validation_job j
                SET status = 'running', started_at = clock_timestamp()
                FROM ml_dataset_asset a
                WHERE j.id = :id AND j.organization_id = :organization_id
                  AND j.status = 'queued' AND a.id = j.asset_id
                RETURNING j.asset_id, j.dataset_name, j.target_column, j.max_rows, a.storage_key,
                          a.asset_format::text AS asset_format, a.sha256
                """
            ),
            {"id": context.job_id, "organization_id": context.user.organization_id},
        ).mappings().one_or_none()
    if job is None:
        return

    try:
        path = resolve_quarantined_path(settings.ml_dataset_quarantine_root, job["storage_key"])
        verify_quarantined_file(path, job["sha256"])
        outcome = profile_quarantined_file(
            path,
            job["asset_format"],
            max_rows=job["max_rows"],
            distinct_budget=settings.ml_profile_distinct_budget,
            fingerprint_key=settings.ml_fingerprint_key(),
            target_column=job["target_column"],
        )
        with get_engine().begin() as connection:
            connection.execute(
                text("SELECT id FROM ml_dataset_asset WHERE id = :id FOR UPDATE"),
                {"id": job["asset_id"]},
            )
            still_running = connection.execute(
                text(
                    """
                    SELECT status FROM ml_dataset_validation_job
                    WHERE id = :id FOR UPDATE
                    """
                ),
                {"id": context.job_id},
            ).scalar_one()
            if still_running != "running":
                return  # expired as stale meanwhile; discard the late result
            version_id = _persist_outcome(
                connection,
                organization_id=context.user.organization_id,
                created_by=context.user.id,
                asset_id=job["asset_id"],
                name=job["dataset_name"],
                outcome=outcome,
                target_column=job["target_column"],
            )
            connection.execute(
                text(
                    """
                    UPDATE ml_dataset_asset
                    SET status = CAST(:status AS ml_ingestion_status), scanned_at = clock_timestamp()
                    WHERE id = :id
                    """
                ),
                {"id": job["asset_id"], "status": outcome.status},
            )
            connection.execute(
                text(
                    """
                    UPDATE ml_dataset_validation_job
                    SET status = 'completed', outcome = :outcome, failure_code = :failure_code,
                        dataset_version_id = :version_id, completed_at = clock_timestamp()
                    WHERE id = :id
                    """
                ),
                {
                    "id": context.job_id,
                    "outcome": outcome.status,
                    "failure_code": outcome.failure_code,
                    "version_id": version_id,
                },
            )
            append_audit(
                connection,
                user=context.user,
                action="ml.external_datasets.validation_job.complete",
                object_type="ml_dataset_validation_job",
                object_id=context.job_id,
                result="failed" if outcome.status == "failed" else "success",
                correlation_id=context.correlation_id,
                before_hash=job["sha256"].strip(),
                after_hash=outcome.checksum,
                details={
                    "asset_id": str(job["asset_id"]),
                    "dataset_version_id": str(version_id),
                    "outcome": outcome.status,
                    "finding_count": len(outcome.findings),
                    "failure_code": outcome.failure_code,
                },
            )
    except QuarantineAccessError as exc:
        _fail_job(context, exc.code)
    except Exception as exc:  # noqa: BLE001 - job must never stay running
        # Only the exception type is logged: messages may carry SQL parameters.
        logger.error("validation job %s failed: %s", context.job_id, type(exc).__name__)
        _fail_job(context, "job.internal_error")

