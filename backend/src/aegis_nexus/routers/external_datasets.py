from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, File, Query, Request, Response, UploadFile
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.external_dataset_detectors import describe_rules
from aegis_nexus.external_dataset_approval import (
    decide_review,
    list_uploads,
    review_history,
    submit_review,
)
from aegis_nexus.external_dataset_governance import (
    LAWFUL_BASES,
    PERMITTED_PURPOSES,
    provenance_document,
    provenance_row,
    record_provenance,
    resolve_finding,
)
from aegis_nexus.external_dataset_validation_jobs import (
    JobContext,
    create_reprofile_job,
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
ExternalDatasetApprover = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_DATASET_APPROVE)),
]
ExternalDatasetReader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.ML_EXTERNAL_DATASET_READ)),
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ExternalDatasetAssetPage(StrictModel):
    items: list["ExternalDatasetAssetRead"]
    total: int
    limit: int
    offset: int


class ExternalDatasetAssetRead(StrictModel):
    id: UUID
    original_filename: str
    asset_format: Literal["csv", "json", "ndjson", "parquet", "xlsx"]
    declared_media_type: str | None
    detected_media_type: str
    byte_size: int
    sha256: str
    status: Literal["quarantined", "validating", "profiled", "review_required", "approved", "rejected", "failed"]
    created_at: datetime


def _visible_text(value: str, field: str) -> str:
    stripped = value.strip()
    if not stripped or any(ord(character) < 32 for character in stripped):
        raise ValueError(f"{field} must contain visible characters and no control characters")
    return stripped


class ExternalDatasetValidationJobCreate(StrictModel):
    dataset_name: str = Field(min_length=1, max_length=200)
    target_column: str | None = Field(
        default=None,
        min_length=1,
        max_length=255,
        description="Optional label column; enables target-leakage checks",
    )

    @field_validator("dataset_name")
    @classmethod
    def _name_is_meaningful(cls, value: str) -> str:
        return _visible_text(value, "dataset_name")

    @field_validator("target_column")
    @classmethod
    def _target_is_meaningful(cls, value: str | None) -> str | None:
        return None if value is None else _visible_text(value, "target_column")


class ExternalDatasetReprofileCreate(StrictModel):
    """New version of an existing dataset file with an explicit target column (V14.6a.1)."""

    dataset_name: str = Field(min_length=1, max_length=200)
    target_column: str = Field(
        min_length=1,
        max_length=255,
        description="Profiled column of the base version (source or normalized name) used as the target",
    )

    @field_validator("dataset_name")
    @classmethod
    def _name_is_meaningful(cls, value: str) -> str:
        return _visible_text(value, "dataset_name")

    @field_validator("target_column")
    @classmethod
    def _target_is_meaningful(cls, value: str) -> str:
        return _visible_text(value, "target_column")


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
    type_counts: dict[str, int]
    expected_min: float | None
    expected_max: float | None
    out_of_range_count: int


class ExternalDatasetFindingResolutionRead(StrictModel):
    decision: Literal["accepted", "false_positive"]
    rationale: str
    decided_by: UUID
    decided_at: datetime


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
    title: str | None
    acceptable: bool
    blocking: bool
    resolution: ExternalDatasetFindingResolutionRead | None


class ExternalDatasetPolicyBlockerRead(StrictModel):
    reason: Literal[
        "policy.version_not_reviewable",
        "policy.profile_missing",
        "policy.provenance_missing",
        "policy.retention_expired",
        "policy.finding_unresolved",
        "policy.finding_not_acceptable",
        "policy.personal_data_undeclared",
    ]
    finding_id: UUID | None


class ExternalDatasetPolicyRead(StrictModel):
    approvable: bool
    blockers: list[ExternalDatasetPolicyBlockerRead]


