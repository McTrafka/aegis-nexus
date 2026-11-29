"""Issue #83: an external dataset version used for the infrastructure model (contract 0.20.0-working).

Project Lead decision 2026-11-29: only the account granted ``dataset_use_grant`` for infrastructure_model
(aegisadmin for the first pilot) may create such an import and commit it. Other administrators get 403.
The readiness read shows the server checks to everyone who may read the dataset; it never returns values.
"""

from __future__ import annotations

from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus import infrastructure_dataset as service
from aegis_nexus.permissions import Permission

router = APIRouter(tags=["External datasets"])

DatasetReader = Annotated[AuthenticatedUser, Depends(require_permission(Permission.ML_EXTERNAL_DATASET_READ))]
ImportUploader = Annotated[AuthenticatedUser, Depends(require_permission(Permission.IMPORT_UPLOAD))]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class InfrastructureRecordCounts(StrictModel):
    component: int = 0
    dependency: int = 0
    business_service: int = 0
    service_component: int = 0


class InfrastructureReadinessCheck(StrictModel):
    code: Literal["schema", "file_sha256", "provenance", "usage_rights", "privacy_findings", "organization"]
    passed: bool
    reasons: list[str] = Field(description="Codes of the failed conditions; never dataset values")


class InfrastructureReadinessRead(StrictModel):
    """Server checks of one dataset version for the purpose infrastructure_model."""

    purpose: Literal["infrastructure_model"]
    records_schema: Literal["infrastructure-records-1.0"]
    dataset_version_id: UUID
    source_sha256: str
    records: InfrastructureRecordCounts | None
    checks: list[InfrastructureReadinessCheck]
    ready: bool = Field(description="All data checks pass")
    granted: bool = Field(description="The current account holds the right to use datasets for infrastructure_model")
    can_import: bool


class ImportFromDatasetCreate(StrictModel):
    dataset_version_id: UUID
    model_name: str | None = Field(default=None, min_length=1, max_length=200)


class ImportFromDatasetCreated(StrictModel):
    import_id: UUID
    format: Literal["json"]
    status: Literal["uploaded"]
    size_bytes: int
    content_sha256: str
    source_dataset_version_id: UUID
    source_sha256: str
    validate_url: str
    preview_url: str


@router.get("/ml/external-datasets/versions/{version_id}/infrastructure-readiness", response_model=InfrastructureReadinessRead)
def get_infrastructure_readiness(version_id: UUID, user: DatasetReader) -> InfrastructureReadinessRead:
    with get_engine().connect() as connection:
        return InfrastructureReadinessRead(**service.readiness(connection, user, version_id))


@router.post("/imports/from-dataset-version", response_model=ImportFromDatasetCreated, status_code=201)
def import_from_dataset_version(payload: ImportFromDatasetCreate, request: Request,
                                user: ImportUploader) -> ImportFromDatasetCreated:
    """Create a regular import (validate -> preview -> commit) from a ready dataset version. Only the account
    granted the use for infrastructure_model: 403 infrastructure_dataset.not_granted otherwise; 409
    infrastructure_dataset.not_ready / 422 infrastructure_dataset.schema_invalid when a check fails; 404 for a
    version of another organization."""
    validate_csrf(request, user)
    return ImportFromDatasetCreated(**service.create_import(user, payload.dataset_version_id, payload.model_name,
                                                            request.state.correlation_id, get_engine()))
