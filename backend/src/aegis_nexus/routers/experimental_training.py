"""Issue #93: experimental training on an external dataset version under the holder of ``experimental_ml``.

Readiness, the mapping of the holder (created, submitted and approved by the holder alone), training runs
and their results. Every write needs the administrator permission ``ml_external_prep:run`` **and** the
separate right ``experimental_ml`` bound to the account id; other administrators get 403. The training run
needs the server flag ``AEGIS_ML_EXTERNAL_TRAINING_ENABLED`` and the database switch (503 otherwise). The
result is ``experimental_external``: no publication, no inference, no simulation, no risk.
"""

from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import Field

from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.experimental_training import create_holder_mapping, enqueue_run, list_runs, read_run, readiness
from aegis_nexus.permissions import Permission
from aegis_nexus.routers.external_training import (
    Checksum,
    FeatureMappingCreate,
    FeatureMappingRead,
    StrictModel,
    TrainingBlockerRead,
)
from aegis_nexus.settings import get_settings

router = APIRouter(prefix="/ml/external-training", tags=["Experimental external training"])

ExperimentalReader = Annotated[
    AuthenticatedUser, Depends(require_permission(Permission.ML_EXTERNAL_TRAINING_READ)),
]
ExperimentalRunner = Annotated[
    AuthenticatedUser, Depends(require_permission(Permission.ML_EXTERNAL_PREP_RUN)),
]

RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
RunFailureCode = Literal[
    "checksum_drift.mapping", "checksum_drift.profile", "checksum_drift.policy_snapshot",
    "checksum_drift.asset", "checksum_drift.config", "policy.blocked", "mapping.not_approved",
    "mapping.unsupported", "accounting.row_count_mismatch", "accounting.sum_mismatch",
    "schema.header_mismatch", "schema.type_mismatch", "split.group_overlap", "split.min_rows",
    "limits.rows_exceeded", "limits.timeout", "limits.memory", "lease_expired", "internal_error",
    "train.prep_mismatch", "train.degenerate",
]
LABEL_TEXT = "Эксперимент · внешние данные · не проверено"


class ExperimentalReadinessRead(StrictModel):
    dataset_version_id: UUID
    purpose: Literal["experimental_ml"]
    label: Literal["Эксперимент · внешние данные · не проверено"]
    granted: bool = Field(description="The current account holds the separate right experimental_ml")
    experimental_training_enabled: bool = Field(description="Server flag and database switch are both on")
    eligible: bool
    blockers: list[TrainingBlockerRead]
    approved_mapping_id: UUID | None
    preparation_id: UUID | None
    preparation_status: Literal["queued", "running", "succeeded", "failed", "cancelled"] | None
    can_create_mapping: bool
    can_prepare: bool
    can_train: bool


class ExperimentalTrainingRunCreate(StrictModel):
    mapping_id: UUID = Field(description="Approved sole-holder mapping of the dataset version")
    preparation_id: UUID = Field(description="Succeeded preparation of that mapping")
    seed: int = Field(default=20261129, ge=0, le=2_147_483_647, description="Fixes the row order of the fit")
    alpha: Decimal = Field(default=Decimal("1"), ge=Decimal("0.0001"), le=Decimal("1000"),
                           max_digits=12, decimal_places=4, description="Ridge penalty")


class ExperimentalSplitRows(StrictModel):
    train: int = Field(ge=0)
    validation: int = Field(ge=0)
    test: int = Field(ge=0)