class ExternalDatasetVersionRead(StrictModel):
    id: UUID
    asset_id: UUID
    name: str
    version_no: int
    dataset_mode: Literal["external"]
    status: Literal["profiled", "review_required", "failed", "approved", "rejected"]
    training_eligible: bool
    target_column: str | None
    row_count: int | None
    column_count: int | None
    missing_cell_count: int | None
    duplicate_row_count: int | None
    profiler_version: str | None
    report_format: str | None
    detector_ruleset: str | None
    profile_checksum: str | None
    failure_code: str | None
    created_at: datetime
    profiled_at: datetime | None
    policy: ExternalDatasetPolicyRead
    columns: list[ExternalDatasetColumnRead]
    findings: list[ExternalDatasetFindingRead]


class ExternalDatasetValidationJobRead(StrictModel):
    id: UUID
    asset_id: UUID
    dataset_name: str
    target_column: str | None
    status: Literal["queued", "running", "completed", "error"]
    profiler_version: str
    max_rows: int
    outcome: Literal["profiled", "review_required", "failed"] | None
    failure_code: str | None
    dataset_version_id: UUID | None
    based_on_version_id: UUID | None = Field(
        description="Base version of a re-profiling job; null for the initial validation of an upload"
    )
    training_eligible: Literal[False]
    created_at: datetime
    started_at: datetime | None
    completed_at: datetime | None


class ExternalDatasetValidationJobDetail(ExternalDatasetValidationJobRead):
    report: ExternalDatasetVersionRead | None


class ExternalDatasetFindingResolutionCreate(StrictModel):
    decision: Literal["accepted", "false_positive"]
    rationale: str = Field(min_length=10, max_length=2000)

    @field_validator("rationale")
    @classmethod
    def _rationale_is_meaningful(cls, value: str) -> str:
        stripped = _visible_text(value.replace("\n", " "), "rationale")
        if len(stripped) < 10:
            raise ValueError("rationale must contain at least 10 visible characters")
        return stripped


_URI_SCHEMES = {"https", "http", "s3", "sftp", "file", "smb"}
_SECRET_QUERY = ("token", "key", "sig", "secret", "password", "pwd", "credential")


class ExternalDatasetProvenanceCreate(StrictModel):
    source_owner: str = Field(min_length=1, max_length=255, description="Accountable data owner")
    source_uri: str | None = Field(default=None, max_length=2048, description="Source location without credentials")
    lawful_basis: Literal[LAWFUL_BASES]  # type: ignore[valid-type]
    permitted_purposes: list[Literal[PERMITTED_PURPOSES]] = Field(min_length=1, max_length=5)  # type: ignore[valid-type]
    license_or_terms: str = Field(min_length=1, max_length=500)
    contains_personal_data: bool
    retention_until: date | None = None

    @field_validator("source_owner", "license_or_terms")
    @classmethod
    def _visible(cls, value: str) -> str:
        return _visible_text(value, "field")

    @field_validator("source_uri")
    @classmethod
    def _safe_uri(cls, value: str | None) -> str | None:
        if value is None:
            return None
        parsed = urlsplit(value.strip())
        if parsed.scheme.lower() not in _URI_SCHEMES or not (parsed.netloc or parsed.path):
            raise ValueError("source_uri must use https, http, s3, sftp, file or smb")
        if "@" in parsed.netloc:
            raise ValueError("source_uri must not contain credentials")
        query = parsed.query.lower()
        if any(marker in query for marker in _SECRET_QUERY):
            raise ValueError("source_uri must not contain secret-bearing query parameters")
        return value.strip()

    @field_validator("retention_until")
    @classmethod
    def _future(cls, value: date | None) -> date | None:
        if value is not None and value <= date.today():
            raise ValueError("retention_until must be in the future")
        return value

    @model_validator(mode="after")
    def _basis_matches(self) -> "ExternalDatasetProvenanceCreate":
        if self.contains_personal_data and self.lawful_basis == "no_personal_data":
            raise ValueError("a dataset with personal data needs a lawful basis")
        if len(set(self.permitted_purposes)) != len(self.permitted_purposes):
            raise ValueError("permitted_purposes must be unique")
        return self


