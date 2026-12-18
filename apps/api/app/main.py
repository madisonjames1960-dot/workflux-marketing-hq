"""FastAPI application entry point.

Run locally:  uvicorn app.main:app --reload --port 8800
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai.admin import budget_router as ai_budget_router
from app.ai.admin import router as ai_admin_router
from app.ai.chat_router import router as chat_router
from app.ai.router import router as ai_router
from app.core.config import get_settings
from app.modules.analytics.router import router as analytics_router
from app.modules.billing.router import admin_router as billing_admin_router
from app.modules.billing.router import router as billing_router
from app.modules.business.router import router as business_router
from app.modules.content.router import router as content_router
from app.modules.crm.finder import router as lead_finder_router
from app.modules.crm.router import router as crm_router
from app.modules.health.router import router as health_router
from app.modules.identity.router import router as auth_router
from app.modules.integrations.profiles import router as social_profiles_router
from app.modules.integrations.router import router as integrations_router
from app.modules.library.router import router as library_router
from app.modules.messaging.accounts import router as sending_accounts_router
from app.modules.messaging.campaigns import router as message_campaigns_router
from app.modules.messaging.public import router as messaging_public_router
from app.modules.messaging.router import router as messaging_router
from app.modules.organizations.router import router as org_router
from app.modules.platform.router import admin_router, customer_router
from app.modules.protection.health_router import router as website_health_router
from app.modules.protection.router import router as protection_router
from app.modules.team.router import router as team_router


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.environment in ("staging", "production"):
        from app.core.database import check_role_is_restricted, get_engine

        # Refuse to start rather than run without tenant isolation.
        check_role_is_restricted(get_engine())
    if settings.storage_backend == "s3":
        # Checked in the background so a slow storage service never delays startup.
        import asyncio
        import logging

        from app.core.storage import self_check

        async def _check() -> None:
            result = await asyncio.to_thread(self_check)
            log = logging.getLogger("uvicorn.error")
            if result == "ok":
                log.info("storage check: ok (bucket %s)", settings.s3_bucket)
            else:
                log.error("storage check FAILED: %s", result)

        asyncio.get_running_loop().create_task(_check())
    if settings.environment in ("staging", "production"):
        import asyncio

        asyncio.get_running_loop().create_task(asyncio.to_thread(_ai_startup))
    if settings.platform_admin_emails:
        _grant_admins()
    worker = None
    if settings.run_ai_worker:
        from app.ai import tasks as _tasks  # noqa: F401  (registers job handlers)
        from app.ai.jobs import Worker
        from app.core.database import session_factory

        worker = Worker(session_factory())
        worker.start()
    yield
    if worker:
        worker.stop()


def _grant_admins() -> None:
    import logging

    from app.cli import grant_admins_from_settings

    log = logging.getLogger("uvicorn.error")
    try:
        for note in grant_admins_from_settings():
            log.info("platform admins: %s", note)
    except Exception:
        log.exception("platform admins: could not apply PLATFORM_ADMIN_EMAILS")


def _ai_startup() -> None:
    """One-time Gemini setup from GEMINI_API_KEY, then a tiny real call per model level."""
    import logging

    from app.ai.bootstrap import health_check, seed_gemini_from_env
    from app.core.database import session_factory

    log = logging.getLogger("uvicorn.error")
    try:
        with session_factory()() as db:
            log.info("ai setup: %s", seed_gemini_from_env(db))
            db.commit()
        with session_factory()() as db:
            log.info("ai check: %s", health_check(db))
    except Exception as exc:  # never stop the app over this; just report it
        log.error("ai setup/check failed: %s", type(exc).__name__)


def create_app() -> FastAPI:
    settings = get_settings()
    is_prod = settings.environment == "production"
    app = FastAPI(
        lifespan=lifespan,
        title=settings.app_name,
        version="0.1.0",
        # Interactive API docs are off in production.
        docs_url=None if is_prod else "/api/docs",
        redoc_url=None,
        openapi_url=None if is_prod else "/api/openapi.json",
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
        allow_headers=["Content-Type", "X-CSRF-Token"],
    )
    from app.core.timing import RequestTimingMiddleware

    app.add_middleware(RequestTimingMiddleware)
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(org_router)
    app.include_router(team_router)
    app.include_router(admin_router)
    app.include_router(customer_router)
    app.include_router(business_router)
    app.include_router(library_router)
    app.include_router(ai_admin_router)
    app.include_router(ai_budget_router)
    app.include_router(ai_router)
    app.include_router(chat_router)
    app.include_router(content_router)
    app.include_router(crm_router)
    app.include_router(messaging_router)
    app.include_router(sending_accounts_router)
    app.include_router(message_campaigns_router)
    app.include_router(messaging_public_router)
    app.include_router(lead_finder_router)
    app.include_router(social_profiles_router)
    app.include_router(integrations_router)
    app.include_router(analytics_router)
    app.include_router(protection_router)
    app.include_router(website_health_router)
    app.include_router(billing_router)
    app.include_router(billing_admin_router)
    return app


app = create_app()