class ExperimentalTrainingRunRead(StrictModel):
    id: UUID
    dataset_version_id: UUID
    mapping_id: UUID
    preparation_id: UUID
    status: RunStatus
    validation_status: Literal["experimental_external"] = Field(
        description="Never synthetic_only; the result is not a published model and is used nowhere")
    label: Literal["Эксперимент · внешние данные · не проверено"]
    algorithm: str
    seed: int
    hyperparameters: dict[str, Any]
    metrics: dict[str, Any] | None = Field(description="Aggregates on validation and test only")
    rows: ExperimentalSplitRows | None
    design_width: int | None
    artifact_checksum: str | None
    result_checksum: str | None
    config_checksum: str
    mapping_checksum: str
    policy_snapshot_checksum: str
    asset_sha256: str
    preparation_result_checksum: str
    attempt: int
    max_attempts: int
    failure_code: RunFailureCode | None
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class ExperimentalTrainingRunPage(StrictModel):
    items: list[ExperimentalTrainingRunRead]
    total: int
    limit: int
    offset: int


_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "Dataset version, mapping or training run not found in the organization"},
}


@router.get(
    "/dataset-versions/{version_id}/experimental-readiness",
    response_model=ExperimentalReadinessRead,
    responses=_RESPONSES,
)
def get_experimental_readiness(version_id: UUID, user: ExperimentalReader) -> ExperimentalReadinessRead:
    with get_engine().connect() as connection:
        return ExperimentalReadinessRead(**readiness(connection, user, version_id))


@router.post(
    "/dataset-versions/{version_id}/experimental-mappings",
    response_model=FeatureMappingRead,
    status_code=201,
    responses={**_RESPONSES, 403: {"description": "Not the holder of experimental_ml"},
               409: {"description": "Dataset version not eligible, or a mapping already exists"},
               422: {"description": "Mapping violates the mapping policy"}},
)
def create_experimental_mapping(
    version_id: UUID,
    payload: FeatureMappingCreate,
    request: Request,
    response: Response,
    user: ExperimentalRunner,
) -> FeatureMappingRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        body, etag = create_holder_mapping(
            connection, user=user, version_id=version_id, payload=payload.model_dump(mode="python"),
            correlation_id=request.state.correlation_id,
        )
    response.headers["ETag"] = etag
    response.headers["Location"] = f"/api/v1/ml/external-training/mappings/{body['id']}"
    return FeatureMappingRead(**body)


@router.post(
    "/dataset-versions/{version_id}/training-runs",
    response_model=ExperimentalTrainingRunRead,
    status_code=201,
    responses={**_RESPONSES, 403: {"description": "Not the holder of experimental_ml"},
               409: {"description": "Not eligible, no succeeded preparation, stale snapshot or an active run"},
               503: {"description": "Experimental training is disabled (server flag or database switch)"}},
)
def create_training_run(
    version_id: UUID,
    payload: ExperimentalTrainingRunCreate,
    request: Request,
    response: Response,
    user: ExperimentalRunner,
) -> ExperimentalTrainingRunRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        body = enqueue_run(
            connection, user, get_settings(), version_id=version_id, mapping_id=payload.mapping_id,
            preparation_id=payload.preparation_id, seed=payload.seed, alpha=payload.alpha,
            correlation_id=request.state.correlation_id,
        )
    response.headers["Location"] = f"/api/v1/ml/external-training/training-runs/{body['id']}"
    return ExperimentalTrainingRunRead(**body)


@router.get(
    "/dataset-versions/{version_id}/training-runs",
    response_model=ExperimentalTrainingRunPage,
    responses=_RESPONSES,
)
def list_training_runs(
    version_id: UUID,
    user: ExperimentalReader,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ExperimentalTrainingRunPage:
    with get_engine().connect() as connection:
        return ExperimentalTrainingRunPage(**list_runs(connection, user, version_id, limit=limit, offset=offset))


@router.get("/training-runs/{run_id}", response_model=ExperimentalTrainingRunRead, responses=_RESPONSES)
def get_training_run(run_id: UUID, user: ExperimentalReader) -> ExperimentalTrainingRunRead:
    with get_engine().connect() as connection:
        return ExperimentalTrainingRunRead(**read_run(connection, user, run_id))


__all__ = ["router", "Checksum", "LABEL_TEXT"]