class ExternalDatasetProvenanceRead(StrictModel):
    source_owner: str
    source_uri: str | None
    lawful_basis: Literal[LAWFUL_BASES]  # type: ignore[valid-type]
    permitted_purposes: list[str]
    license_or_terms: str
    contains_personal_data: bool
    retention_until: date | None
    recorded_by: UUID
    recorded_at: datetime




class ExternalDatasetReviewDecisionCreate(StrictModel):
    decision: Literal["approved", "rejected"]
    rationale: str = Field(min_length=10, max_length=2000)

    @field_validator("rationale")
    @classmethod
    def _review_rationale(cls, value: str) -> str:
        value = _visible_text(value.replace("\n", " "), "rationale")
        if len(value) < 10:
            raise ValueError("rationale must contain at least 10 visible characters")
        return value


class ExternalDatasetReviewSubmissionRead(StrictModel):
    id: UUID
    dataset_version_id: UUID
    submitted_by: UUID
    profile_checksum: str
    status: Literal["pending", "approved", "rejected", "superseded"]
    submitted_at: datetime
    decided_at: datetime | None


class ExternalDatasetReviewDecisionRead(StrictModel):
    id: UUID
    decision: Literal["approved", "rejected"]
    decided_by: UUID
    decided_at: datetime
    profile_checksum: str


class ExternalDatasetReviewHistoryRead(StrictModel):
    submission: ExternalDatasetReviewSubmissionRead | None
    decisions: list[ExternalDatasetReviewDecisionRead]

class ExternalDatasetDetectorRuleRead(StrictModel):
    code: str
    finding_type: str
    severity: Literal["info", "warning", "critical"]
    title: str
    acceptable: bool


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




