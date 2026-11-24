"""Experimental endpoints: AI draft of an import batch from a text description (async job).

Part of the published contract since 0.17.0-working (additive: three operations under
/imports/llm-draft). Disabled by default.
"""

from __future__ import annotations

from datetime import datetime
import logging
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import text
from pydantic import BaseModel, ConfigDict, Field

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.llm_draft import LlmDraftError, assert_local_endpoint, generate_draft
from aegis_nexus.llm_draft_jobs import QUEUE, DraftJob, QueueFull
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.settings import get_settings


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/imports", tags=["Imports"])

ImportUploader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.IMPORT_UPLOAD)),
]

MIN_TEXT_CHARS = 20


class LlmDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=50000)
    name: str | None = Field(default=None, min_length=1, max_length=200)


class LlmDraftJobAccepted(BaseModel):
    job_id: UUID
    status: Literal["queued"] = "queued"
    status_url: str


class LlmDraftResult(BaseModel):
    ai_generated: Literal[True] = True
    llm_model: str
    input_sha256: str
    counts: dict[str, int]
    warnings: list[str]
    defaults_applied: list[str]
    validation: dict[str, Any]
    draft: dict[str, Any]


class LlmDraftJobError(BaseModel):
    code: str
    detail: str


class LlmDraftJobRead(BaseModel):
    job_id: UUID
    status: Literal["queued", "running", "succeeded", "failed"]
    ai_generated: Literal[True] = True
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None
    result: LlmDraftResult | None = None
    error: LlmDraftJobError | None = None


class LlmDraftAccept(BaseModel):
    """What the reviewer kept after editing the draft, and the import that carries it."""

    model_config = ConfigDict(extra="forbid")

    import_id: UUID
    components_kept: int = Field(ge=0, le=100000)
    dependencies_kept: int = Field(ge=0, le=100000)
    dependencies_removed: int = Field(ge=0, le=100000)
    dependencies_reversed: int = Field(ge=0, le=100000)


class LlmDraftAccepted(BaseModel):
    job_id: UUID
    import_id: UUID
    accepted: Literal[True] = True


def _audit(
    user: AuthenticatedUser,
    correlation_id: str,
    *,
    action: str,
    object_type: str,
    object_id: UUID | None,
    result: str,
    details: dict[str, Any],
) -> None:
    with get_engine().begin() as connection:
        append_audit(
            connection,
            user=user,
            action=action,
            object_type=object_type,
            object_id=object_id,
            result=result,
            correlation_id=correlation_id,
            details=details,
        )


def _require_enabled() -> Any:
    settings = get_settings()
    if not settings.llm_draft_enabled:
        raise ProblemException(
            status=503,
            code="llm_draft.disabled",
            title="LLM draft is disabled",
            detail="The experimental LLM draft feature is not enabled on this deployment",
        )
    return settings


def _problem_not_found() -> ProblemException:
    return ProblemException(
        status=404,
        code="llm_draft.job_not_found",
        title="Draft job not found",
        detail="The draft job does not exist, has expired, or belongs to another user",
    )


def _read(job: DraftJob) -> LlmDraftJobRead:
    return LlmDraftJobRead(
        job_id=job.id,
        status=job.status,
        created_at=job.created_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        result=LlmDraftResult(**job.result) if job.result else None,
        error=LlmDraftJobError(**job.error) if job.error else None,
    )


