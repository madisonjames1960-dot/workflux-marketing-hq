"""Marketing Strategy (plans), Campaigns, Content Studio and the Approval Centre."""

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.ai.models import AIJob
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.business.catalog import CHANNELS, CURRENCIES, OBJECTIVES
from app.modules.content import from_ai, service
from app.modules.content.models import (
    CAMPAIGN_STATUSES,
    CONTENT_KINDS,
    CONTENT_STATUSES,
    Campaign,
    ContentItem,
    MarketingPlan,
)

router = APIRouter(prefix="/api", tags=["content"])


def _clean(v: str) -> str:
    if any(ord(c) < 32 and c not in "\n\t\r" for c in v):
        raise ValueError("contains characters that are not allowed")
    return v.strip()


def Text(max_length: int, min_length: int = 0):  # noqa: N802
    return Annotated[
        str, Field(min_length=min_length, max_length=max_length), AfterValidator(_clean)
    ]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


def _run(db: Session, fn, *args, **kwargs):
    try:
        return fn(db, *args, **kwargs)
    except (service.ContentError, from_ai.NotContent) as exc:
        db.rollback()
        raise HTTPException(getattr(exc, "status_code", 400), str(exc)) from exc


def _done(db: Session, out):
    db.commit()
    return out


def _ai_job(db: Session, tenant: TenantContext, job_id: uuid.UUID) -> AIJob:
    job = db.get(AIJob, job_id)
    if job is None or job.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "AI work not found")
    if job.status != "succeeded" or not job.output:
        raise HTTPException(409, "This AI work is not finished")
    return job


# --- Plans (Marketing Strategy) ------------------------------------------------------------


class PlanOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    title: str
    period_start: date | None
    summary: str
    data: dict
    status: str
    source_job_id: uuid.UUID | None
    created_at: datetime


class PlanIn(_In):
    title: Text(200, 1)
    summary: Text(5000) = ""
    period_start: date | None = None


class PlanUpdate(_In):
    title: Text(200, 1) | None = None
    summary: Text(5000) | None = None
    period_start: date | None = None
    status: Literal["draft", "active", "archived"] | None = None


class FromAIPlanIn(_In):
    title: Text(200, 1) = "Marketing plan"
    period_start: date | None = None


