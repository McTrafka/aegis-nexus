"""Experimental endpoint: AI draft of an import batch from a text description.

Hidden from the frozen OpenAPI contract on purpose (``include_in_schema=False``): the
contract may only change together with the frontend contract copy, generated types and
contract tests, which is a decision for the Project Lead. Disabled by default.
"""

from __future__ import annotations

import threading
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict, Field

from aegis_nexus.audit import append_audit
from aegis_nexus.auth import AuthenticatedUser, validate_csrf
from aegis_nexus.authorization import require_permission
from aegis_nexus.database import get_engine
from aegis_nexus.llm_draft import LlmDraftError, generate_draft
from aegis_nexus.permissions import Permission
from aegis_nexus.problem import ProblemException
from aegis_nexus.settings import get_settings


router = APIRouter(prefix="/imports", tags=["Imports"], include_in_schema=False)

ImportUploader = Annotated[
    AuthenticatedUser,
    Depends(require_permission(Permission.IMPORT_UPLOAD)),
]

# One draft at a time: the local model server is CPU/GPU bound.
_SLOT = threading.Semaphore(1)


class LlmDraftRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=50000)
    name: str | None = Field(default=None, min_length=1, max_length=200)


class LlmDraftResponse(BaseModel):
    ai_generated: Literal[True] = True
    llm_model: str
    input_sha256: str
    counts: dict[str, int]
    warnings: list[str]
    defaults_applied: list[str]
    validation: dict[str, Any]
    draft: dict[str, Any]


def _audit(
    user: AuthenticatedUser,
    request: Request,
    *,
    result: str,
    details: dict[str, Any],
) -> None:
    with get_engine().begin() as connection:
        append_audit(
            connection,
            user=user,
            action="imports.llm_draft",
            object_type="import_draft",
            object_id=None,
            result=result,
            correlation_id=request.state.correlation_id,
            details=details,
        )


@router.post("/llm-draft", response_model=LlmDraftResponse)
def create_llm_draft(
    payload: LlmDraftRequest,
    request: Request,
    user: ImportUploader,
) -> LlmDraftResponse:
    validate_csrf(request, user)
    settings = get_settings()
    if not settings.llm_draft_enabled:
        raise ProblemException(
            status=503,
            code="llm_draft.disabled",
            title="LLM draft is disabled",
            detail="The experimental LLM draft feature is not enabled on this deployment",
        )
    if not _SLOT.acquire(blocking=False):
        raise ProblemException(
            status=429,
            code="llm_draft.busy",
            title="LLM draft is busy",
            detail="Another draft is being generated; try again in a minute",
        )
    try:
        result = generate_draft(
            payload.text,
            base_url=settings.llm_base_url,
            llm_model=settings.llm_model,
            timeout_seconds=settings.llm_timeout_seconds,
            max_input_chars=settings.llm_max_input_chars,
            draft_name=payload.name or "AI draft",
        )
    except LlmDraftError as exc:
        # The input text is never written to the audit log; only its size.
        _audit(
            user,
            request,
            result="failure",
            details={"llm_model": settings.llm_model, "error": exc.code, "input_chars": len(payload.text)},
        )
        raise ProblemException(
            status=exc.status, code=exc.code, title=exc.title, detail=exc.detail
        ) from exc
    finally:
        _SLOT.release()

    _audit(
        user,
        request,
        result="success",
        details={
            "llm_model": result.llm_model,
            "input_sha256": result.input_sha256,
            "input_chars": len(payload.text),
            "validation_status": result.validation.get("status"),
            **result.counts,
        },
    )
    return LlmDraftResponse(
        llm_model=result.llm_model,
        input_sha256=result.input_sha256,
        counts=result.counts,
        warnings=result.warnings,
        defaults_applied=result.defaults_applied,
        validation=result.validation,
        draft=result.draft,
    )
