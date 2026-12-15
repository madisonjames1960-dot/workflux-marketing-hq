"""Email & SMS: audiences (saved lead filters) and the do-not-contact list.

Tenant data (RLS, migration 0023). Contacts are the existing leads; nothing is copied.
"""

import uuid
from datetime import datetime

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, UniqueConstraint, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey

CHANNELS = ("email", "sms")
# unsubscribed / stop_reply / complained are the person's own choice and can never be undone
# by the business. bounced and manual entries can be removed.
SUPPRESSION_REASONS = ("unsubscribed", "stop_reply", "complained", "bounced", "manual")
PERMANENT_REASONS = ("unsubscribed", "stop_reply", "complained")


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
