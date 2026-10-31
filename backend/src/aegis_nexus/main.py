from fastapi import FastAPI

from aegis_nexus.middleware import request_context_middleware
from aegis_nexus.routers.operations import router as operations_router
from aegis_nexus.settings import get_settings


def create_app() -> FastAPI:
    settings = get_settings()
    application = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        description="AEGIS NEXUS Demo MVP+ working backend baseline.",
        docs_url="/api/docs",
        redoc_url=None,
        openapi_url="/api/openapi.json",
    )
    application.middleware("http")(request_context_middleware)
    application.include_router(operations_router, prefix="/api/v1")
    return application


app = create_app()

