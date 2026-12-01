"""Application settings, loaded from environment variables.

Each environment (development, staging, production) uses its own .env / secrets.
Nothing secret is hardcoded here.
"""

import base64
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

    # 32 random bytes, base64-encoded. Encrypts secrets stored in the database
    # (MFA secrets now; integration tokens later). Losing it makes those unreadable.
    data_encryption_key: str = Field(..., min_length=40)

    # Comma-separated list of allowed frontend origins.
    cors_origins: str = "http://localhost:3000"

    # Public address of the web app, used in links inside emails.
    app_base_url: str = "http://localhost:3000"

    # Email. "resend" sends real email; "memory" keeps it in memory (tests); "file" appends
    # JSON lines to EMAIL_FILE_PATH (local development / end-to-end tests); "console" logs it.
    email_backend: Literal["resend", "memory", "file", "console"] = "console"
    email_from: str = "Workflux Marketing HQ <no-reply@example.com>"
    resend_api_key: str = ""
    email_file_path: str = "sent-emails.jsonl"

    # Redis (rate limits now; Celery queues later).
    redis_url: str = "redis://localhost:6379/0"

    # Login sessions.
    session_cookie_name: str = "wmhq_session"
    session_idle_hours: int = Field(24 * 7, ge=1, le=24 * 30)
    session_absolute_days: int = Field(30, ge=1, le=90)

    # Login / sign-up rate limits (per 15 minutes unless noted).
    login_limit_per_ip: int = Field(20, ge=1)
    login_limit_per_email: int = Field(8, ge=1)
    register_limit_per_ip_hour: int = Field(10, ge=1)

    @property
    def cookie_secure(self) -> bool:
        # HTTPS-only cookies everywhere except local development and tests.
        return self.environment in ("staging", "production")

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @model_validator(mode="after")
    def _check_safe_for_environment(self) -> "Settings":
        try:
            if len(base64.b64decode(self.data_encryption_key, validate=True)) != 32:
                raise ValueError
        except ValueError:
            raise ValueError(
                "DATA_ENCRYPTION_KEY must be 32 random bytes, base64-encoded"
            ) from None
        if not self.database_url.startswith("postgresql"):
            raise ValueError("DATABASE_URL must be a PostgreSQL URL")
        if self.environment in ("staging", "production"):
            if len(self.secret_key) < 32:
                raise ValueError("SECRET_KEY must be at least 32 characters in staging/production")
            if self.debug:
                raise ValueError("DEBUG must be false in staging/production")
            if "*" in self.cors_origin_list:
                raise ValueError("CORS_ORIGINS cannot be '*' in staging/production")
            if self.email_backend != "resend" or not self.resend_api_key.startswith("re_"):
                raise ValueError(
                    "Staging/production must send real email: EMAIL_BACKEND=resend "
                    "and a RESEND_API_KEY (starts with re_)"
                )
            if not self.app_base_url.startswith("https://"):
                raise ValueError("APP_BASE_URL must start with https:// in staging/production")
            if "example.com" in self.email_from:
                raise ValueError("Set EMAIL_FROM to your real sending address")
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
