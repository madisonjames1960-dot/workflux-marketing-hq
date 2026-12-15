"""Content workflow, campaigns and plans. Callers own the transaction.

Content life cycle (the approval engine):

    draft --submit--> in_review --approve--> approved --schedule--> scheduled --publish--> published
                         |                      ^  \\--publish (now)-----------------------^
                         \\--request changes--> changes_requested --edit/submit--> in_review

- Changing the text or title of approved or scheduled content sends it back to draft:
  whatever goes out is always exactly what was approved.
- Approving, scheduling and marking as published need the "content.approve" permission.
- Every step is written to the append-only approval history and the audit log.
"""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.deps import TenantContext
from app.modules.audit.service import record_event
from app.modules.content.models import Campaign, ContentItem, ContentReview, MarketingPlan


class ContentError(ValueError):
    def __init__(self, message: str, status_code: int = 400) -> None:
        super().__init__(message)
        self.status_code = status_code


EDITABLE = ("draft", "changes_requested", "in_review", "approved", "scheduled")
APPROVER_ACTIONS = {
    "approve",
    "request_changes",
    "schedule",
    "unschedule",
    "publish",
    "publish_now",
}

# action -> (allowed from, new status, review action)
TRANSITIONS: dict[str, tuple[tuple[str, ...], str, str]] = {
    "submit": (("draft", "changes_requested"), "in_review", "submitted"),
    "approve": (("in_review",), "approved", "approved"),
    "request_changes": (("in_review",), "changes_requested", "changes_requested"),
    "schedule": (("approved",), "scheduled", "scheduled"),
    "unschedule": (("scheduled",), "approved", "unscheduled"),
    "publish": (("approved", "scheduled"), "published", "published"),
    # Post it through its connected account right away (the background task marks it
    # published once the post went out).
    "publish_now": (("approved", "scheduled"), "approved", "scheduled"),
    "reopen": (("archived", "published"), "draft", "reopened"),
    "archive": (
        ("draft", "changes_requested", "in_review", "approved", "scheduled", "published"),
        "archived",
        "archived",
    ),
}


def _audit(db, tenant: TenantContext, action: str, target_type: str, target_id, details=None):
    record_event(
        db,
        action=action,
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type=target_type,
        target_id=str(target_id),
        details=details or {},
    )


def _in_workspace(obj, tenant: TenantContext, what: str):
    if obj is None or obj.workspace_id != tenant.workspace.id:
        raise ContentError(f"{what} not found", 404)
    return obj


# --- Plans -------------------------------------------------------------------------------


def get_plan(db: Session, tenant: TenantContext, plan_id: uuid.UUID) -> MarketingPlan:
    return _in_workspace(db.get(MarketingPlan, plan_id), tenant, "Plan")


def create_plan(
    db: Session,
    tenant: TenantContext,
    *,
    title: str,
    summary: str = "",
    data: dict | None = None,
    period_start: date | None = None,
    source_job_id=None,
) -> MarketingPlan:
    plan = MarketingPlan(
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        title=title,
        summary=summary,
        data=data or {},
        period_start=period_start,
        status="draft",
        source_job_id=source_job_id,
        created_by_user_id=tenant.user.id,
    )
    db.add(plan)
    db.flush()
    _audit(db, tenant, "plan.created", "marketing_plan", plan.id)
    return plan


def set_plan_status(db: Session, tenant: TenantContext, plan: MarketingPlan, status: str):
    if status == "active":  # one active plan per workspace
        for other in db.scalars(
            select(MarketingPlan).where(
                MarketingPlan.workspace_id == tenant.workspace.id,
                MarketingPlan.status == "active",
                MarketingPlan.id != plan.id,
            )
        ):
            other.status = "archived"
    plan.status = status
    db.flush()
    _audit(db, tenant, "plan.status_changed", "marketing_plan", plan.id, {"status": status})
    return plan


# --- Campaigns ---------------------------------------------------------------------------


def get_campaign(db: Session, tenant: TenantContext, campaign_id: uuid.UUID) -> Campaign:
    return _in_workspace(db.get(Campaign, campaign_id), tenant, "Campaign")


def save_campaign(
    db: Session, tenant: TenantContext, campaign: Campaign | None, fields: dict
) -> Campaign:
    if fields.get("plan_id"):
        get_plan(db, tenant, fields["plan_id"])
    if campaign is None:
        campaign = Campaign(
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            created_by_user_id=tenant.user.id,
        )
        db.add(campaign)
        action = "campaign.created"
    else:
        action = "campaign.updated"
    for k, v in fields.items():
        setattr(campaign, k, v)
    start, end = campaign.start_date, campaign.end_date
    if start and end and end < start:
        raise ContentError("The end date must be on or after the start date")
    if campaign.budget is not None and not campaign.currency:
        raise ContentError("Choose a currency for the budget")
    db.flush()
    _audit(db, tenant, action, "campaign", campaign.id, {"fields": sorted(fields)})
    return campaign


# --- Content -----------------------------------------------------------------------------


def get_item(db: Session, tenant: TenantContext, item_id: uuid.UUID) -> ContentItem:
    return _in_workspace(db.get(ContentItem, item_id), tenant, "Content")


def _review(db, tenant, item: ContentItem, action: str, comment: str = "") -> None:
    db.add(
        ContentReview(
            organization_id=item.organization_id,
            workspace_id=item.workspace_id,
            content_item_id=item.id,
            actor_user_id=tenant.user.id,
            action=action,
            comment=comment,
            version=item.version,
        )
    )


