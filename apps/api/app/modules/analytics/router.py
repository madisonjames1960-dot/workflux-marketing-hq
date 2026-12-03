"""Analytics and reports for the current workspace.

Every number here is counted from the workspace's own records (content, approvals, posts,
leads, AI use) or typed in by the team (channel numbers). Nothing is estimated or invented.
"""

from __future__ import annotations

import csv
import io
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session, aliased

from app.ai.gateway import monthly_budget, spent_this_month
from app.ai.models import AIJob, AIUsageRecord
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.analytics.models import ChannelMetric
from app.modules.content.models import ContentItem, ContentReview
from app.modules.crm.models import LEAD_STAGES, Lead
from app.modules.integrations.models import PublishAttempt

router = APIRouter(prefix="/api/analytics", tags=["analytics"])


def _since(days: int) -> datetime:
    return datetime.now(UTC) - timedelta(days=days)


ALLOWED_DAYS = (7, 30, 90, 365)


def _check_days(days: int) -> None:
    if days not in ALLOWED_DAYS:
        raise HTTPException(422, "Choose 7, 30, 90 or 365 days")


def overview_numbers(db: Session, tenant: TenantContext, days: int) -> dict:
    _check_days(days)
    ws, since = tenant.workspace.id, _since(days)

    def count(stmt) -> int:
        return int(db.scalar(stmt) or 0)

    # Content and approvals.
    created = count(
        select(func.count())
        .select_from(ContentItem)
        .where(ContentItem.workspace_id == ws, ContentItem.created_at >= since)
    )
    published = count(
        select(func.count())
        .select_from(ContentItem)
        .where(ContentItem.workspace_id == ws, ContentItem.published_at >= since)
    )
    waiting = count(
        select(func.count())
        .select_from(ContentItem)
        .where(ContentItem.workspace_id == ws, ContentItem.status == "in_review")
    )
    by_channel = [
        {"channel": c or "not set", "published": n}
        for c, n in db.execute(
            select(ContentItem.channel, func.count())
            .where(ContentItem.workspace_id == ws, ContentItem.published_at >= since)
            .group_by(ContentItem.channel)
            .order_by(func.count().desc())
        )
    ]
    sub, appr = aliased(ContentReview), aliased(ContentReview)
    # Time from "sent for approval" to "approved" for the same version.
    wait = db.scalar(
        select(func.avg(func.extract("epoch", appr.created_at - sub.created_at)))
        .select_from(sub)
        .join(
            appr,
            and_(
                appr.content_item_id == sub.content_item_id,
                appr.version == sub.version,
                appr.action == "approved",
                appr.created_at >= sub.created_at,
            ),
        )
        .where(sub.workspace_id == ws, sub.action == "submitted", appr.created_at >= since)
    )
    posts_ok = count(
        select(func.count())
        .select_from(PublishAttempt)
        .where(
            PublishAttempt.workspace_id == ws,
            PublishAttempt.created_at >= since,
            PublishAttempt.status == "ok",
        )
    )
    posts_failed = count(
        select(func.count())
        .select_from(PublishAttempt)
        .where(
            PublishAttempt.workspace_id == ws,
            PublishAttempt.created_at >= since,
            PublishAttempt.status == "error",
        )
    )

    # Leads.
    new_leads = count(
        select(func.count())
        .select_from(Lead)
        .where(Lead.workspace_id == ws, Lead.created_at >= since)
    )
    by_source = [
        {"source": s, "leads": n}
        for s, n in db.execute(
            select(Lead.source, func.count())
            .where(Lead.workspace_id == ws, Lead.created_at >= since)
            .group_by(Lead.source)
            .order_by(func.count().desc())
        )
    ]
    stages = dict(
        db.execute(
            select(Lead.stage, func.count()).where(Lead.workspace_id == ws).group_by(Lead.stage)
        ).all()
    )
    won = count(
        select(func.count())
        .select_from(Lead)
        .where(Lead.workspace_id == ws, Lead.stage == "won", Lead.won_at >= since)
    )
    lost = count(
        select(func.count())
        .select_from(Lead)
        .where(Lead.workspace_id == ws, Lead.stage == "lost", Lead.updated_at >= since)
    )
    won_value = {
        c or "": str(v)
        for c, v in db.execute(
            select(Lead.currency, func.sum(Lead.value))
            .where(
                Lead.workspace_id == ws,
                Lead.stage == "won",
                Lead.won_at >= since,
                Lead.value.is_not(None),
            )
            .group_by(Lead.currency)
        )
    }
    days_to_win = db.scalar(
        select(func.avg(func.extract("epoch", Lead.won_at - Lead.created_at))).where(
            Lead.workspace_id == ws, Lead.won_at >= since
        )
    )

    # AI.
    ai_tasks = count(
        select(func.count())
        .select_from(AIJob)
        .where(
            AIJob.workspace_id == ws,
            AIJob.created_at >= since,
            AIJob.status == "succeeded",
            AIJob.kind != "publish_content",
        )
    )
    ai_by_employee = [
        {"employee": e or "brand_manager", "tasks": n}
        for e, n in db.execute(
            select(AIJob.employee, func.count())
            .where(
                AIJob.workspace_id == ws,
                AIJob.created_at >= since,
                AIJob.status == "succeeded",
                AIJob.kind != "publish_content",
            )
            .group_by(AIJob.employee)
            .order_by(func.count().desc())
        )
    ]
    ai_cost_ws = db.scalar(
        select(func.coalesce(func.sum(AIUsageRecord.cost_usd), 0)).where(
            AIUsageRecord.workspace_id == ws, AIUsageRecord.created_at >= since
        )
    )

    return {
        "period_days": days,
        "content": {
            "created": created,
            "published": published,
            "waiting_for_approval": waiting,
            "published_by_channel": by_channel,
            "avg_hours_to_approve": round(float(wait) / 3600, 1) if wait else None,
            "auto_posts_ok": posts_ok,
            "auto_posts_failed": posts_failed,
        },
        "leads": {
            "new": new_leads,
            "by_source": by_source,
            "by_stage": {s: stages.get(s, 0) for s in LEAD_STAGES},
            "won": won,
            "lost": lost,
            "win_rate_percent": round(100 * won / (won + lost)) if won + lost else None,
            "won_value": won_value,
            "avg_days_to_win": round(float(days_to_win) / 86400, 1) if days_to_win else None,
        },
        "ai": {
            "tasks_done": ai_tasks,
            "by_employee": ai_by_employee,
            "cost_usd_this_period": str(ai_cost_ws),
            "org_spent_this_month_usd": str(spent_this_month(db, tenant.organization.id)),
            "org_budget_usd": str(monthly_budget(db, tenant.organization.id)),
        },
    }


