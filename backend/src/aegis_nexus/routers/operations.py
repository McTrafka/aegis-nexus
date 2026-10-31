from datetime import UTC, datetime

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from aegis_nexus.database import get_engine
from aegis_nexus.problem import problem_response
from aegis_nexus.settings import get_settings

router = APIRouter(tags=["Operations"])


class LiveResponse(BaseModel):
    status: str


class ReadyResponse(BaseModel):
    status: str
    database: str


class VersionResponse(BaseModel):
    name: str
    version: str
    document_status: str
    environment: str
    checked_at: datetime


@router.get("/health/live", response_model=LiveResponse)
def health_live() -> LiveResponse:
    return LiveResponse(status="alive")


@router.get("/health/ready", response_model=ReadyResponse)
def health_ready(request: Request) -> ReadyResponse | JSONResponse:
    try:
        with get_engine().connect() as connection:
            connection.execute(text("SELECT 1"))
    except (SQLAlchemyError, RuntimeError):
        return problem_response(
            status=503,
            code="service.not_ready",
            title="Service not ready",
            detail="Database readiness check failed",
            correlation_id=request.state.correlation_id,
        )
    return ReadyResponse(status="ready", database="available")


@router.get("/version", response_model=VersionResponse)
def version() -> VersionResponse:
    settings = get_settings()
    return VersionResponse(
        name=settings.app_name,
        version=settings.app_version,
        document_status=settings.document_status,
        environment=settings.environment,
        checked_at=datetime.now(UTC),
    )

