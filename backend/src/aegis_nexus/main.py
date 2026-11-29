from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles

from aegis_nexus.llm_draft_jobs import acquire_single_worker_lock
from aegis_nexus.middleware import request_context_middleware
from aegis_nexus.problem import ProblemException, problem_response
from aegis_nexus.routers.authentication import router as authentication_router
from aegis_nexus.routers.comparisons import router as comparisons_router
from aegis_nexus.routers.controls import router as controls_router
from aegis_nexus.routers.external_datasets import router as external_datasets_router
from aegis_nexus.routers.external_training import router as external_training_router
from aegis_nexus.routers.experimental_training import router as experimental_training_router
from aegis_nexus.routers.infrastructure import router as infrastructure_router
from aegis_nexus.routers.infrastructure_dataset import router as infrastructure_dataset_router
from aegis_nexus.routers.imports import router as imports_router
from aegis_nexus.routers.llm_draft import router as llm_draft_router
from aegis_nexus.routers.llm_explain import router as llm_explain_router
from aegis_nexus.routers.ml import router as ml_router
from aegis_nexus.routers.operations import router as operations_router
from aegis_nexus.routers.risks import router as risks_router
from aegis_nexus.routers.simulation import router as simulation_router
from aegis_nexus.settings import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    if settings.llm_draft_enabled or settings.llm_explain_enabled:
        # Draft and explanation jobs live in one process's memory; refuse to start as a second worker.
        acquire_single_worker_lock(settings.llm_lock_path or settings.import_root / ".llm-draft.lock")
    application = FastAPI(
        title=settings.app_name,
        version=settings.api_contract_version,
        description="AEGIS NEXUS API with local synthetic-only ML analytics.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    application.middleware("http")(request_context_middleware)
    application.include_router(authentication_router, prefix="/api/v1")
    application.include_router(infrastructure_router, prefix="/api/v1")
    application.include_router(infrastructure_dataset_router, prefix="/api/v1")
    application.include_router(imports_router, prefix="/api/v1")
    application.include_router(llm_draft_router, prefix="/api/v1")
    application.include_router(operations_router, prefix="/api/v1")
    application.include_router(simulation_router, prefix="/api/v1")
    application.include_router(llm_explain_router, prefix="/api/v1")
    application.include_router(controls_router, prefix="/api/v1")
    application.include_router(comparisons_router, prefix="/api/v1")
    application.include_router(ml_router, prefix="/api/v1")
    application.include_router(external_datasets_router, prefix="/api/v1")
    application.include_router(external_training_router, prefix="/api/v1")
    application.include_router(experimental_training_router, prefix="/api/v1")
    application.include_router(risks_router, prefix="/api/v1")

    web_root = Path(__file__).with_name("web")
    application.mount("/ui", StaticFiles(directory=web_root, html=True), name="ui")

    @application.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/ui/", status_code=307)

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