@router.post("/llm-draft", response_model=LlmDraftJobAccepted, status_code=202)
def create_llm_draft(
    payload: LlmDraftRequest,
    request: Request,
    user: ImportUploader,
) -> LlmDraftJobAccepted:
    validate_csrf(request, user)
    settings = _require_enabled()
    cleaned = payload.text.strip()
    # Cheap checks up front, so that obvious mistakes fail at once and not after queueing.
    try:
        assert_local_endpoint(settings.llm_base_url)
    except LlmDraftError as exc:
        raise ProblemException(
            status=exc.status, code=exc.code, title=exc.title, detail=exc.detail
        ) from exc
    if len(cleaned) < MIN_TEXT_CHARS or len(cleaned) > settings.llm_max_input_chars:
        raise ProblemException(
            status=422,
            code="llm_draft.text_length_invalid",
            title="Text length is not allowed",
            detail=f"Provide between {MIN_TEXT_CHARS} and {settings.llm_max_input_chars} characters",
        )
    correlation_id = request.state.correlation_id
    text_value = payload.text
    draft_name = payload.name or "AI draft"

    def run(job: DraftJob) -> None:
        # The input text lives only in this closure; it is never logged or stored.
        try:
            result = generate_draft(
                text_value,
                base_url=settings.llm_base_url,
                llm_model=settings.llm_model,
                timeout_seconds=settings.llm_timeout_seconds,
                max_input_chars=settings.llm_max_input_chars,
                draft_name=draft_name,
            )
        except LlmDraftError as exc:
            # No AI output is released on this path, so a failed audit write only gets logged.
            try:
                _audit(
                    user, correlation_id, action="imports.llm_draft", object_type="import_draft",
                    object_id=job.id, result="failure",
                    details={"llm_model": settings.llm_model, "error": exc.code, "input_chars": job.input_chars},
                )
            except Exception:  # noqa: BLE001
                logger.exception("llm_draft: failure audit could not be written (job %s)", job.id)
            QUEUE.finish(job, result=None, error={"code": exc.code, "detail": exc.detail})
            return
        payload_result = {
            "llm_model": result.llm_model,
            "input_sha256": result.input_sha256,
            "counts": result.counts,
            "warnings": result.warnings,
            "defaults_applied": result.defaults_applied,
            "validation": result.validation,
            "draft": result.draft,
        }
        # Fail closed: the draft is released to the user only after its audit record is stored.
        try:
            _audit(
                user, correlation_id, action="imports.llm_draft", object_type="import_draft",
                object_id=job.id, result="success",
                details={
                    "llm_model": result.llm_model,
                    "input_sha256": result.input_sha256,
                    "input_chars": job.input_chars,
                    "validation_status": result.validation.get("status"),
                    **result.counts,
                },
            )
        except Exception:  # noqa: BLE001
            logger.exception("llm_draft: audit could not be written, draft withheld (job %s)", job.id)
            QUEUE.finish(
                job,
                result=None,
                error={
                    "code": "llm_draft.audit_unavailable",
                    "detail": "The draft was withheld because its audit record could not be stored",
                },
            )
            return
        QUEUE.finish(job, result=payload_result, error=None)

    try:
        job = QUEUE.submit(
            organization_id=user.organization_id,
            user_id=user.id,
            input_chars=len(payload.text),
            runner=run,
            max_active=settings.llm_max_active_jobs,
            ttl_seconds=settings.llm_job_ttl_seconds,
        )
    except QueueFull as exc:
        raise ProblemException(
            status=429,
            code="llm_draft.busy",
            title="LLM draft queue is full",
            detail="Too many drafts are waiting; try again in a few minutes",
        ) from exc
    return LlmDraftJobAccepted(job_id=job.id, status_url=f"/api/v1/imports/llm-draft/{job.id}")


@router.get("/llm-draft/{job_id}", response_model=LlmDraftJobRead)
def get_llm_draft(job_id: UUID, user: ImportUploader) -> LlmDraftJobRead:
    _require_enabled()
    job = QUEUE.get(job_id, organization_id=user.organization_id, user_id=user.id)
    if job is None:
        raise _problem_not_found()
    return _read(job)


@router.post("/llm-draft/{job_id}/accept", response_model=LlmDraftAccepted)
def accept_llm_draft(
    job_id: UUID,
    payload: LlmDraftAccept,
    request: Request,
    user: ImportUploader,
) -> LlmDraftAccepted:
    """Record that a human reviewed the draft and uploaded the edited batch as an import.

    The edited batch itself goes through the regular upload, validate, preview and commit
    workflow; this call only links the two in the audit log. Nothing is created here.
    """
    validate_csrf(request, user)
    _require_enabled()
    job = QUEUE.get(job_id, organization_id=user.organization_id, user_id=user.id)
    if job is None or job.status != "succeeded" or job.result is None:
        raise _problem_not_found()
    with get_engine().begin() as connection:
        row = connection.execute(
            text(
                "SELECT content_sha256 FROM import_job "
                "WHERE id = :id AND organization_id = :org AND requested_by = :user"
            ),
            {"id": payload.import_id, "org": user.organization_id, "user": user.id},
        ).first()
        if row is None:
            raise ProblemException(
                status=404,
                code="llm_draft.import_not_found",
                title="Import not found",
                detail="Upload the reviewed batch as an import first",
            )
        append_audit(
            connection,
            user=user,
            action="imports.llm_draft.accept",
            object_type="import_job",
            object_id=payload.import_id,
            result="success",
            correlation_id=request.state.correlation_id,
            details={
                "draft_job_id": str(job.id),
                "llm_model": job.result["llm_model"],
                "input_sha256": job.result["input_sha256"],
                "import_content_sha256": row[0],
                "ai_counts": job.result["counts"],
                "reviewer_reported": {
                    "components_kept": payload.components_kept,
                    "dependencies_kept": payload.dependencies_kept,
                    "dependencies_removed": payload.dependencies_removed,
                    "dependencies_reversed": payload.dependencies_reversed,
                },
            },
        )
    return LlmDraftAccepted(job_id=job.id, import_id=payload.import_id)
