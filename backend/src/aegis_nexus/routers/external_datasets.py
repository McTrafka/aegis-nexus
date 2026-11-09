from __future__ import annotations

from datetime import datetime
import json
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.external_dataset_profiling import (
    PROFILE_READY_FORMATS,
    ProfileOutcome,
    QuarantineAccessError,
    profile_quarantined_file,
    resolve_quarantined_path,
    verify_quarantined_file,
)
from aegis_nexus.external_dataset_storage import AssetUploadError, stage_upload
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.settings import get_settings


router = APIRouter(prefix="/ml/external-datasets", tags=["External ML datasets"])

ExternalDatasetUploader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_DATASET_UPLOAD)),
]
ExternalDatasetValidator = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_DATASET_VALIDATE)),
]
ExternalDatasetReader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_DATASET_READ)),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExternalDatasetAssetRead(StrictModel):
    id: UUID
    original_filename: str
    asset_format: Literal["csv", "json", "ndjson", "parquet", "xlsx"]
    declared_media_type: str | None
    detected_media_type: str
    byte_size: int
    sha256: str
    status: Literal["quarantined"]
    created_at: datetime


class ExternalDatasetProfileCreate(StrictModel):
    name: str = Field(min_length=1, max_length=200)

    @field_validator("name")
    @classmethod
    def _name_is_meaningful(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped or any(ord(character) < 32 for character in stripped):
            raise ValueError("name must contain visible characters and no control characters")
        return stripped


class ExternalDatasetColumnRead(StrictModel):
    ordinal_no: int
    source_name: str
    normalized_name: str
    inferred_type: Literal["string", "integer", "number", "boolean", "date", "datetime"]
    column_role: Literal["feature", "target", "identifier", "group", "ignored"]
    nullable: bool
    sensitivity: Literal["none", "personal", "secret", "restricted"]
    missing_count: int
    missing_ratio: float
    distinct_count_lower_bound: int
    distinct_count_capped: bool


class ExternalDatasetFindingRead(StrictModel):
    id: UUID
    finding_type: Literal[
        "personal_data", "secret", "duplicate", "missing_value",
        "schema", "quality", "target_leakage",
    ]
    severity: Literal["info", "warning", "critical"]
    column_name: str | None
    occurrence_count: int
    status: Literal["open", "accepted", "resolved", "false_positive"]
    code: str | None


class ExternalDatasetVersionRead(StrictModel):
    id: UUID
    asset_id: UUID
    name: str
    version_no: int
    dataset_mode: Literal["external"]
    status: Literal["profiled", "review_required", "failed"]
    training_eligible: Literal[False]
    row_count: int | None
    column_count: int | None
    missing_cell_count: int | None
    duplicate_row_count: int | None
    profiler_version: str | None
    profile_checksum: str | None
    failure_code: str | None
    created_at: datetime
    profiled_at: datetime | None
    columns: list[ExternalDatasetColumnRead]
    findings: list[ExternalDatasetFindingRead]


def _problem(error: AssetUploadError) -> ProblemException:
    return ProblemException(
        status=error.status,
        code=error.code,
        title=error.title,
        detail=error.detail,
    )


def _asset(connection, asset_id: UUID, user: AuthenticatedUser):
    row = connection.execute(
        text(
            """
            SELECT id, original_filename, asset_format::text AS asset_format,
                   declared_media_type, detected_media_type, byte_size,
                   sha256, status::text AS status, created_at
            FROM ml_dataset_asset
            WHERE id = :id AND organization_id = :organization_id
            """
        ),
        {"id": asset_id, "organization_id": user.organization_id},
    ).mappings().one_or_none()
    if row is None:
        raise ProblemException(
            status=404,
            code="ml.dataset.asset_not_found",
            title="Dataset asset not found",
            detail="The requested external dataset asset was not found",
        )
    return row


@router.post("/uploads", response_model=ExternalDatasetAssetRead, status_code=201)
async def upload_external_dataset(
    request: Request,
    user: ExternalDatasetUploader,
    file: Annotated[UploadFile, File(description="CSV, JSON, NDJSON, Parquet or XLSX dataset")],
) -> ExternalDatasetAssetRead:
    validate_csrf(request, user)
    settings = get_settings()
    asset_id = uuid4()
    declared_media_type = file.content_type
    try:
        staged = await stage_upload(
            file,
            root=settings.ml_dataset_quarantine_root,
            asset_id=asset_id,
            max_bytes=settings.ml_dataset_max_bytes,
        )
    except AssetUploadError as exc:
        raise _problem(exc) from exc

    stored_path = settings.ml_dataset_quarantine_root / staged.storage_key
    try:
        with get_engine().begin() as connection:
            created = connection.execute(
                text(
                    """
                    INSERT INTO ml_dataset_asset (
                        id, organization_id, original_filename, storage_key,
                        asset_format, declared_media_type, detected_media_type,
                        byte_size, sha256, status, uploaded_by
                    ) VALUES (
                        :id, :organization_id, :original_filename, :storage_key,
                        CAST(:asset_format AS ml_asset_format), :declared_media_type,
                        :detected_media_type, :byte_size, :sha256,
                        'quarantined', :uploaded_by
                    )
                    RETURNING id, original_filename, asset_format::text AS asset_format,
                              declared_media_type, detected_media_type, byte_size,
                              sha256, status::text AS status, created_at
                    """
                ),
                {
                    "id": asset_id,
                    "organization_id": user.organization_id,
                    "original_filename": staged.original_filename,
                    "storage_key": staged.storage_key,
                    "asset_format": staged.asset_format,
                    "declared_media_type": declared_media_type,
                    "detected_media_type": staged.detected_media_type,
                    "byte_size": staged.byte_size,
                    "sha256": staged.content_sha256,
                    "uploaded_by": user.id,
                },
            ).mappings().one()
            append_audit(
                connection,
                user=user,
                action="ml.external_datasets.upload",
                object_type="ml_dataset_asset",
                object_id=asset_id,
                result="success",
                correlation_id=request.state.correlation_id,
                after_hash=staged.content_sha256,
                details={
                    "asset_format": staged.asset_format,
                    "byte_size": staged.byte_size,
                    "status": "quarantined",
                },
            )
    except IntegrityError as exc:
        stored_path.unlink(missing_ok=True)
        raise ProblemException(
            status=409,
            code="ml.dataset.duplicate",
            title="Duplicate dataset",
            detail="An external dataset with the same SHA-256 already exists in this organization",
        ) from exc
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise

    return ExternalDatasetAssetRead(**created)


@router.get("/uploads/{asset_id}", response_model=ExternalDatasetAssetRead)
def get_external_dataset_asset(
    asset_id: UUID,
    user: ExternalDatasetReader,
) -> ExternalDatasetAssetRead:
    with get_engine().connect() as connection:
        row = _asset(connection, asset_id, user)
    return ExternalDatasetAssetRead(**row)


_VERSION_COLUMNS = """
    v.id, v.asset_id, v.name, v.version_no, v.dataset_mode::text AS dataset_mode,
    v.status::text AS status, v.row_count, v.column_count, v.created_at,
    p.profiler_version, p.checksum AS profile_checksum, p.summary,
    p.missing_cell_count, p.duplicate_row_count, p.profiled_at
"""


def _json_document(value: Any) -> dict[str, Any]:
    if value is None:
        return {}
    if isinstance(value, str):
        return json.loads(value)
    return dict(value)


def _version_read(connection, row) -> ExternalDatasetVersionRead:
    summary = _json_document(row["summary"])
    column_stats = {int(item["ordinal_no"]): item for item in summary.get("columns", [])}
    columns = [
        ExternalDatasetColumnRead(
            ordinal_no=column["ordinal_no"],
            source_name=column["source_name"],
            normalized_name=column["normalized_name"],
            inferred_type=column["inferred_type"],
            column_role=column["column_role"],
            nullable=column["nullable"],
            sensitivity=column["sensitivity"],
            missing_count=int(column_stats.get(column["ordinal_no"], {}).get("missing_count", 0)),
            missing_ratio=float(column_stats.get(column["ordinal_no"], {}).get("missing_ratio", 0.0)),
            distinct_count_lower_bound=int(
                column_stats.get(column["ordinal_no"], {}).get("distinct_count_lower_bound", 0)
            ),
            distinct_count_capped=bool(
                column_stats.get(column["ordinal_no"], {}).get("distinct_count_capped", False)
            ),
        )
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
        ).mappings()
    ]
    findings = []
    failure_code = None
    for finding in connection.execute(
        text(
            """
            SELECT id, finding_type, severity::text AS severity, column_name,
                   occurrence_count, status, location_document
            FROM ml_data_finding
            WHERE dataset_version_id = :id
            ORDER BY severity DESC, finding_type, column_name NULLS FIRST, id
            """
        ),
        {"id": row["id"]},
    ).mappings():
        code = _json_document(finding["location_document"]).get("code")
        if row["status"] == "failed" and finding["finding_type"] == "schema" and failure_code is None:
            failure_code = code
        findings.append(
            ExternalDatasetFindingRead(
                id=finding["id"],
                finding_type=finding["finding_type"],
                severity=finding["severity"],
                column_name=finding["column_name"],
                occurrence_count=finding["occurrence_count"],
                status=finding["status"],
                code=code,
            )
        )
    return ExternalDatasetVersionRead(
        id=row["id"],
        asset_id=row["asset_id"],
        name=row["name"],
        version_no=row["version_no"],
        dataset_mode=row["dataset_mode"],
        status=row["status"],
        training_eligible=False,
        row_count=row["row_count"],
        column_count=row["column_count"],
        missing_cell_count=row["missing_cell_count"],
        duplicate_row_count=row["duplicate_row_count"],
        profiler_version=row["profiler_version"],
        profile_checksum=row["profile_checksum"],
        failure_code=failure_code,
        created_at=row["created_at"],
        profiled_at=row["profiled_at"],
        columns=columns,
        findings=findings,
    )


