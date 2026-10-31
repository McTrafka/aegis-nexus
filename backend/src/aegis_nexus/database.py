from functools import lru_cache

from sqlalchemy import create_engine
from sqlalchemy.engine import Engine

from aegis_nexus.settings import get_settings


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    return create_engine(
        settings.database_url(),
        pool_pre_ping=True,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_pool_max_overflow,
        connect_args={"connect_timeout": settings.db_connect_timeout_seconds},
    )

