from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import URL


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="AEGIS_",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "AEGIS NEXUS API"
    app_version: str = "0.2.0-working"
    document_status: str = "IN REVIEW"
    environment: str = "demo"

    db_host: str = "postgres"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = "aegis_nexus"
    db_user: str = "aegis_app"
    db_password_file: Path = Path("/run/secrets/app_db_password")
    db_pool_size: int = Field(default=5, ge=1, le=20)
    db_pool_max_overflow: int = Field(default=5, ge=0, le=20)
    db_connect_timeout_seconds: int = Field(default=5, ge=1, le=30)

    def database_url(self) -> URL:
        try:
            password = self.db_password_file.read_text(encoding="utf-8").strip()
        except OSError as exc:
            raise RuntimeError("database password file is unavailable") from exc
        if not password:
            raise RuntimeError("database password file is empty")
        return URL.create(
            drivername="postgresql+psycopg",
            username=self.db_user,
            password=password,
            host=self.db_host,
            port=self.db_port,
            database=self.db_name,
        )


@lru_cache
def get_settings() -> Settings:
    return Settings()

