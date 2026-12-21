"""Application settings, loaded from environment variables.

Each environment (development, staging, production) uses its own .env / secrets.
Nothing secret is hardcoded here.
"""

import base64
from decimal import Decimal
from functools import lru_cache
from typing import Literal

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

Environment = Literal["development", "test", "staging", "production"]


class Settings(BaseSettings):
    # hide_input_in_errors: a settings error must never print the values (they hold secrets).
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    app_name: str = "Workflux Marketing HQ"
    environment: Environment = "development"
    debug: bool = False

    # Database (PostgreSQL only). The app's login: must NOT be able to skip Row-Level Security.
    # Plain "postgresql://..." strings (as Neon/Render show them) are accepted.
    database_url: str = ""
    # Optional separate login used only for setup and migrations (e.g. Neon's owner role).
    # If empty, migrations use DATABASE_URL.
    migration_database_url: str = ""
    # With MIGRATION_DATABASE_URL + APP_DB_PASSWORD (and no DATABASE_URL), the backend creates
    # a restricted login "wmhq_app" itself (`python -m app.cli provision-db-role`) and uses it.
    app_db_password: str = ""
    app_db_role: str = Field("wmhq_app", pattern=r"^[a-z_][a-z0-9_]{2,40}$")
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

    # File storage for uploads. "s3" = any S3-compatible store (Cloudflare R2 on staging and
    # production); "local" = a folder (development only); "memory" = tests only.
    storage_backend: Literal["s3", "local", "memory"] = "local"
    storage_local_path: str = "uploads"
    s3_bucket: str = ""
    s3_endpoint_url: str = ""
    s3_region: str = "auto"
    s3_access_key_id: str = ""
    s3_secret_access_key: str = ""
    max_upload_mb: int = Field(15, ge=1, le=100)

    # Redis (optional). Empty = rate limits are kept in PostgreSQL instead.
    redis_url: str = ""

    # --- AI (Phase 3) ---
    # Provider keys are NOT settings: the platform admin stores them (encrypted) in the database.
    ai_request_timeout_seconds: int = Field(60, ge=5, le=600)
    ai_max_retries: int = Field(2, ge=0, le=5)
    # Monthly AI spend allowed per customer unless the platform admin sets their own figure.
    ai_default_monthly_budget_usd: Decimal = Field(Decimal("5.00"), ge=0, le=100000)
    # Practice provider: fixed, clearly labelled answers for building and testing without a key.
    # "auto" = allowed everywhere except production.
    ai_practice_provider: Literal["auto", "on", "off"] = "auto"
    # One-time setup from the hosting dashboard: if no AI provider exists yet and this key is
    # set, a Gemini provider is created at startup (key stored encrypted in the database, as
    # if a platform admin had added it). After that the database copy is used and this value
    # can be removed. Prices are per 1M tokens (USD) and can be edited by the platform admin.
    gemini_api_key: str = ""
    gemini_fast_model: str = "gemini-3.5-flash-lite"
    gemini_smart_model: str = "gemini-3.5-flash-lite"
    gemini_input_price_per_mtok: Decimal = Field(Decimal("0.30"), ge=0)
    gemini_output_price_per_mtok: Decimal = Field(Decimal("2.50"), ge=0)
    # Run the background AI worker inside the web process. Unset = on for staging (the free
    # plan has no separate worker service); production runs `python -m app.cli ai-worker`.
    run_ai_worker: bool | None = None

    # Facebook Page publishing (Phase 7). From a Meta developer app (Facebook Login for
    # Business). Empty = the Facebook option shows "needs setup".
    meta_app_id: str = ""
    meta_app_secret: str = ""
    meta_graph_version: str = Field("v26.0", pattern=r"^v\d+\.\d+$")
    # Where Facebook sends people back after they allow access (the API's public address).
    api_public_url: str = ""

    # Billing (Phase 6) with Paystack. Empty key = the Billing page shows plans but paying
    # is "not set up yet". Use a test key (sk_test_...) until going live. Paystack sends
    # payment results to {APP_BASE_URL}/api/billing/paystack/webhook.
    paystack_secret_key: str = ""
    # Let people pay in US dollars too (needs USD turned on in the Paystack account).
    paystack_usd_enabled: bool = False
    # Billing switched off: no plans, trials or Pay buttons, and nobody is made view-only for
    # not paying. The billing code and data stay, so BILLING_ENABLED=true brings it all back.
    billing_enabled: bool = False
    # New sign-ups wait until a platform admin approves their organisation.
    signup_approval_required: bool = True

    # Emails (comma-separated) made platform superadmins when the API starts, for hosts with
    # no server shell. The person must have signed up first. Only adds, never removes:
    # taking an email out of this list does not take admin rights away.
    platform_admin_emails: str = ""

    # Login sessions.
    session_cookie_name: str = "wmhq_session"
    # Signed out after this long without a visit (30 days, so a week away does not sign out).
    session_idle_hours: int = Field(24 * 30, ge=1, le=24 * 30)
    session_absolute_days: int = Field(30, ge=1, le=90)
    # "Remember this device": skip the two-step code on this browser for this many days.
    # The password is still needed. A second HttpOnly cookie holds a random token.
    trusted_device_cookie_name: str = "wmhq_device"
    trusted_device_days: int = Field(30, ge=1, le=90)

    # Login / sign-up rate limits (per 15 minutes unless noted).
    login_limit_per_ip: int = Field(20, ge=1)
    login_limit_per_email: int = Field(8, ge=1)
    register_limit_per_ip_hour: int = Field(10, ge=1)

    @property
    def cookie_secure(self) -> bool:
        # HTTPS-only cookies everywhere except local development and tests.
        return self.environment in ("staging", "production")

    @property
    def ai_practice_allowed(self) -> bool:
        if self.ai_practice_provider == "auto":
            return self.environment != "production"
        return self.ai_practice_provider == "on"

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
        if self.migration_database_url:
            self.migration_database_url = normalise_database_url(self.migration_database_url)
        if not self.database_url and self.migration_database_url and self.app_db_password:
            if len(self.app_db_password) < 24:
                raise ValueError("APP_DB_PASSWORD must be at least 24 characters")
            self.database_url = app_role_url(
                self.migration_database_url, self.app_db_password, self.app_db_role
            )
        if not self.database_url:
            raise ValueError("Set DATABASE_URL (or MIGRATION_DATABASE_URL + APP_DB_PASSWORD)")
        self.database_url = normalise_database_url(self.database_url)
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
            if self.storage_backend == "memory":
                raise ValueError("STORAGE_BACKEND=memory is for tests only")
            if self.environment == "production" and self.storage_backend != "s3":
                raise ValueError("Production must store uploads in S3/R2: STORAGE_BACKEND=s3")
        self.s3_endpoint_url = self.s3_endpoint_url.strip().rstrip("/")
        if self.s3_endpoint_url and "://" not in self.s3_endpoint_url:
            self.s3_endpoint_url = "https://" + self.s3_endpoint_url  # pasted without https://
        if self.run_ai_worker is None:
            self.run_ai_worker = self.environment == "staging"
        self.gemini_api_key = self.gemini_api_key.strip()
        self.paystack_secret_key = self.paystack_secret_key.strip()
        if self.paystack_secret_key and not self.paystack_secret_key.startswith("sk_"):
            raise ValueError("PAYSTACK_SECRET_KEY must be a Paystack secret key (starts with sk_)")
        if self.storage_backend == "s3":
            missing = [
                n
                for n in (
                    "s3_bucket",
                    "s3_endpoint_url",
                    "s3_access_key_id",
                    "s3_secret_access_key",
                )
                if not getattr(self, n)
            ]
            if missing:
                raise ValueError(
                    "STORAGE_BACKEND=s3 needs: " + ", ".join(m.upper() for m in missing)
                )
            if not self.s3_endpoint_url.startswith("https://") and self.environment in (
                "staging",
                "production",
            ):
                raise ValueError("S3_ENDPOINT_URL must start with https://")
        return self

    @property
    def storage_ready(self) -> bool:
        """Local folders are wiped on every restart of a hosted server, so outside development
        and tests uploads are refused until real storage is set up (no silent data loss)."""
        if self.storage_backend == "s3":
            return True
        return self.environment in ("development", "test")


def app_role_url(owner_url: str, password: str, role: str = "wmhq_app") -> str:
    """Same server and database as the owner login, but as the restricted app login."""
    from sqlalchemy.engine import make_url

    url = make_url(normalise_database_url(owner_url)).set(username=role, password=password)
    return url.render_as_string(hide_password=False)


def normalise_database_url(url: str) -> str:
    """Accept postgres:// and postgresql:// and use the psycopg 3 driver."""
    for prefix in ("postgresql+psycopg://", "postgresql://", "postgres://"):
        if url.startswith(prefix):
            return "postgresql+psycopg://" + url[len(prefix) :]
    raise ValueError("DATABASE_URL must be a PostgreSQL URL")


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