def _version_row(connection, version_id: UUID, user: AuthenticatedUser):
    row = connection.execute(
        text(
            f"""
            SELECT {_VERSION_COLUMNS}
            FROM ml_external_dataset_version v
            LEFT JOIN ml_dataset_profile p ON p.dataset_version_id = v.id
            WHERE v.id = :id AND v.organization_id = :organization_id
            """
        ),
        {"id": version_id, "organization_id": user.organization_id},
    ).mappings().one_or_none()
    if row is None:
        raise ProblemException(
            status=404,
            code="ml.dataset.version_not_found",
            title="Dataset version not found",
            detail="The requested external dataset version was not found",
        )
    return row


def _access_problem(error: QuarantineAccessError) -> ProblemException:
    return ProblemException(
        status=409,
        code=error.code,
        title="Quarantined dataset unavailable",
        detail=error.detail,
    )


def _persist_outcome(
    connection,
    *,
    user: AuthenticatedUser,
    asset_id: UUID,
    name: str,
    outcome: ProfileOutcome,
) -> UUID:
    version_no = connection.execute(
        text(
            """
            SELECT COALESCE(MAX(version_no), 0) + 1
            FROM ml_external_dataset_version
            WHERE organization_id = :organization_id AND name = :name
            """
        ),
        {"organization_id": user.organization_id, "name": name},
    ).scalar_one()
    version_id = uuid4()
    connection.execute(
        text(
            """
            INSERT INTO ml_external_dataset_version (
                id, organization_id, asset_id, name, version_no, dataset_mode,
                status, row_count, column_count, normalized_checksum, created_by
            ) VALUES (
                :id, :organization_id, :asset_id, :name, :version_no, 'external',
                CAST(:status AS ml_ingestion_status), :row_count, :column_count,
                :checksum, :created_by
            )
            """
        ),
        {
            "id": version_id,
            "organization_id": user.organization_id,
            "asset_id": asset_id,
            "name": name,
            "version_no": version_no,
            "status": outcome.status,
            "row_count": outcome.row_count,
            "column_count": outcome.column_count,
            "checksum": outcome.checksum,
            "created_by": user.id,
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


@router.post(
    "/uploads/{asset_id}/profiles",
    response_model=ExternalDatasetVersionRead,
    status_code=201,
)
def profile_external_dataset(
    asset_id: UUID,
    payload: ExternalDatasetProfileCreate,
    request: Request,
    user: ExternalDatasetValidator,
) -> ExternalDatasetVersionRead:
    """Validate and profile a quarantined asset into a new, non-approved dataset version."""
    validate_csrf(request, user)
    settings = get_settings()
    with get_engine().connect() as connection:
        asset = connection.execute(
            text(
                """
                SELECT id, storage_key, asset_format::text AS asset_format,
                       sha256, status::text AS status
                FROM ml_dataset_asset
                WHERE id = :id AND organization_id = :organization_id
                """
            ),
            {"id": asset_id, "organization_id": user.organization_id},
        ).mappings().one_or_none()
    if asset is None:
        raise ProblemException(
            status=404,
            code="ml.dataset.asset_not_found",
            title="Dataset asset not found",
            detail="The requested external dataset asset was not found",
        )
    if asset["status"] != "quarantined":
        raise ProblemException(
            status=409,
            code="ml.dataset.asset_state_invalid",
            title="Dataset asset cannot be profiled",
            detail="Only quarantined dataset assets can be profiled",
        )
    if asset["asset_format"] not in PROFILE_READY_FORMATS:
        raise ProblemException(
            status=422,
            code="ml.dataset.format_not_ready",
            title="Dataset format not ready for profiling",
            detail="Profiling is currently available for CSV, JSON and NDJSON assets",
        )

    try:
        path = resolve_quarantined_path(settings.ml_dataset_quarantine_root, asset["storage_key"])
        verify_quarantined_file(path, asset["sha256"])
    except QuarantineAccessError as exc:
        raise _access_problem(exc) from exc

    outcome = profile_quarantined_file(path, asset["asset_format"])

    try:
        with get_engine().begin() as connection:
            connection.execute(
                text(
                    """
                    SELECT id FROM ml_dataset_asset
                    WHERE id = :id AND organization_id = :organization_id
                    FOR UPDATE
                    """
                ),
                {"id": asset_id, "organization_id": user.organization_id},
            ).one()
            version_id = _persist_outcome(
                connection,
                user=user,
                asset_id=asset_id,
                name=payload.name,
                outcome=outcome,
            )
            connection.execute(
                text(
                    """
                    UPDATE ml_dataset_asset SET scanned_at = clock_timestamp()
                    WHERE id = :id AND organization_id = :organization_id
                    """
                ),
                {"id": asset_id, "organization_id": user.organization_id},
            )
            append_audit(
                connection,
                user=user,
                action="ml.external_datasets.profile",
                object_type="ml_external_dataset_version",
                object_id=version_id,
                result="failed" if outcome.status == "failed" else "success",
                correlation_id=request.state.correlation_id,
                before_hash=asset["sha256"].strip(),
                after_hash=outcome.checksum,
                details={
                    "asset_id": str(asset_id),
                    "status": outcome.status,
                    "finding_count": len(outcome.findings),
                    "failure_code": outcome.failure_code,
                },
            )
            row = _version_row(connection, version_id, user)
            return _version_read(connection, row)
    except IntegrityError as exc:
        raise ProblemException(
            status=409,
            code="ml.dataset.version_conflict",
            title="Dataset version conflict",
            detail="A concurrent profiling request created the same dataset version; retry",
        ) from exc


@router.get(
    "/uploads/{asset_id}/profiles",
    response_model=list[ExternalDatasetVersionRead],
)
def list_external_dataset_profiles(
    asset_id: UUID,
    user: ExternalDatasetReader,
) -> list[ExternalDatasetVersionRead]:
    with get_engine().connect() as connection:
        _asset(connection, asset_id, user)
        rows = connection.execute(
            text(
                f"""
                SELECT {_VERSION_COLUMNS}
                FROM ml_external_dataset_version v
                LEFT JOIN ml_dataset_profile p ON p.dataset_version_id = v.id
                WHERE v.asset_id = :asset_id AND v.organization_id = :organization_id
                ORDER BY v.created_at DESC, v.id
                LIMIT 100
                """
            ),
            {"asset_id": asset_id, "organization_id": user.organization_id},
        ).mappings().all()
        return [_version_read(connection, row) for row in rows]


@router.get("/versions/{version_id}", response_model=ExternalDatasetVersionRead)
def get_external_dataset_version(
    version_id: UUID,
    user: ExternalDatasetReader,
) -> ExternalDatasetVersionRead:
    with get_engine().connect() as connection:
        row = _version_row(connection, version_id, user)
        return _version_read(connection, row)
