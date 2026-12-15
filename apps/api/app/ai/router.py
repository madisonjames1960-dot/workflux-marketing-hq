"""AI status, usage, and background jobs for the current workspace."""

import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import employees, gateway, jobs
from app.ai import tasks as _tasks  # noqa: F401  (registers job handlers)
from app.ai import tasks as tasks_mod
from app.ai.models import AIEmployeeSetting, AIJob, AIUsageRecord
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.audit.service import record_event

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
    employee: str | None = None
    task_type: str | None = None
    parent_job_id: uuid.UUID | None = None
    input: dict | None = None

    @model_validator(mode="after")
    def _hide_found_people(self):
        # People found with Monid are shown only on the Leads page, to owners and admins.
        if self.kind == "find_leads" and self.output:
            self.output = {
                "people_found": self.output.get("found", 0),
                "next_step": "Open Leads, then Find new leads, to choose who to save.",
            }
        return self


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
    kind: Literal["brand_review", "employee_task"] | None = None,
    employee: str | None = Query(None, max_length=40),
    parent: uuid.UUID | None = None,
    limit: int = Query(30, ge=1, le=100),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    q = select(AIJob).where(AIJob.workspace_id == tenant.workspace.id)
    # Chat replies live in Team Chat and campaign sending on the campaign page, not here.
    q = q.where(AIJob.kind.not_in(("chat_turn", "campaign_send")))
    if kind:
        q = q.where(AIJob.kind == kind)
    if employee:
        q = q.where(AIJob.employee == employee)
    if parent:
        q = q.where(AIJob.parent_job_id == parent)
    return list(db.scalars(q.order_by(AIJob.created_at.desc()).limit(limit)))


# --- AI employees -----------------------------------------------------------------------

MAX_ACTIVE_PER_WORKSPACE = 8


class EmployeeSettingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool | None = None
    instructions: str | None = Field(None, max_length=1000)


class EmployeeTaskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str = Field(min_length=1, max_length=60)
    inputs: dict = Field(default_factory=dict)


@router.get("/employees")
def list_employees(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    settings = tasks_mod.employee_settings(db, tenant.workspace.id)
    out = []
    for e in employees.catalog():
        row = settings.get(e["code"])
        e["enabled"] = row is None or row.enabled
        e["instructions"] = row.instructions if row else ""
        out.append(e)
    return out


@router.patch("/employees/{code}")
def update_employee(
    code: str,
    body: EmployeeSettingIn,
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
):
    if code not in employees.BY_CODE:
        raise HTTPException(404, "AI employee not found")
    row = tasks_mod.employee_settings(db, tenant.workspace.id).get(code)
    if row is None:
        row = AIEmployeeSetting(
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            employee=code,
            enabled=True,
            instructions="",
        )
        db.add(row)
    if body.enabled is not None:
        row.enabled = body.enabled
    if body.instructions is not None:
        row.instructions = body.instructions.strip()
    db.flush()
    record_event(
        db,
        action="ai_employee.updated",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="ai_employee",
        target_id=code,
        details={"enabled": row.enabled, "has_instructions": bool(row.instructions)},
    )
    out = {"code": code, "enabled": row.enabled, "instructions": row.instructions}
    db.commit()
    return out


@router.post("/employees/{code}/tasks", response_model=JobOut, status_code=202)
def start_employee_task(
    code: str,
    body: EmployeeTaskIn,
    tenant: TenantContext = Depends(require_permission("agents.run")),
    db: Session = Depends(get_db),
):
    found = employees.find_task(code, body.task)
    if not found:
        raise HTTPException(404, "AI employee or task not found")
    _, task = found
    try:
        inputs = employees.clean_inputs(task, body.inputs)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    row = tasks_mod.employee_settings(db, tenant.workspace.id).get(code)
    if row is not None and not row.enabled:
        raise HTTPException(409, "This AI employee is switched off for this workspace")
    _require_ai(db)
    active = db.scalar(
        select(func.count())
        .select_from(AIJob)
        .where(AIJob.workspace_id == tenant.workspace.id, AIJob.status.in_(("queued", "running")))
    )
    if active >= MAX_ACTIVE_PER_WORKSPACE:
        raise HTTPException(429, "Your AI team is busy. Wait for some tasks to finish.")
    job = jobs.enqueue(
        db,
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        user_id=tenant.user.id,
        kind="employee_task",
        payload={"employee": code, "task": body.task, "inputs": inputs},
        employee=code,
        task_type=body.task,
    )
    out = JobOut.model_validate(job)
    db.commit()
    return out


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
