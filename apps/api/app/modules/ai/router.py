"""AI status, usage, and background jobs for the current workspace."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.ai import gateway, jobs
from app.modules.ai import tasks as _tasks  # noqa: F401  (registers job handlers)
from app.modules.ai.models import AIJob, AIUsageEvent

router = APIRouter(prefix="/api/ai", tags=["ai"])


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    status: str
    output: dict | None
    error: str | None
    attempts: int
    created_at: datetime
    finished_at: datetime | None


class BrandReviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    focus: str = Field("", max_length=500)


@router.get("/status")
def status(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)) -> dict:
    out = gateway.ai_status()
    out["tokens_used_this_month"] = gateway.tokens_used_this_month(db, tenant.organization.id)
    return out


@router.get("/usage")
def usage(
    tenant: TenantContext = Depends(require_permission("billing.manage")),
    db: Session = Depends(get_db),
) -> dict:
    since = gateway._month_start()
    q = (
        select(
            AIUsageEvent.feature,
            AIUsageEvent.status,
            func.count(),
            func.sum(AIUsageEvent.input_tokens),
            func.sum(AIUsageEvent.output_tokens),
        )
        .where(
            AIUsageEvent.organization_id == tenant.organization.id, AIUsageEvent.created_at >= since
        )
        .group_by(AIUsageEvent.feature, AIUsageEvent.status)
    )
    rows = [
        {
            "feature": f,
            "status": s,
            "calls": c,
            "input_tokens": int(i or 0),
            "output_tokens": int(o or 0),
        }
        for f, s, c, i, o in db.execute(q)
    ]
    return {
        "month_start": since,
        "limit": get_settings().ai_monthly_token_limit,
        "used": gateway.tokens_used_this_month(db, tenant.organization.id),
        "by_feature": rows,
    }


def _require_ai() -> None:
    if not gateway.ai_status()["enabled"]:
        raise HTTPException(503, "AI is not set up yet. The account owner needs to add an AI key.")


@router.post("/brand-review", response_model=JobOut, status_code=202)
def start_brand_review(
    body: BrandReviewIn,
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
):
    _require_ai()
    running = db.scalar(
        select(func.count())
        .select_from(AIJob)
        .where(
            AIJob.workspace_id == tenant.workspace.id,
            AIJob.kind == "brand_review",
            AIJob.status.in_(("queued", "running")),
        )
    )
    if running:
        raise HTTPException(409, "A brand review is already running for this workspace.")
    payload = {"focus": body.focus.strip()} if body.focus.strip() else {}
    job = jobs.enqueue(
        db,
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        user_id=tenant.user.id,
        kind="brand_review",
        payload=payload,
    )
    out = JobOut.model_validate(job)
    db.commit()
    return out


@router.get("/jobs", response_model=list[JobOut])
def list_jobs(
    kind: Literal["brand_review"] | None = None,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    items = jobs.recent_jobs(db, tenant.workspace.id)
    return [j for j in items if kind is None or j.kind == kind]


def _job(db: Session, tenant: TenantContext, job_id: uuid.UUID) -> AIJob:
    job = db.get(AIJob, job_id)
    if job is None or job.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "Task not found")
    return job


@router.get("/jobs/{job_id}", response_model=JobOut)
def get_job(
    job_id: uuid.UUID, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    return _job(db, tenant, job_id)


@router.post("/jobs/{job_id}/cancel", response_model=JobOut)
def cancel_job(
    job_id: uuid.UUID,
    tenant: TenantContext = Depends(require_permission("agents.run")),
    db: Session = Depends(get_db),
):
    job = jobs.cancel(db, _job(db, tenant, job_id))
    out = JobOut.model_validate(job)
    db.commit()
    return out