def create_item(
    db: Session, tenant: TenantContext, fields: dict, source_job_id=None
) -> ContentItem:
    if fields.get("campaign_id"):
        get_campaign(db, tenant, fields["campaign_id"])
    set_publish_account(db, tenant, fields.get("publish_account_id"))
    item = ContentItem(
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        status="draft",
        version=1,
        source_job_id=source_job_id,
        created_by_user_id=tenant.user.id,
        updated_by_user_id=tenant.user.id,
        **fields,
    )
    db.add(item)
    db.flush()
    _audit(
        db,
        tenant,
        "content.created",
        "content_item",
        item.id,
        {"kind": item.kind, "from_ai": source_job_id is not None},
    )
    return item


def update_item(db: Session, tenant: TenantContext, item: ContentItem, fields: dict) -> ContentItem:
    if item.status not in EDITABLE:
        raise ContentError("Published or archived content cannot be edited. Reopen it first.", 409)
    if fields.get("campaign_id"):
        get_campaign(db, tenant, fields["campaign_id"])
    if "publish_account_id" in fields:
        set_publish_account(db, tenant, fields["publish_account_id"])
    target_changed = (
        "publish_account_id" in fields and fields["publish_account_id"] != item.publish_account_id
    )
    words_changed = any(
        k in fields and fields[k] != getattr(item, k) for k in ("title", "body", "kind", "channel")
    )
    for k, v in fields.items():
        setattr(item, k, v)
    if words_changed:
        item.version += 1
        if item.status in ("in_review", "approved", "scheduled"):
            # What goes out must be exactly what was approved: start the review again.
            item.status = "draft"
            item.scheduled_for = None
            _review(db, tenant, item, "reopened", "Edited after review; needs approval again")
    if target_changed and not words_changed and item.status == "scheduled":
        # A new destination needs a new schedule (the queued post will be skipped).
        item.status = "approved"
        item.scheduled_for = None
        _review(db, tenant, item, "unscheduled", "Where to post changed; schedule again")
    item.updated_by_user_id = tenant.user.id
    db.flush()
    _audit(db, tenant, "content.updated", "content_item", item.id, {"fields": sorted(fields)})
    return item


def transition(
    db: Session,
    tenant: TenantContext,
    item: ContentItem,
    action: str,
    *,
    comment: str = "",
    scheduled_for: datetime | None = None,
) -> ContentItem:
    if action not in TRANSITIONS:
        raise ContentError("Unknown action")
    if action in APPROVER_ACTIONS and "content.approve" not in tenant.permissions:
        raise ContentError("Only people who can approve content can do this", 403)
    allowed_from, new_status, review_action = TRANSITIONS[action]
    if item.status not in allowed_from:
        raise ContentError(
            f"This can't be done while the content is {item.status.replace('_', ' ')}", 409
        )
    if action == "request_changes" and not comment.strip():
        raise ContentError("Say what needs to change")
    if action == "submit" and not item.body.strip():
        raise ContentError("Add the text before sending it for approval")
    if action == "schedule":
        if scheduled_for is None:
            raise ContentError("Choose a date and time")
        if scheduled_for.tzinfo is None:
            raise ContentError("The time must include a time zone")
        if scheduled_for <= datetime.now(UTC):
            raise ContentError("Choose a time in the future")
        item.scheduled_for = scheduled_for
    if action == "publish_now" and item.publish_account_id is None:
        raise ContentError("Choose where to post it first, or use Mark as published")
    if action == "publish_now":
        item.scheduled_for = datetime.now(UTC)
        new_status = "scheduled"
    if action == "unschedule":
        item.scheduled_for = None
    if action == "publish":
        item.published_at = datetime.now(UTC)
    if action == "reopen":
        item.published_at = None
        item.scheduled_for = None
    item.status = new_status
    item.updated_by_user_id = tenant.user.id
    _review(db, tenant, item, review_action, comment.strip()[:2000])
    db.flush()
    if new_status == "scheduled" and item.publish_account_id is not None:
        _queue_publish(db, tenant, item)
    _audit(
        db, tenant, f"content.{review_action}", "content_item", item.id, {"version": item.version}
    )
    return item


def _queue_publish(db: Session, tenant: TenantContext, item: ContentItem) -> None:
    """Post it automatically at its time. The task re-checks everything before sending."""
    from app.ai import jobs
    from app.modules.integrations.models import ConnectedAccount

    account = db.get(ConnectedAccount, item.publish_account_id)
    if account is None or account.workspace_id != item.workspace_id:
        raise ContentError("The chosen connection no longer exists")
    if account.status == "disabled":
        raise ContentError("The chosen connection is switched off")
    jobs.enqueue(
        db,
        organization_id=item.organization_id,
        workspace_id=item.workspace_id,
        user_id=tenant.user.id,
        kind="publish_content",
        payload={"item_id": str(item.id), "account_id": str(account.id), "version": item.version},
        task_type="publish",
        run_after=item.scheduled_for,
    )


def set_publish_account(db: Session, tenant: TenantContext, account_id) -> None:
    from app.modules.integrations.models import PUBLISH_PROVIDERS, ConnectedAccount

    if account_id is None:
        return
    account = db.get(ConnectedAccount, account_id)
    if account is None or account.workspace_id != tenant.workspace.id:
        raise ContentError("Connection not found", 404)
    if account.provider not in PUBLISH_PROVIDERS:
        raise ContentError("This connection cannot post content")


def history(db: Session, item: ContentItem) -> list[ContentReview]:
    return list(
        db.scalars(
            select(ContentReview)
            .where(ContentReview.content_item_id == item.id)
            .order_by(ContentReview.created_at, ContentReview.id)
        )
    )
