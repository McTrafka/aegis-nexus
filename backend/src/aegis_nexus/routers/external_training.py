"""V14.6a external training eligibility and feature mapping API, V14.6b data preparation.

Eligibility, mapping governance and (V14.6b) data-preparation jobs. There are
deliberately no training-job, model, inference or publication endpoints:
external training stays disabled.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.external_training import (
    create_mapping,
    decide_mapping,
    eligibility,
    list_mappings,
    read_mapping,
    submit_mapping,
    update_mapping,
)
from aegis_nexus.ml_prep_jobs import cancel_prep_job, enqueue_prep_job, list_prep_jobs, read_prep_job
from aegis_nexus.permissions import Permission
from aegis_nexus.settings import get_settings


router = APIRouter(prefix="/ml/external-training", tags=["External ML training governance"])

ExternalTrainingReader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_TRAINING_READ)),
]
ExternalMappingEditor = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_MAPPING_EDIT)),
]
ExternalMappingApprover = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_MAPPING_APPROVE)),
]
ExternalPrepRunner = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_PREP_RUN)),
]

Checksum = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _visible(value: str, field: str) -> str:
    stripped = value.strip()
    if not stripped or any(ord(character) < 32 and character not in "\n\t" for character in stripped):
        raise ValueError(f"{field} must contain visible characters and no control characters")
    return stripped


# --------------------------------------------------------------------- request


class NumericTransform(StrictModel):
    kind: Literal["numeric"]
    missing: Literal["median", "mean", "zero"]
    scale: Literal["zscore", "minmax", "none"]
    outliers: Literal["none", "clip", "winsorize"]


class CategoricalTransform(StrictModel):
    kind: Literal["categorical"]
    missing: Literal["category", "mode"]
    max_categories: int = Field(ge=2, le=100)
    min_frequency: int = Field(ge=1, le=100000)


class BooleanTransform(StrictModel):
    kind: Literal["boolean"]
    missing: Literal["false", "true", "category"]


FeatureTransform = Annotated[
    NumericTransform | CategoricalTransform | BooleanTransform,
    Field(discriminator="kind"),
]


class FeatureMappingColumn(StrictModel):
    column: str = Field(min_length=1, max_length=255, description="Normalized column name from the profile")
    role: Literal["feature", "target", "identifier", "group", "time", "ignore"]
    feature_type: Literal["numeric", "categorical", "boolean", "datetime"] | None = None
    transform: FeatureTransform | None = None


class FeatureMappingTarget(StrictModel):
    column: str = Field(min_length=1, max_length=255)
    kind: Literal["binary", "continuous"] = Field(
        description="binary: two-class target with positive_label; continuous: numeric target (score), no label",
    )
    positive_label: Literal["1", "true"] | None = None

    @model_validator(mode="after")
    def _label_matches_kind(self) -> "FeatureMappingTarget":
        if self.kind == "binary" and self.positive_label is None:
            raise ValueError("a binary target needs positive_label")
        if self.kind == "continuous" and self.positive_label is not None:
            raise ValueError("a continuous target has no positive_label")
        return self


class SplitFractions(StrictModel):
    train: int = Field(ge=0, le=100)
    validation: int = Field(ge=0, le=100)
    test: int = Field(ge=0, le=100)


class SplitMinimums(StrictModel):
    train: int = Field(ge=1, le=1_000_000_000)
    validation: int = Field(ge=1, le=1_000_000_000)
    test: int = Field(ge=1, le=1_000_000_000)


class FeatureMappingSplit(StrictModel):
    strategy: Literal["group_time", "group", "time", "random_stratified"]
    fractions_percent: SplitFractions
    embargo_seconds: int = Field(default=0, ge=0, le=31_536_000)
    min_rows: SplitMinimums
    min_positive: SplitMinimums | None = Field(
        default=None, description="Required for binary targets, not allowed for continuous targets",
    )
    dedup: Literal["exact", "none"] = "none"
    justification: str | None = Field(default=None, min_length=20, max_length=2000)

    @field_validator("justification")
    @classmethod
    def _justification_visible(cls, value: str | None) -> str | None:
        return None if value is None else _visible(value, "justification")


class FeatureMappingUpdate(StrictModel):
    feature_schema_version: str = Field(pattern=r"^[a-z0-9][a-z0-9.-]{0,63}$")
    target: FeatureMappingTarget
    split: FeatureMappingSplit
    columns: list[FeatureMappingColumn] = Field(min_length=1, max_length=512)


class FeatureMappingCreate(FeatureMappingUpdate):
    based_on_mapping_id: UUID | None = None


class FeatureMappingDecisionCreate(StrictModel):
    decision: Literal["approve", "reject"]
    rationale: str = Field(min_length=10, max_length=2000)
    mapping_checksum: Checksum
    policy_snapshot_checksum: Checksum

    @field_validator("rationale")
    @classmethod
    def _rationale_visible(cls, value: str) -> str:
        return _visible(value, "rationale")


# -------------------------------------------------------------------- response


class TrainingBlockerRead(StrictModel):
    code: str


class ApprovedMappingSummary(StrictModel):
    id: UUID
    version_no: int
    mapping_checksum: str
    policy_snapshot_checksum: str
    snapshot_valid: bool


class ExternalTrainingEligibilityRead(StrictModel):
    dataset_version_id: UUID
    evaluated_at: datetime
    rule_version: str
    eligible: bool
    blockers: list[TrainingBlockerRead]
    approved_mapping: ApprovedMappingSummary | None
    training_enabled: Literal[False] = Field(description="External training is disabled in V14.6a")
    experimental_training_enabled: bool = Field(
        description="Issue #93: experimental training of the holder of experimental_ml is enabled on this server "
                    "and in the database (both stages of the flag); the two-person path stays without training")


class FeatureMappingDecisionRead(StrictModel):
    id: UUID
    voter_id: UUID
    decision: Literal["approve", "reject"]
    decided_at: datetime


MappingStatus = Literal["draft", "submitted", "approved", "rejected", "superseded", "revoked"]


class FeatureMappingRead(StrictModel):
    id: UUID
    dataset_version_id: UUID
    version_no: int
    based_on_mapping_id: UUID | None
    status: MappingStatus
    row_version: int
    feature_schema_version: str
    split_strategy: Literal["group_time", "group", "time", "random_stratified"]
    target_column: str
    target_kind: Literal["binary", "continuous"]
    positive_label: Literal["1", "true"] | None
    mapping_document: dict[str, Any]
    mapping_checksum: str
    profile_checksum: str
    provenance_checksum: str | None
    policy_snapshot: dict[str, Any] | None
    policy_snapshot_checksum: str | None
    created_by: UUID
    created_at: datetime
    updated_at: datetime
    submitted_by: UUID | None
    submitted_at: datetime | None
    decided_at: datetime | None
    superseded_by: UUID | None
    superseded_at: datetime | None
    revoked_at: datetime | None
    revoked_by: UUID | None
    approval_mode: Literal["two_person", "sole_holder"] = Field(
        description="two_person: two independent approvals (V14.6a); sole_holder: approved by its author, the "
                    "holder of experimental_ml (issue #93)")
    holder_approved_by: UUID | None
    approvals_required: int
    approvals_count: int
    decisions: list[FeatureMappingDecisionRead]


class FeatureMappingSummary(StrictModel):
    id: UUID
    version_no: int
    status: MappingStatus
    row_version: int
    mapping_checksum: str
    split_strategy: str
    created_by: UUID
    created_at: datetime
    submitted_at: datetime | None
    decided_at: datetime | None
    approval_mode: Literal["two_person", "sole_holder"]


class FeatureMappingPage(StrictModel):
    items: list[FeatureMappingSummary]
    total: int
    limit: int
    offset: int


# ------------------------------------------------------------------- endpoints

_MAPPING_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "Mapping or dataset version not found in the organization"},
}


def _with_etag(response: Response, result: tuple[dict[str, Any], str]) -> FeatureMappingRead:
    body, etag = result
    response.headers["ETag"] = etag
    return FeatureMappingRead(**body)


@router.get(
    "/dataset-versions/{version_id}/training-eligibility",
    response_model=ExternalTrainingEligibilityRead,
    responses=_MAPPING_RESPONSES,
)
def get_external_training_eligibility(version_id: UUID, user: ExternalTrainingReader) -> ExternalTrainingEligibilityRead:
    with get_engine().connect() as connection:
        return ExternalTrainingEligibilityRead(**eligibility(connection, user, version_id))


@router.post(
    "/dataset-versions/{version_id}/mappings",
    response_model=FeatureMappingRead,
    status_code=201,
    responses={**_MAPPING_RESPONSES, 409: {"description": "Dataset version not eligible"},
               422: {"description": "Mapping violates the mapping policy"}},
)
def create_feature_mapping(
    version_id: UUID,
    payload: FeatureMappingCreate,
    request: Request,
    response: Response,
    user: ExternalMappingEditor,
) -> FeatureMappingRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        result = create_mapping(
            connection, user=user, version_id=version_id, payload=payload.model_dump(mode="python"),
            correlation_id=request.state.correlation_id,
        )
    response.headers["Location"] = f"/api/v1/ml/external-training/mappings/{result[0]['id']}"
    return _with_etag(response, result)


@router.get(
    "/dataset-versions/{version_id}/mappings",
    response_model=FeatureMappingPage,
    responses=_MAPPING_RESPONSES,
)
def list_feature_mappings(
    version_id: UUID,
    user: ExternalTrainingReader,
    status: Annotated[MappingStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> FeatureMappingPage:
    with get_engine().connect() as connection:
        return FeatureMappingPage(**list_mappings(
            connection, user, version_id, status=status, limit=limit, offset=offset,
        ))


@router.get("/mappings/{mapping_id}", response_model=FeatureMappingRead, responses=_MAPPING_RESPONSES)
def get_feature_mapping(mapping_id: UUID, response: Response, user: ExternalTrainingReader) -> FeatureMappingRead:
    with get_engine().connect() as connection:
        return _with_etag(response, read_mapping(connection, user, mapping_id))


@router.put(
    "/mappings/{mapping_id}",
    response_model=FeatureMappingRead,
    responses={**_MAPPING_RESPONSES, 412: {"description": "Stale ETag"},
               428: {"description": "If-Match required"}, 422: {"description": "Mapping violates the mapping policy"}},
)
def update_feature_mapping(
    mapping_id: UUID,
    payload: FeatureMappingUpdate,
    request: Request,
    response: Response,
    user: ExternalMappingEditor,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> FeatureMappingRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        result = update_mapping(
            connection, user=user, mapping_id=mapping_id, payload=payload.model_dump(mode="python"),
            if_match=if_match, correlation_id=request.state.correlation_id,
        )
    return _with_etag(response, result)


@router.post(
    "/mappings/{mapping_id}/submission",
    response_model=FeatureMappingRead,
    responses={**_MAPPING_RESPONSES, 412: {"description": "Stale ETag"},
               428: {"description": "If-Match required"}, 409: {"description": "Not eligible or wrong state"}},
)
def submit_feature_mapping(
    mapping_id: UUID,
    request: Request,
    response: Response,
    user: ExternalMappingEditor,
    if_match: Annotated[str | None, Header(alias="If-Match")] = None,
) -> FeatureMappingRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        result = submit_mapping(
            connection, user=user, mapping_id=mapping_id, if_match=if_match,
            correlation_id=request.state.correlation_id,
        )
    return _with_etag(response, result)


@router.post(
    "/mappings/{mapping_id}/decisions",
    response_model=FeatureMappingRead,
    status_code=201,
    responses={**_MAPPING_RESPONSES, 409: {"description": "Duplicate decision, wrong state or checksum mismatch"}},
)
def decide_feature_mapping(
    mapping_id: UUID,
    payload: FeatureMappingDecisionCreate,
    request: Request,
    response: Response,
    user: ExternalMappingApprover,
) -> FeatureMappingRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        result = decide_mapping(
            connection, user=user, mapping_id=mapping_id, decision=payload.decision,
            rationale=payload.rationale, mapping_checksum_value=payload.mapping_checksum,
            snapshot_checksum_value=payload.policy_snapshot_checksum,
            correlation_id=request.state.correlation_id,
        )
    return _with_etag(response, result)



# ------------------------------------------------------- V14.6b data preparation

PrepJobStatus = Literal["queued", "running", "succeeded", "failed", "cancelled"]
PrepFailureCode = Literal[
    "checksum_drift.mapping", "checksum_drift.profile", "checksum_drift.policy_snapshot",
    "checksum_drift.asset", "checksum_drift.config", "policy.blocked", "mapping.not_approved",
    "mapping.unsupported", "accounting.row_count_mismatch", "accounting.sum_mismatch",
    "schema.header_mismatch", "schema.type_mismatch", "split.group_overlap", "split.min_rows",
    "limits.rows_exceeded", "limits.timeout", "limits.memory", "lease_expired", "internal_error",
]


class PrepJobCreate(StrictModel):
    mapping_id: UUID = Field(description="Approved feature mapping of the dataset version")


class PrepSplitRows(StrictModel):
    train: int = Field(ge=0)
    validation: int = Field(ge=0)
    test: int = Field(ge=0)


class PrepSplitGroups(StrictModel):
    total: int = Field(ge=0)
    train: int = Field(ge=0)
    validation: int = Field(ge=0)
    test: int = Field(ge=0)


class PrepResult(StrictModel):
    """Aggregates and checksums only: no dataset values, identifiers or group values."""

    rows_read: int = Field(ge=0)
    rows: PrepSplitRows
    excluded: dict[str, int]
    groups: PrepSplitGroups
    group_overlap: Literal[0]
    design_width: int = Field(ge=0)
    levels_per_categorical: dict[str, int]
    split_checksum: Checksum
    preprocessing_checksum: Checksum
    config_checksum: Checksum
    result_checksum: Checksum


class PrepJobRead(StrictModel):
    id: UUID
    kind: Literal["prepare"] = Field(description="Data preparation only; no model is trained")
    dataset_version_id: UUID
    mapping_id: UUID
    status: PrepJobStatus
    attempt: int
    max_attempts: int
    mapping_checksum: str
    profile_checksum: str
    policy_snapshot_checksum: str
    asset_sha256: str
    config_checksum: str
    result: PrepResult | None
    result_checksum: str | None
    failure_code: PrepFailureCode | None
    requested_by: UUID
    created_at: datetime
    updated_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class PrepJobPage(StrictModel):
    items: list[PrepJobRead]
    total: int
    limit: int
    offset: int


_PREP_RESPONSES: dict[int | str, dict[str, Any]] = {
    404: {"description": "Prepare job, mapping or dataset version not found in the organization"},
}


@router.post(
    "/dataset-versions/{version_id}/preparations",
    response_model=PrepJobRead,
    status_code=201,
    responses={**_PREP_RESPONSES,
               403: {"description": "Not an administrator, or the preparation worker is disabled"},
               409: {"description": "Not approved, unsupported, not eligible, stale policy snapshot "
                                    "or an active prepare job exists"}},
)
def create_preparation(
    version_id: UUID,
    payload: PrepJobCreate,
    request: Request,
    response: Response,
    user: ExternalPrepRunner,
) -> PrepJobRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        body = enqueue_prep_job(
            connection, user, get_settings(), version_id=version_id, mapping_id=payload.mapping_id,
            correlation_id=request.state.correlation_id,
        )
    response.headers["Location"] = f"/api/v1/ml/external-training/preparations/{body['id']}"
    return PrepJobRead(**body)


@router.get(
    "/dataset-versions/{version_id}/preparations",
    response_model=PrepJobPage,
    responses=_PREP_RESPONSES,
)
def list_preparations(
    version_id: UUID,
    user: ExternalTrainingReader,
    status: Annotated[PrepJobStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PrepJobPage:
    with get_engine().connect() as connection:
        return PrepJobPage(**list_prep_jobs(connection, user, version_id, status=status, limit=limit, offset=offset))


@router.get("/preparations/{job_id}", response_model=PrepJobRead, responses=_PREP_RESPONSES)
def get_preparation(job_id: UUID, user: ExternalTrainingReader) -> PrepJobRead:
    with get_engine().connect() as connection:
        return PrepJobRead(**read_prep_job(connection, user, job_id))


@router.post(
    "/preparations/{job_id}/cancel",
    response_model=PrepJobRead,
    responses={**_PREP_RESPONSES, 409: {"description": "Only a queued prepare job can be cancelled"}},
)
def cancel_preparation(job_id: UUID, request: Request, user: ExternalPrepRunner) -> PrepJobRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        return PrepJobRead(**cancel_prep_job(connection, user, job_id, correlation_id=request.state.correlation_id))
