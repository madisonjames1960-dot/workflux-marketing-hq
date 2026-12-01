"""Health checks used by hosting platforms and monitoring.

- /api/health        -> the app process is running (no dependencies checked)
- /api/health/ready  -> the app can reach the database (503 if not)
"""

import logging

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import check_database, get_db

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/health", tags=["health"])


@router.get("")
def liveness() -> dict[str, str]:
    settings = get_settings()
    return {"status": "ok", "app": settings.app_name, "environment": settings.environment}


@router.get("/ready")
def readiness(db: Session = Depends(get_db)) -> JSONResponse:
    try:
        check_database(db)
    except SQLAlchemyError:
        # Do not leak connection details to the caller; log them instead.
        logger.exception("Readiness check failed: database unreachable")
        return JSONResponse(status_code=503, content={"status": "unavailable", "database": "down"})
    return JSONResponse(status_code=200, content={"status": "ready", "database": "up"})
