from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Request, UploadFile
from pydantic import BaseModel, ConfigDict
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.external_dataset_storage import AssetUploadError, stage_upload
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.settings import get_settings


router = APIRouter(prefix="/ml/external-datasets", tags=["External ML datasets"])

ExternalDatasetUploader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_DATASET_UPLOAD)),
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
