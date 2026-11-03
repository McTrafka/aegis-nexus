from fastapi import FastAPI, Request

from aegis_nexus.middleware import request_context_middleware
from aegis_nexus.problem import ProblemException, problem_response
from aegis_nexus.routers.authentication import router as authentication_router
from aegis_nexus.routers.comparisons import router as comparisons_router
from aegis_nexus.routers.controls import router as controls_router
from aegis_nexus.routers.infrastructure import router as infrastructure_router
from aegis_nexus.routers.imports import router as imports_router
from aegis_nexus.routers.operations import router as operations_router
from aegis_nexus.routers.simulation import router as simulation_router
from aegis_nexus.settings import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="AEGIS NEXUS backend with simulation, controls and paired comparison.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    application.middleware("http")(request_context_middleware)
    application.include_router(authentication_router, prefix="/api/v1")
    application.include_router(infrastructure_router, prefix="/api/v1")
    application.include_router(imports_router, prefix="/api/v1")
    application.include_router(operations_router, prefix="/api/v1")
    application.include_router(simulation_router, prefix="/api/v1")
    application.include_router(controls_router, prefix="/api/v1")
    application.include_router(comparisons_router, prefix="/api/v1")

    @application.exception_handler(ProblemException)
    async def problem_exception_handler(
        request: Request,
        exc: ProblemException,
    ):
        return problem_response(
            status=exc.status,
            code=exc.code,
            title=exc.title,
            detail=exc.detail,
            correlation_id=request.state.correlation_id,
            extra=exc.extra,
        )

    return application


app = create_app()

