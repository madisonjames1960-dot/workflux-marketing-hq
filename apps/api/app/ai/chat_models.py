"""Team Chat: one conversation where the owner instructs the whole AI team."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey

MESSAGE_ROLES = ("user", "employee", "system")
MESSAGE_KINDS = ("text", "plan", "task", "note")
PLAN_STATUSES = ("waiting", "started", "cancelled")


class ChatThread(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "chat_threads"
    __table_args__ = (Index("ix_chat_threads_ws_last", "workspace_id", "last_message_at"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    title: Mapped[str] = mapped_column(String(120), nullable=False)
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


class ChatMessage(UUIDPrimaryKey, Base):
    __tablename__ = "chat_messages"
    __table_args__ = (
        CheckConstraint(f"role IN {MESSAGE_ROLES}", name="role_valid"),
        CheckConstraint(f"kind IN {MESSAGE_KINDS}", name="kind_valid"),
        CheckConstraint(f"status IS NULL OR status IN {PLAN_STATUSES}", name="status_valid"),
        Index("ix_chat_messages_thread_created", "thread_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    thread_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chat_threads.id", ondelete="CASCADE"), nullable=False
    )
    role: Mapped[str] = mapped_column(String(10), nullable=False)
    kind: Mapped[str] = mapped_column(String(10), nullable=False, default="text")
    author_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    employee: Mapped[str | None] = mapped_column(String(40))
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    data: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    # The background job this message follows (a task, or the chat turn that answers it).
    job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_jobs.id", ondelete="SET NULL")
    )
    status: Mapped[str | None] = mapped_column(String(10))  # plans only
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(), nullable=False
    )


class ChatSettings(Timestamps, Base):
    """Owner controls for one workspace's Team Chat."""

    __tablename__ = "chat_settings"
    __table_args__ = (
        CheckConstraint(
            "auto_start_limit_usd >= 0 AND auto_start_limit_usd <= 5", name="limit_range"
        ),
    )

    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    # Owners and admins can always chat. Members only when this is on. Viewers never.
    members_can_chat: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # Work estimated under this starts straight away; above it waits for "Start".
    auto_start_limit_usd: Mapped[Decimal] = mapped_column(
        Numeric(6, 2), nullable=False, default=Decimal("0.20")
    )
    # AI employees that may not take orders from the chat (on top of the AI Team switches).
    blocked_employees: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
