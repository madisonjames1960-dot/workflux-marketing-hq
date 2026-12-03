"""AI status, usage, and background jobs for the current workspace."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import gateway, jobs
from app.ai import tasks as _tasks  # noqa: F401  (registers job handlers)
from app.ai.models import AIJob, AIUsageRecord
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission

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


def _route_kind(db: Session) -> str | None:
    """Which provider answers 'smart' work right now: a real one, 'practice', or None."""
    try:
        return gateway.resolve_route(db, "smart").kind
    except gateway.AINotConfigured:
        return None


@router.get("/status")
def status(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)) -> dict:
    kind = _route_kind(db)
    return {
        "enabled": kind not in (None, "practice"),
        "practice_only": kind == "practice",
        "spent_usd": str(gateway.spent_this_month(db, tenant.organization.id)),
        "budget_usd": str(gateway.monthly_budget(db, tenant.organization.id)),
    }


@router.get("/usage")
def usage(
    tenant: TenantContext = Depends(require_permission("billing.manage")),
    db: Session = Depends(get_db),
) -> dict:
    q = (
        select(
            AIUsageRecord.purpose,
            AIUsageRecord.status,
            func.count(),
            func.coalesce(func.sum(AIUsageRecord.cost_usd), 0),
        )
        .where(
            AIUsageRecord.organization_id == tenant.organization.id,
            AIUsageRecord.created_at >= gateway.month_start(),
        )
        .group_by(AIUsageRecord.purpose, AIUsageRecord.status)
    )
    rows = [
        {"purpose": p, "status": st, "calls": c, "cost_usd": str(cost)}
        for p, st, c, cost in db.execute(q)
    ]
    return {
        "spent_usd": str(gateway.spent_this_month(db, tenant.organization.id)),
        "budget_usd": str(gateway.monthly_budget(db, tenant.organization.id)),
        "by_purpose": rows,
    }


def _require_ai(db: Session) -> None:
    if _route_kind(db) in (None, "practice"):
        raise HTTPException(503, "AI is not set up yet. The account owner needs to add an AI key.")


@router.post("/brand-review", response_model=JobOut, status_code=202)
def start_brand_review(
    body: BrandReviewIn,
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
):
    _require_ai(db)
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
