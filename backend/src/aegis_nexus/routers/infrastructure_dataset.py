"""Issue #83: approval of an external dataset version for infrastructure_model, and the import from it.

Part of the published contract since 0.20.0-working (additive). The approval is independent of the ML
review of /versions/{version_id}/review-*: an ML approval never permits an infrastructure import.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus import infrastructure_dataset as service
from aegis_nexus.permissions import Permission

router = APIRouter(tags=["External datasets"])

DatasetReader = Annotated[AuthenticatedUser, Depends(require_permission(Permission.ML_EXTERNAL_DATASET_READ))]
DatasetSubmitter = Annotated[AuthenticatedUser, Depends(require_permission(Permission.ML_EXTERNAL_DATASET_VALIDATE))]
DatasetApprover = Annotated[AuthenticatedUser, Depends(require_permission(Permission.ML_EXTERNAL_DATASET_APPROVE))]
ImportUploader = Annotated[AuthenticatedUser, Depends(require_permission(Permission.IMPORT_UPLOAD))]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _visible(value: str, field: str) -> str:
    cleaned = " ".join(value.replace("\r", " ").replace("\n", " ").split())
    if any(ord(ch) < 32 for ch in cleaned):
        raise ValueError(f"{field} contains control characters")
    if len(cleaned) < 10:
        raise ValueError(f"{field} must contain at least 10 visible characters")
    return cleaned


class InfrastructureDecisionCreate(StrictModel):
    decision: Literal["approved", "rejected"]
    rationale: str = Field(min_length=10, max_length=2000)

    @field_validator("rationale")
    @classmethod
    def _rationale(cls, value: str) -> str:
        return _visible(value, "rationale")


class InfrastructureRevocationCreate(StrictModel):
    reason: str = Field(min_length=10, max_length=2000)

    @field_validator("reason")
    @classmethod
    def _reason(cls, value: str) -> str:
        return _visible(value, "reason")


class InfrastructureRecordCounts(StrictModel):
    component: int = 0
    dependency: int = 0
    business_service: int = 0
    service_component: int = 0


class InfrastructureReviewRead(StrictModel):
    id: UUID
    status: Literal["pending", "approved", "rejected", "revoked"]
    submitted_by: UUID
    profile_checksum: str
    source_sha256: str
    records_schema: Literal["infrastructure-records-1.0"]
    summary: InfrastructureRecordCounts
    submitted_at: datetime
    decided_at: datetime | None
    revoked_at: datetime | None
    revoked_by: UUID | None


class InfrastructureDecisionRead(StrictModel):
    id: UUID
    decision: Literal["approved", "rejected"]
    decided_by: UUID
    decided_at: datetime
    profile_checksum: str


class InfrastructureApprovalRead(StrictModel):
    """Approval of one dataset version for the purpose infrastructure_model (independent of ML)."""

    purpose: Literal["infrastructure_model"]
    records_schema: Literal["infrastructure-records-1.0"]
    review: InfrastructureReviewRead | None
    decisions: list[InfrastructureDecisionRead]
    active: bool = Field(description="An approval that permits new imports now (approved, not revoked, current profile and file, no blocking condition)")
    active_review_id: UUID | None
    previous_reviews: int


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
    source_review_id: UUID
    source_sha256: str
    validate_url: str
    preview_url: str


def _read(document: dict[str, Any]) -> InfrastructureApprovalRead:
    return InfrastructureApprovalRead(**document)


@router.get("/ml/external-datasets/versions/{version_id}/infrastructure-approval", response_model=InfrastructureApprovalRead)
def get_infrastructure_approval(version_id: UUID, user: DatasetReader) -> InfrastructureApprovalRead:
    with get_engine().connect() as connection:
        return _read(service.state(connection, user, version_id))


@router.post("/ml/external-datasets/versions/{version_id}/infrastructure-approval/submission", response_model=InfrastructureApprovalRead, status_code=201)
def submit_infrastructure_approval(version_id: UUID, request: Request, user: DatasetSubmitter) -> InfrastructureApprovalRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        return _read(service.submit(connection, user, version_id, request.state.correlation_id))


@router.post("/ml/external-datasets/versions/{version_id}/infrastructure-approval/decisions", response_model=InfrastructureApprovalRead, status_code=201)
def decide_infrastructure_approval(version_id: UUID, payload: InfrastructureDecisionCreate, request: Request,
                                   user: DatasetApprover) -> InfrastructureApprovalRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        return _read(service.decide(connection, user, version_id, payload.decision, payload.rationale,
                                    request.state.correlation_id))


@router.post("/ml/external-datasets/versions/{version_id}/infrastructure-approval/revocation", response_model=InfrastructureApprovalRead, status_code=201)
def revoke_infrastructure_approval(version_id: UUID, payload: InfrastructureRevocationCreate, request: Request,
                                   user: DatasetApprover) -> InfrastructureApprovalRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        return _read(service.revoke(connection, user, version_id, payload.reason, request.state.correlation_id))


@router.post("/imports/from-dataset-version", response_model=ImportFromDatasetCreated, status_code=201)
def import_from_dataset_version(payload: ImportFromDatasetCreate, request: Request,
                                user: ImportUploader) -> ImportFromDatasetCreated:
    """Create a regular import (validate -> preview -> commit) from a dataset version with an active
    approval for infrastructure_model. 409 infrastructure_dataset.not_approved otherwise (an ML-only
    approval does not count); 404 for a version of another organization."""
    validate_csrf(request, user)
    created = service.create_import(user, payload.dataset_version_id, payload.model_name,
                                    request.state.correlation_id, get_engine())
    return ImportFromDatasetCreated(**created)
