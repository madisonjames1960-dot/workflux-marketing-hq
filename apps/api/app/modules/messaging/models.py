"""Email & SMS: audiences (saved lead filters) and the do-not-contact list.

Tenant data (RLS, migration 0023). Contacts are the existing leads; nothing is copied.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey

CHANNELS = ("email", "sms")
# unsubscribed / stop_reply / complained are the person's own choice and can never be undone
# by the business. bounced and manual entries can be removed.
SUPPRESSION_REASONS = ("unsubscribed", "stop_reply", "complained", "bounced", "manual")
PERMANENT_REASONS = ("unsubscribed", "stop_reply", "complained")

# How a business sends. Email: any SMTP server, the Resend API, or any HTTP email API.
# SMS (stage 3): Twilio or any HTTP SMS API.
EMAIL_PROVIDERS = ("smtp", "resend", "http_email")
SMS_PROVIDERS = ("twilio", "http_sms")
PROVIDERS = EMAIL_PROVIDERS + SMS_PROVIDERS
ROLES = ("primary", "backup")  # the backup is used only when the primary fails
ACCOUNT_STATUSES = ("untested", "ok", "error")

DELIVERY_STATUSES = ("queued", "sent", "delivered", "failed", "skipped")

# draft -> in_review -> approved -> (stage 5) scheduled -> sending -> sent
# A reviewer can send it back ("changes_requested"). Editing approved text starts review again.
CAMPAIGN_STATUSES = (
    "draft",
    "in_review",
    "changes_requested",
    "approved",
    "scheduled",
    "sending",
    "sent",
    "cancelled",
    "failed",
)


class Audience(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "audiences"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_audiences_ws_name"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    # {"stages": [...], "tags": [...], "sources": [...]} - empty list means "any".
    filters: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class Suppression(UUIDPrimaryKey, Base):
    """One email address or phone number that must not receive marketing messages."""

    __tablename__ = "suppressions"
    __table_args__ = (
        CheckConstraint(f"channel IN {CHANNELS}", name="channel_valid"),
        CheckConstraint(f"reason IN {SUPPRESSION_REASONS}", name="reason_valid"),
        UniqueConstraint("workspace_id", "channel", "value", name="uq_suppressions_ws_value"),
        Index("ix_suppressions_ws_created", "workspace_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    # Normalised: lower-case email, or phone as +<country><number>.
    value: Mapped[str] = mapped_column(String(320), nullable=False)
    reason: Mapped[str] = mapped_column(String(20), nullable=False)
    note: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )


class SendingAccount(UUIDPrimaryKey, Timestamps, Base):
    """The business's own email or SMS sending account. Secrets are stored encrypted."""

    __tablename__ = "sending_accounts"
    __table_args__ = (
        CheckConstraint(f"channel IN {CHANNELS}", name="channel_valid"),
        CheckConstraint(f"provider IN {PROVIDERS}", name="provider_valid"),
        CheckConstraint(f"role IN {ROLES}", name="role_valid"),
        CheckConstraint(f"status IN {ACCOUNT_STATUSES}", name="status_valid"),
        CheckConstraint(
            "(channel = 'email' AND provider IN ('smtp', 'resend', 'http_email')) OR "
            "(channel = 'sms' AND provider IN ('twilio', 'http_sms'))",
            name="provider_matches_channel",
        ),
        CheckConstraint("hourly_limit BETWEEN 1 AND 5000", name="hourly_limit_range"),
        CheckConstraint("daily_limit BETWEEN 1 AND 50000", name="daily_limit_range"),
        UniqueConstraint("workspace_id", "channel", "role", name="uq_sending_accounts_ws_role"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    provider: Mapped[str] = mapped_column(String(20), nullable=False)
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Not secret: server address, port, sender name and address, field names.
    config: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # Password / API key / auth header value. Encrypted, never returned by the API.
    secret_encrypted: Mapped[str | None] = mapped_column(Text)
    hourly_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    daily_limit: Mapped[int] = mapped_column(Integer, nullable=False, default=500)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="untested")
    last_tested_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_error: Mapped[str | None] = mapped_column(String(300))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class MessageCampaign(UUIDPrimaryKey, Timestamps, Base):
    """One email or SMS sent to an audience. What is sent is exactly what was approved."""

    __tablename__ = "message_campaigns"
    __table_args__ = (
        CheckConstraint(f"channel IN {CHANNELS}", name="channel_valid"),
        CheckConstraint(f"status IN {CAMPAIGN_STATUSES}", name="status_valid"),
        Index("ix_message_campaigns_ws_status", "workspace_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    audience_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("audiences.id", ondelete="SET NULL")
    )
    subject: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sms_opt_out: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="draft")
    review_note: Mapped[str] = mapped_column(String(500), nullable=False, default="")
    # Short history for the screen: [{"action", "by", "at", "note"}]. The audit log keeps all.
    history: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    approved_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    # Sending (stage 5)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Only the job with this id may send the next batch (stops duplicate senders).
    batch_job_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    # Why sending is waiting or stopped, in plain words (e.g. "hourly limit reached").
    send_note: Mapped[str] = mapped_column(String(300), nullable=False, default="")


class MessageDelivery(UUIDPrimaryKey, Base):
    """One message to one person in a campaign, and what happened to it."""

    __tablename__ = "message_deliveries"
    __table_args__ = (
        CheckConstraint(f"status IN {DELIVERY_STATUSES}", name="status_valid"),
        CheckConstraint("via IS NULL OR via IN ('primary', 'backup')", name="via_valid"),
        UniqueConstraint("campaign_id", "address", name="uq_message_deliveries_campaign_address"),
        Index("ix_message_deliveries_campaign_status", "campaign_id", "status"),
        Index("ix_message_deliveries_ws_sent", "workspace_id", "channel", "via", "sent_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    campaign_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("message_campaigns.id", ondelete="CASCADE"), nullable=False
    )
    lead_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("leads.id", ondelete="SET NULL")
    )
    channel: Mapped[str] = mapped_column(String(10), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    address: Mapped[str] = mapped_column(String(320), nullable=False)
    status: Mapped[str] = mapped_column(String(10), nullable=False, default="queued")
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    via: Mapped[str | None] = mapped_column(String(10))
    provider_message_id: Mapped[str | None] = mapped_column(String(200))
    error: Mapped[str | None] = mapped_column(String(300))
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    clicked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    unsubscribed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )
