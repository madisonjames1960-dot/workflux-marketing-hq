"""Strategy, campaigns, content and the approval history. Tenant data (RLS, migration 0014)."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey

CONTENT_KINDS = ("social_post", "blog_post", "email", "whatsapp", "ad", "design_brief", "other")
CONTENT_STATUSES = (
    "draft",
    "in_review",
    "changes_requested",
    "approved",
    "scheduled",
    "published",
    "archived",
)
REVIEW_ACTIONS = (
    "submitted",
    "approved",
    "changes_requested",
    "scheduled",
    "unscheduled",
    "published",
    "reopened",
    "archived",
)
CAMPAIGN_STATUSES = ("planning", "active", "paused", "completed")
PLAN_STATUSES = ("draft", "active", "archived")


def _org():
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )


def _ws():
    return mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )


def _user():
    return mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"))


def _job():
    return mapped_column(UUID(as_uuid=True), ForeignKey("ai_jobs.id", ondelete="SET NULL"))


class MarketingPlan(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "marketing_plans"
    __table_args__ = (CheckConstraint(f"status IN {PLAN_STATUSES}", name="status_valid"),)

    organization_id: Mapped[uuid.UUID] = _org()
    workspace_id: Mapped[uuid.UUID] = _ws()
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    period_start: Mapped[date | None] = mapped_column(Date)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    source_job_id: Mapped[uuid.UUID | None] = _job()
    created_by_user_id: Mapped[uuid.UUID | None] = _user()


class Campaign(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "campaigns"
    __table_args__ = (
        CheckConstraint(f"status IN {CAMPAIGN_STATUSES}", name="status_valid"),
        CheckConstraint(
            "end_date IS NULL OR start_date IS NULL OR end_date >= start_date", name="dates_valid"
        ),
        CheckConstraint("budget IS NULL OR budget >= 0", name="budget_positive"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    workspace_id: Mapped[uuid.UUID] = _ws()
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    objective: Mapped[str | None] = mapped_column(String(40))
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    channels: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    budget: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="planning")
    plan_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("marketing_plans.id", ondelete="SET NULL")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = _user()


class ContentItem(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "content_items"
    __table_args__ = (
        CheckConstraint(f"status IN {CONTENT_STATUSES}", name="status_valid"),
        CheckConstraint(f"kind IN {CONTENT_KINDS}", name="kind_valid"),
        CheckConstraint(
            "status <> 'scheduled' OR scheduled_for IS NOT NULL", name="scheduled_has_time"
        ),
        Index("ix_content_items_ws_status", "workspace_id", "status"),
        Index("ix_content_items_ws_scheduled", "workspace_id", "scheduled_for"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    workspace_id: Mapped[uuid.UUID] = _ws()
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="SET NULL"), index=True
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    channel: Mapped[str | None] = mapped_column(String(40))
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    scheduled_for: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Where it is posted automatically when the time comes (None = post it yourself).
    publish_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("connected_accounts.id", ondelete="SET NULL")
    )
    source_job_id: Mapped[uuid.UUID | None] = _job()
    created_by_user_id: Mapped[uuid.UUID | None] = _user()
    updated_by_user_id: Mapped[uuid.UUID | None] = _user()


class ContentReview(UUIDPrimaryKey, Base):
    """Approval history: one row per step (submitted, approved, changes requested, ...).
    Append-only (RLS has no update/delete policy)."""

    __tablename__ = "content_reviews"
    __table_args__ = (CheckConstraint(f"action IN {REVIEW_ACTIONS}", name="action_valid"),)

    organization_id: Mapped[uuid.UUID] = _org()
    workspace_id: Mapped[uuid.UUID] = _ws()
    content_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("content_items.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_user_id: Mapped[uuid.UUID | None] = _user()
    action: Mapped[str] = mapped_column(String(30), nullable=False)
    comment: Mapped[str] = mapped_column(Text, nullable=False, default="")
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )
