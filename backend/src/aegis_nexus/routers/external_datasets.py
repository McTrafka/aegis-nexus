from __future__ import annotations

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.external_dataset_validation_jobs import (
    JobContext,
    create_validation_job,
    job_row,
    job_rows_for_asset,
    run_validation_job,
    version_details,
    version_row,
    version_rows_for_asset,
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
    status: Literal["quarantined", "validating", "profiled", "review_required", "failed"]
    created_at: datetime


class ExternalDatasetValidationJobCreate(StrictModel):
    dataset_name: str = Field(min_length=1, max_length=200)

    @field_validator("dataset_name")
    @classmethod
    def _name_is_meaningful(cls, value: str) -> str:
        stripped = value.strip()
        if not stripped or any(ord(character) < 32 for character in stripped):
            raise ValueError("dataset_name must contain visible characters and no control characters")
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


class ExternalDatasetValidationJobRead(StrictModel):
    id: UUID
    asset_id: UUID
    dataset_name: str
    status: Literal["queued", "running", "completed", "error"]
    profiler_version: str
    max_rows: int
    outcome: Literal["profiled", "review_required", "failed"] | None
    failure_code: str | None
    dataset_version_id: UUID | None
    training_eligible: Literal[False]
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class ExternalDatasetValidationJobDetail(ExternalDatasetValidationJobRead):
    report: ExternalDatasetVersionRead | None


def _job_read(row) -> ExternalDatasetValidationJobRead:
    return ExternalDatasetValidationJobRead(**dict(row), training_eligible=False)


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



@router.post(
    "/uploads/{asset_id}/validation-jobs",
    response_model=ExternalDatasetValidationJobRead,
    status_code=202,
    responses={200: {"model": ExternalDatasetValidationJobRead, "description": "Existing job returned (idempotent repeat)"}},
)
def create_external_dataset_validation_job(
    asset_id: UUID,
    payload: ExternalDatasetValidationJobCreate,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    user: ExternalDatasetValidator,
) -> ExternalDatasetValidationJobRead:
    """Queue validation and profiling of a quarantined asset.

    Repeating the request returns the existing job for the asset and current
    profiler version with HTTP 200 instead of starting another one.
    """
    validate_csrf(request, user)
    settings = get_settings()
    correlation_id = request.state.correlation_id
    with get_engine().begin() as connection:
        job_id, created = create_validation_job(
            connection,
            user=user,
            asset_id=asset_id,
            dataset_name=payload.dataset_name,
            settings=settings,
            correlation_id=correlation_id,
        )
    with get_engine().connect() as connection:
        row = job_row(connection, job_id, user)
    if created:
        background_tasks.add_task(
            run_validation_job,
            JobContext(job_id=job_id, user=user, correlation_id=correlation_id),
            settings,
        )
    else:
        response.status_code = 200
    response.headers["Location"] = f"/api/v1/ml/external-datasets/validation-jobs/{job_id}"
    if row["status"] in {"queued", "running"}:
        response.headers["Retry-After"] = "2"
    return _job_read(row)


@router.get(
    "/uploads/{asset_id}/validation-jobs",
    response_model=list[ExternalDatasetValidationJobRead],
)
def list_external_dataset_validation_jobs(
    asset_id: UUID,
    user: ExternalDatasetReader,
) -> list[ExternalDatasetValidationJobRead]:
    with get_engine().connect() as connection:
        _asset(connection, asset_id, user)
        return [_job_read(row) for row in job_rows_for_asset(connection, asset_id, user)]


@router.get(
    "/validation-jobs/{job_id}",
    response_model=ExternalDatasetValidationJobDetail,
)
def get_external_dataset_validation_job(
    job_id: UUID,
    response: Response,
    user: ExternalDatasetReader,
) -> ExternalDatasetValidationJobDetail:
    with get_engine().connect() as connection:
        row = job_row(connection, job_id, user)
        report = None
        if row["dataset_version_id"] is not None:
            report = ExternalDatasetVersionRead(
                **version_details(connection, version_row(connection, row["dataset_version_id"], user))
            )
    if row["status"] in {"queued", "running"}:
        response.headers["Retry-After"] = "2"
    return ExternalDatasetValidationJobDetail(**dict(row), training_eligible=False, report=report)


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
        return [
            ExternalDatasetVersionRead(**version_details(connection, row))
            for row in version_rows_for_asset(connection, asset_id, user)
        ]


@router.get("/versions/{version_id}", response_model=ExternalDatasetVersionRead)
def get_external_dataset_version(
    version_id: UUID,
    user: ExternalDatasetReader,
) -> ExternalDatasetVersionRead:
    with get_engine().connect() as connection:
        return ExternalDatasetVersionRead(**version_details(connection, version_row(connection, version_id, user)))
