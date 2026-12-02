"""FastAPI application entry point.

Run locally:  uvicorn app.main:app --reload --port 8800
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.core.config import get_settings
from app.modules.ai.router import router as ai_router
from app.modules.business.router import router as business_router
from app.modules.health.router import router as health_router
from app.modules.identity.router import router as auth_router
from app.modules.library.router import router as library_router
from app.modules.organizations.router import router as org_router
from app.modules.platform.router import admin_router, customer_router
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
        import logging

        from app.modules.ai.gateway import startup_check

        async def _ai_check() -> None:
            result = await asyncio.to_thread(startup_check)
            logging.getLogger("uvicorn.error").info("ai check: %s", result)

        asyncio.get_running_loop().create_task(_ai_check())
    worker = None
    if settings.run_ai_worker:
        from app.core.database import session_factory
        from app.modules.ai import tasks as _tasks  # noqa: F401  (registers job handlers)
        from app.modules.ai.jobs import Worker

        worker = Worker(session_factory())
        worker.start()
    yield
    if worker:
        worker.stop()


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
    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(org_router)
    app.include_router(team_router)
    app.include_router(admin_router)
    app.include_router(customer_router)
    app.include_router(business_router)
    app.include_router(library_router)
    app.include_router(ai_router)
    return app


app = create_app()
