"""Application settings, loaded from environment variables.

Each environment (development, staging, production) uses its own .env / secrets.
Nothing secret is hardcoded here.
"""

from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "staging", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_name: str = "Workflux Marketing HQ"
    environment: Environment = "development"
    debug: bool = False

    # Database (PostgreSQL only). Format: postgresql+psycopg://user:pass@host:5432/dbname
    database_url: str = Field(..., min_length=1)
    database_pool_size: int = Field(5, ge=1, le=50)

    # Used later for signing sessions/tokens. Must be long and random outside development.
    secret_key: str = Field(..., min_length=16)

    # Comma-separated list of allowed frontend origins.
    cors_origins: str = "http://localhost:3000"

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _check_safe_for_environment(self) -> "Settings":
        if not self.database_url.startswith("postgresql"):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")
        if self.environment in ("staging", "production"):
            if len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be at least 32 characters in staging/production")
            if self.debug:
                raise ValueError("DEBUG must be false in staging/production")
            if "*" in self.cors_origin_list:
                raise ValueError("CORS_ORIGINS cannot be '*' in staging/production")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