@router.get("/uploads", response_model=ExternalDatasetAssetPage)
def list_external_dataset_uploads(
    user: ExternalDatasetReader,
    status: Annotated[
        Literal["quarantined", "validating", "profiled", "review_required", "approved", "rejected", "failed"] | None,
        Query(),
    ] = None,
    sort: Annotated[Literal["newest", "oldest"], Query()] = "newest",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ExternalDatasetAssetPage:
    with get_engine().connect() as connection:
        rows, total = list_uploads(
            connection, user, status=status, sort=sort, limit=limit, offset=offset
        )
    return ExternalDatasetAssetPage(
        items=[ExternalDatasetAssetRead(**row) for row in rows],
        total=total, limit=limit, offset=offset,
    )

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
            target_column=payload.target_column,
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


@router.post(
    "/versions/{version_id}/reprofiling-jobs",
    response_model=ExternalDatasetValidationJobRead,
    status_code=202,
    responses={200: {"model": ExternalDatasetValidationJobRead, "description": "Existing job returned (idempotent repeat)"}},
)
def create_external_dataset_reprofiling_job(
    version_id: UUID,
    payload: ExternalDatasetReprofileCreate,
    request: Request,
    response: Response,
    background_tasks: BackgroundTasks,
    user: ExternalDatasetValidator,
) -> ExternalDatasetValidationJobRead:
    """Re-profile the already quarantined file of a version into a NEW version.

    No bytes are uploaded again. The base version is not changed (an approved
    version stays approved). The new version needs its own provenance, finding
    resolutions, review submission and two approvals; nothing is copied.
    """
    validate_csrf(request, user)
    settings = get_settings()
    correlation_id = request.state.correlation_id
    with get_engine().begin() as connection:
        job_id, created = create_reprofile_job(
            connection,
            user=user,
            base_version_id=version_id,
            dataset_name=payload.dataset_name,
            target_column=payload.target_column,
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




@router.post(
    "/versions/{version_id}/review-submission",
    response_model=ExternalDatasetReviewHistoryRead,
    status_code=201,
)
def submit_external_dataset_review(
    version_id: UUID,
    request: Request,
    user: ExternalDatasetValidator,
) -> ExternalDatasetReviewHistoryRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        result = submit_review(
            connection, user=user, version_id=version_id,
            correlation_id=request.state.correlation_id,
        )
    return ExternalDatasetReviewHistoryRead(**result)


@router.get(
    "/versions/{version_id}/review-history",
    response_model=ExternalDatasetReviewHistoryRead,
)
def get_external_dataset_review_history(
    version_id: UUID,
    user: ExternalDatasetReader,
) -> ExternalDatasetReviewHistoryRead:
    with get_engine().connect() as connection:
        return ExternalDatasetReviewHistoryRead(**review_history(connection, user, version_id))


@router.post(
    "/versions/{version_id}/review-decisions",
    response_model=ExternalDatasetReviewHistoryRead,
    status_code=201,
)
def decide_external_dataset_review(
    version_id: UUID,
    payload: ExternalDatasetReviewDecisionCreate,
    request: Request,
    user: ExternalDatasetApprover,
) -> ExternalDatasetReviewHistoryRead:
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        result = decide_review(
            connection, user=user, version_id=version_id,
            decision=payload.decision, rationale=payload.rationale,
            correlation_id=request.state.correlation_id,
        )
    return ExternalDatasetReviewHistoryRead(**result)


@router.post(
    "/versions/{version_id}/findings/{finding_id}/resolution",
    response_model=ExternalDatasetVersionRead,
    status_code=201,
)
def resolve_external_dataset_finding(
    version_id: UUID,
    finding_id: UUID,
    payload: ExternalDatasetFindingResolutionCreate,
    request: Request,
    user: ExternalDatasetApprover,
) -> ExternalDatasetVersionRead:
    """Record a reviewer decision for one open finding.

    Secrets, schema failures and payment card numbers can only be marked
    ``false_positive``. A decision is final for this dataset version.
    """
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        resolve_finding(
            connection,
            user=user,
            version_id=version_id,
            finding_id=finding_id,
            decision=payload.decision,
            rationale=payload.rationale,
            correlation_id=request.state.correlation_id,
        )
        return ExternalDatasetVersionRead(**version_details(connection, version_row(connection, version_id, user)))


@router.post(
    "/versions/{version_id}/provenance",
    response_model=ExternalDatasetProvenanceRead,
    status_code=201,
)
def record_external_dataset_provenance(
    version_id: UUID,
    payload: ExternalDatasetProvenanceCreate,
    request: Request,
    user: ExternalDatasetValidator,
) -> ExternalDatasetProvenanceRead:
    """Record immutable provenance for a profiled dataset version."""
    validate_csrf(request, user)
    with get_engine().begin() as connection:
        row = record_provenance(
            connection,
            user=user,
            version_id=version_id,
            source_owner=payload.source_owner,
            source_uri=payload.source_uri,
            lawful_basis=payload.lawful_basis,
            permitted_purposes=list(payload.permitted_purposes),
            license_or_terms=payload.license_or_terms,
            contains_personal_data=payload.contains_personal_data,
            retention_until=payload.retention_until,
            correlation_id=request.state.correlation_id,
        )
    return ExternalDatasetProvenanceRead(**provenance_document(row))


@router.get("/versions/{version_id}/provenance", response_model=ExternalDatasetProvenanceRead)
def get_external_dataset_provenance(
    version_id: UUID,
    user: ExternalDatasetReader,
) -> ExternalDatasetProvenanceRead:
    with get_engine().connect() as connection:
        row = provenance_row(connection, version_id, user)
    if row is None:
        raise ProblemException(
            status=404,
            code="ml.dataset.provenance_not_found",
            title="Provenance not recorded",
            detail="No provenance has been recorded for this dataset version",
        )
    return ExternalDatasetProvenanceRead(**provenance_document(row))


@router.get("/detector-rules", response_model=list[ExternalDatasetDetectorRuleRead])
def list_external_dataset_detector_rules(user: ExternalDatasetReader) -> list[ExternalDatasetDetectorRuleRead]:
    """Heuristic detector catalogue: codes, severities and whether a finding can be accepted."""
    return [ExternalDatasetDetectorRuleRead(**item) for item in describe_rules()]