@router.get("/plans", response_model=list[PlanOut])
def list_plans(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    return list(
        db.scalars(
            select(MarketingPlan)
            .where(MarketingPlan.workspace_id == tenant.workspace.id)
            .order_by(MarketingPlan.status != "active", MarketingPlan.created_at.desc())
        )
    )


@router.post("/plans", response_model=PlanOut, status_code=201)
def create_plan(
    body: PlanIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    plan = _run(db, service.create_plan, tenant, **body.model_dump())
    return _done(db, PlanOut.model_validate(plan))


@router.post("/plans/from-ai/{job_id}", response_model=PlanOut, status_code=201)
def plan_from_ai(
    job_id: uuid.UUID,
    body: FromAIPlanIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    job = _ai_job(db, tenant, job_id)
    if job.employee != "director":
        raise HTTPException(400, "Only the Marketing Director's plans can be saved as a plan")
    if db.scalar(select(MarketingPlan.id).where(MarketingPlan.source_job_id == job.id)):
        raise HTTPException(409, "This plan is already saved")
    fields = _run(db, lambda _db, o: from_ai.plan_from_job(o), job.output)
    plan = _run(
        db,
        service.create_plan,
        tenant,
        title=body.title,
        period_start=body.period_start,
        source_job_id=job.id,
        **fields,
    )
    return _done(db, PlanOut.model_validate(plan))


@router.patch("/plans/{plan_id}", response_model=PlanOut)
def update_plan(
    plan_id: uuid.UUID,
    body: PlanUpdate,
    tenant=Depends(require_permission("content.approve")),
    db: Session = Depends(get_db),
):
    plan = _run(db, service.get_plan, tenant, plan_id)
    fields = body.model_dump(exclude_unset=True)
    status = fields.pop("status", None)
    for k, v in fields.items():
        setattr(plan, k, v)
    if status:
        _run(db, service.set_plan_status, tenant, plan, status)
    db.flush()
    return _done(db, PlanOut.model_validate(plan))


# --- Campaigns -------------------------------------------------------------------------------


class CampaignOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    objective: str | None
    description: str
    start_date: date | None
    end_date: date | None
    channels: list
    budget: Decimal | None
    currency: str | None
    status: str
    plan_id: uuid.UUID | None
    created_at: datetime


class CampaignIn(_In):
    name: Text(200, 1) | None = None
    objective: str | None = None
    description: Text(4000) | None = None
    start_date: date | None = None
    end_date: date | None = None
    channels: list[str] | None = Field(None, max_length=14)
    budget: Decimal | None = Field(None, ge=0, le=Decimal("1000000000000"), decimal_places=2)
    currency: str | None = None
    status: Literal[CAMPAIGN_STATUSES] | None = None  # type: ignore[valid-type]
    plan_id: uuid.UUID | None = None

    def checked(self) -> dict:
        d = self.model_dump(exclude_unset=True)
        if d.get("objective") and d["objective"] not in OBJECTIVES:
            raise HTTPException(422, "Unknown goal")
        if d.get("currency") and d["currency"] not in CURRENCIES:
            raise HTTPException(422, "Unsupported currency")
        if d.get("channels"):
            bad = [c for c in d["channels"] if c not in CHANNELS]
            if bad:
                raise HTTPException(422, f"Unknown channel: {bad[0]}")
            d["channels"] = list(dict.fromkeys(d["channels"]))
        if "channels" in d and d["channels"] is None:
            d["channels"] = []
        if "description" in d and d["description"] is None:
            d["description"] = ""
        return d


@router.get("/campaigns")
def list_campaigns(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    counts = dict(
        db.execute(
            select(ContentItem.campaign_id, func.count())
            .where(
                ContentItem.workspace_id == tenant.workspace.id,
                ContentItem.campaign_id.is_not(None),
            )
            .group_by(ContentItem.campaign_id)
        ).all()
    )
    rows = db.scalars(
        select(Campaign)
        .where(Campaign.workspace_id == tenant.workspace.id)
        .order_by(Campaign.created_at.desc())
    )
    return [
        CampaignOut.model_validate(c).model_dump(mode="json")
        | {"content_count": counts.get(c.id, 0)}
        for c in rows
    ]


@router.post("/campaigns", response_model=CampaignOut, status_code=201)
def create_campaign(
    body: CampaignIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    fields = body.checked()
    if not fields.get("name"):
        raise HTTPException(422, "Name is required")
    fields.setdefault("status", "planning")
    c = _run(db, service.save_campaign, tenant, None, fields)
    return _done(db, CampaignOut.model_validate(c))


@router.patch("/campaigns/{campaign_id}", response_model=CampaignOut)
def update_campaign(
    campaign_id: uuid.UUID,
    body: CampaignIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    c = _run(db, service.get_campaign, tenant, campaign_id)
    fields = body.checked()
    if "name" in fields and not fields["name"]:
        raise HTTPException(422, "Name is required")
    c = _run(db, service.save_campaign, tenant, c, fields)
    return _done(db, CampaignOut.model_validate(c))


# --- Content Studio --------------------------------------------------------------------------


class ContentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    campaign_id: uuid.UUID | None
    kind: str
    channel: str | None
    title: str
    body: str
    notes: str
    status: str
    version: int
    scheduled_for: datetime | None
    published_at: datetime | None
    source_job_id: uuid.UUID | None
    publish_account_id: uuid.UUID | None = None
    created_by_user_id: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ContentIn(_In):
    kind: Literal[CONTENT_KINDS] | None = None  # type: ignore[valid-type]
    channel: Text(40) | None = None
    title: Text(200, 1) | None = None
    body: Text(20_000) | None = None
    notes: Text(4000) | None = None
    campaign_id: uuid.UUID | None = None
    publish_account_id: uuid.UUID | None = None


class ActionIn(_In):
    action: Literal[
        "submit",
        "approve",
        "request_changes",
        "schedule",
        "unschedule",
        "publish",
        "publish_now",
        "reopen",
        "archive",
    ]
    comment: Text(2000) = ""
    scheduled_for: datetime | None = None


class FromAIContentIn(_In):
    campaign_id: uuid.UUID | None = None
    pick: list[int] | None = Field(None, max_length=20)


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    action: str
    comment: str
    version: int
    actor_user_id: uuid.UUID | None
    created_at: datetime


@router.get("/content", response_model=list[ContentOut])
def list_content(
    status: Literal[CONTENT_STATUSES] | None = None,  # type: ignore[valid-type]
    campaign: uuid.UUID | None = None,
    q: str | None = Query(None, max_length=100),
    start: datetime | None = None,
    end: datetime | None = None,
    limit: int = Query(100, ge=1, le=300),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    stmt = select(ContentItem).where(ContentItem.workspace_id == tenant.workspace.id)
    if status:
        stmt = stmt.where(ContentItem.status == status)
    else:
        stmt = stmt.where(ContentItem.status != "archived")
    if campaign:
        stmt = stmt.where(ContentItem.campaign_id == campaign)
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(or_(ContentItem.title.ilike(like), ContentItem.body.ilike(like)))
    if start:
        stmt = stmt.where(ContentItem.scheduled_for >= start)
    if end:
        stmt = stmt.where(ContentItem.scheduled_for < end)
    return list(db.scalars(stmt.order_by(ContentItem.updated_at.desc()).limit(limit)))


@router.get("/content/summary")
def content_summary(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    rows = db.execute(
        select(ContentItem.status, func.count())
        .where(ContentItem.workspace_id == tenant.workspace.id)
        .group_by(ContentItem.status)
    ).all()
    return {s: 0 for s in CONTENT_STATUSES} | dict(rows)


@router.post("/content", response_model=ContentOut, status_code=201)
def create_content(
    body: ContentIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    fields = body.model_dump(exclude_unset=True)
    if not fields.get("title") or not fields.get("kind"):
        raise HTTPException(422, "Title and type are required")
    fields.setdefault("body", "")
    fields.setdefault("notes", "")
    item = _run(db, service.create_item, tenant, fields)
    return _done(db, ContentOut.model_validate(item))


@router.post("/content/from-ai/{job_id}", response_model=list[ContentOut], status_code=201)
def content_from_ai(
    job_id: uuid.UUID,
    body: FromAIContentIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    job = _ai_job(db, tenant, job_id)
    if db.scalar(select(ContentItem.id).where(ContentItem.source_job_id == job.id).limit(1)):
        raise HTTPException(409, "This work is already saved to the Content Studio")
    try:
        pieces = from_ai.items_from_job(
            job.employee, job.task_type, job.output, (job.input or {}).get("inputs")
        )
    except from_ai.NotContent as exc:
        raise HTTPException(400, str(exc)) from exc
    if body.pick is not None:
        if any(i < 0 or i >= len(pieces) for i in body.pick):
            raise HTTPException(422, "Unknown piece")
        pieces = [pieces[i] for i in dict.fromkeys(body.pick)]
    out = []
    for p in pieces:
        if body.campaign_id:
            p["campaign_id"] = body.campaign_id
        out.append(
            ContentOut.model_validate(
                _run(db, service.create_item, tenant, p, source_job_id=job.id)
            )
        )
    return _done(db, out)


@router.get("/content/{item_id}")
def get_content(
    item_id: uuid.UUID, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    item = _run(db, service.get_item, tenant, item_id)
    return {
        "item": ContentOut.model_validate(item).model_dump(mode="json"),
        "history": [
            ReviewOut.model_validate(r).model_dump(mode="json") for r in service.history(db, item)
        ],
    }


@router.patch("/content/{item_id}", response_model=ContentOut)
def update_content(
    item_id: uuid.UUID,
    body: ContentIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    item = _run(db, service.get_item, tenant, item_id)
    fields = body.model_dump(exclude_unset=True)
    if "title" in fields and not fields["title"]:
        raise HTTPException(422, "Title is required")
    for k in ("body", "notes"):
        if k in fields and fields[k] is None:
            fields[k] = ""
    item = _run(db, service.update_item, tenant, item, fields)
    return _done(db, ContentOut.model_validate(item))


@router.post("/content/{item_id}/action", response_model=ContentOut)
def content_action(
    item_id: uuid.UUID,
    body: ActionIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    item = _run(db, service.get_item, tenant, item_id)
    item = _run(
        db,
        service.transition,
        tenant,
        item,
        body.action,
        comment=body.comment,
        scheduled_for=body.scheduled_for,
    )
    return _done(db, ContentOut.model_validate(item))