def weekly_series(db: Session, tenant: TenantContext, weeks: int = 12) -> list[dict]:
    ws = tenant.workspace.id
    start = (datetime.now(UTC) - timedelta(weeks=weeks)).date()
    start -= timedelta(days=start.weekday())  # Monday
    lw = func.date_trunc("week", Lead.created_at)
    pw = func.date_trunc("week", ContentItem.published_at)
    leads = dict(
        db.execute(
            select(lw, func.count())
            .where(Lead.workspace_id == ws, Lead.created_at >= start)
            .group_by(lw)
        ).all()
    )
    pubs = dict(
        db.execute(
            select(pw, func.count())
            .where(ContentItem.workspace_id == ws, ContentItem.published_at >= start)
            .group_by(pw)
        ).all()
    )
    leads = {k.date(): v for k, v in leads.items()}
    pubs = {k.date(): v for k, v in pubs.items()}
    out = []
    for i in range(weeks + 1):
        d = start + timedelta(weeks=i)
        out.append({"week": d.isoformat(), "leads": leads.get(d, 0), "published": pubs.get(d, 0)})
    return out


@router.get("/overview")
def overview(
    days: int = Query(30),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    return overview_numbers(db, tenant, days) | {"weekly": weekly_series(db, tenant)}


@router.get("/export.csv")
def export(
    days: int = Query(30),
    tenant=Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    data = overview_numbers(db, tenant, days)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["section", "measure", "value"])

    def flat(prefix: str, value) -> None:
        if isinstance(value, dict):
            for k, v in value.items():
                flat(f"{prefix}.{k}" if prefix else k, v)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                flat(f"{prefix}[{i}]", v)
        else:
            section, _, measure = prefix.partition(".")
            w.writerow([section, measure, "" if value is None else value])

    flat("", data)
    for row in weekly_series(db, tenant):
        w.writerow(["weekly", row["week"], f"leads={row['leads']} published={row['published']}"])
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="report-last-{days}-days.csv"',
            "Cache-Control": "no-store",
        },
    )


