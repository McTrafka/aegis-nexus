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
    app_version: str = "0.13.0-working"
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

    session_cookie_name: str = "aegis_session"
    csrf_cookie_name: str = "aegis_csrf"
    session_ttl_minutes: int = Field(default=480, ge=15, le=1440)
    cookie_secure: bool = True
    login_max_attempts: int = Field(default=5, ge=1, le=20)
    login_lock_minutes: int = Field(default=15, ge=1, le=1440)
    password_min_length: int = Field(default=12, ge=12, le=128)
    max_components: int = Field(default=2000, ge=1, le=2000)
    max_dependencies: int = Field(default=10000, ge=1, le=10000)
    import_root: Path = Path("/var/lib/aegis-nexus/import")
    import_max_bytes: int = Field(default=26214400, ge=1, le=26214400)
    import_max_issues: int = Field(default=1000, ge=10, le=5000)
    ml_dataset_quarantine_root: Path = Path("/var/lib/aegis-nexus/ml-quarantine")
    ml_dataset_max_bytes: int = Field(
        default=104857600,
        ge=1,
        le=1073741824,
    )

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