# --- Channel numbers typed in by the team ----------------------------------------------------


class MetricIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: str = Field(min_length=1, max_length=40, pattern=r"^[a-z0-9_]+$")
    month: date
    followers: int | None = Field(None, ge=0, le=2_000_000_000)
    reach: int | None = Field(None, ge=0, le=2_000_000_000)
    engagements: int | None = Field(None, ge=0, le=2_000_000_000)
    clicks: int | None = Field(None, ge=0, le=2_000_000_000)
    messages: int | None = Field(None, ge=0, le=2_000_000_000)
    notes: str = Field("", max_length=1000)


@router.get("/channel-metrics")
def list_metrics(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(ChannelMetric)
        .where(ChannelMetric.workspace_id == tenant.workspace.id)
        .order_by(ChannelMetric.month.desc(), ChannelMetric.channel)
        .limit(240)
    )
    return [
        {
            "channel": r.channel,
            "month": r.month,
            "followers": r.followers,
            "reach": r.reach,
            "engagements": r.engagements,
            "clicks": r.clicks,
            "messages": r.messages,
            "notes": r.notes,
        }
        for r in rows
    ]


@router.put("/channel-metrics")
def save_metric(
    body: MetricIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    from app.modules.business.catalog import CHANNELS

    if body.channel not in CHANNELS:
        raise HTTPException(422, "Unknown channel")
    month = body.month.replace(day=1)
    if month > date.today():
        raise HTTPException(422, "That month has not happened yet")
    row = db.scalar(
        select(ChannelMetric).where(
            ChannelMetric.workspace_id == tenant.workspace.id,
            ChannelMetric.channel == body.channel,
            ChannelMetric.month == month,
        )
    )
    if row is None:
        row = ChannelMetric(
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            channel=body.channel,
            month=month,
        )
        db.add(row)
    for k in ("followers", "reach", "engagements", "clicks", "messages", "notes"):
        setattr(row, k, getattr(body, k))
    db.commit()
    return {"saved": True, "month": month}


# --- AI report -------------------------------------------------------------------------------


def report_numbers_text(db: Session, tenant: TenantContext, days: int) -> str:
    d = overview_numbers(db, tenant, days)
    c, ld, ai = d["content"], d["leads"], d["ai"]
    lines = [
        f"Period: last {days} days.",
        f"Content: {c['created']} created, {c['published']} published, "
        f"{c['waiting_for_approval']} waiting for approval.",
        "Published by channel: "
        + (
            ", ".join(f"{x['channel']} {x['published']}" for x in c["published_by_channel"])
            or "none"
        ),
        f"Average hours to approve: {c['avg_hours_to_approve']}",
        f"Automatic posts: {c['auto_posts_ok']} ok, {c['auto_posts_failed']} failed.",
        f"Leads: {ld['new']} new. By source: "
        + (", ".join(f"{x['source']} {x['leads']}" for x in ld["by_source"]) or "none"),
        "Pipeline now: " + ", ".join(f"{k} {v}" for k, v in ld["by_stage"].items()),
        f"Won {ld['won']}, lost {ld['lost']}, win rate {ld['win_rate_percent']}%. "
        f"Won value: {ld['won_value'] or 'none'}. Average days to win: {ld['avg_days_to_win']}",
    ]
    for m in list_metrics(tenant, db)[:12]:
        lines.append(
            f"{m['channel']} {m['month']}: followers {m['followers']}, reach "
            f"{m['reach']}, engagements {m['engagements']}, clicks {m['clicks']}, "
            f"messages {m['messages']}"
        )
    lines.append(f"AI tasks done: {ai['tasks_done']}")
    return "\n".join(lines)[:4000]


@router.post("/ai-report", status_code=202)
def ai_report(
    days: int = Query(30),
    tenant=Depends(require_permission("agents.run")),
    db: Session = Depends(get_db),
):
    """Ask the Analytics Analyst to explain the real numbers and suggest next steps."""
    from app.ai import jobs
    from app.ai.router import JobOut, _require_ai

    _require_ai(db)
    job = jobs.enqueue(
        db,
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        user_id=tenant.user.id,
        kind="employee_task",
        payload={
            "employee": "analyst",
            "task": "performance_review",
            "inputs": {"numbers": report_numbers_text(db, tenant, days)},
        },
        employee="analyst",
        task_type="performance_review",
    )
    out = JobOut.model_validate(job)
    db.commit()
    return out
