"""AI configuration (platform-wide) and AI usage (per customer)."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey

PROVIDER_KINDS = ("anthropic", "openai", "ollama", "gemini")
TIERS = ("fast", "smart")
USAGE_STATUSES = ("ok", "error", "blocked")


class ModelProvider(UUIDPrimaryKey, Timestamps, Base):
    """An AI provider account, set up by a platform superadmin.

    Everyone can read this table (the gateway needs it in every request), only platform admin
    mode can change it (see migration 0011). The API key is encrypted and never returned.
    """

    __tablename__ = "model_providers"
    __table_args__ = (CheckConstraint(f"kind IN {PROVIDER_KINDS}", name="kind_valid"),)

    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    # Only used by Ollama; Anthropic and OpenAI always use their official addresses.
    base_url: Mapped[str | None] = mapped_column(String(300))
    api_key_encrypted: Mapped[str | None] = mapped_column(Text)
    api_key_last4: Mapped[str | None] = mapped_column(String(4))
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")


class ModelPolicy(Timestamps, Base):
    """Which model answers each level of work, and what it costs."""

    __tablename__ = "model_policies"
    __table_args__ = (
        CheckConstraint(f"tier IN {TIERS}", name="tier_valid"),
        CheckConstraint("input_price_per_mtok_usd >= 0", name="input_price_positive"),
        CheckConstraint("output_price_per_mtok_usd >= 0", name="output_price_positive"),
        CheckConstraint("max_output_tokens BETWEEN 16 AND 64000", name="max_output_valid"),
    )

    tier: Mapped[str] = mapped_column(String(10), primary_key=True)
    provider_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("model_providers.id", ondelete="RESTRICT"), nullable=False
    )
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    input_price_per_mtok_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    output_price_per_mtok_usd: Mapped[Decimal] = mapped_column(Numeric(10, 4), nullable=False)
    max_output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="2000")


class AIUsageRecord(UUIDPrimaryKey, Base):
    """One AI call: who, what for, which model, tokens, cost. Never the prompt or answer."""

    __tablename__ = "ai_usage_records"
    __table_args__ = (
        CheckConstraint(f"status IN {USAGE_STATUSES}", name="status_valid"),
        CheckConstraint("input_tokens >= 0 AND output_tokens >= 0", name="tokens_positive"),
        CheckConstraint("cost_usd >= 0", name="cost_positive"),
        Index("ix_ai_usage_records_org_created", "organization_id", "created_at"),
        Index("ix_ai_usage_records_task", "task_id"),
    )

    # Empty only for a platform admin's provider test.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE")
    )
    workspace_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="SET NULL")
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    task_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))  # linked in Stage 2
    purpose: Mapped[str] = mapped_column(String(80), nullable=False)
    tier: Mapped[str] = mapped_column(String(10), nullable=False)
    provider_kind: Mapped[str] = mapped_column(String(20), nullable=False)
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    cost_usd: Mapped[Decimal] = mapped_column(Numeric(12, 6), nullable=False, server_default="0")
    status: Mapped[str] = mapped_column(String(10), nullable=False)
    error_code: Mapped[str | None] = mapped_column(String(60))
    latency_ms: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )


JOB_STATUSES = ("queued", "running", "succeeded", "failed", "cancelled")


class AIJob(UUIDPrimaryKey, Timestamps, Base):
    """A piece of AI work done in the background. Tenant data (RLS)."""

    __tablename__ = "ai_jobs"
    __table_args__ = (
        CheckConstraint(f"status IN {JOB_STATUSES}", name="status_valid"),
        Index("ix_ai_jobs_ws_created", "workspace_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    kind: Mapped[str] = mapped_column(String(60), nullable=False)
    # For AI employee work: who did it and which task (filters the "AI Team" pages).
    employee: Mapped[str | None] = mapped_column(String(40))
    task_type: Mapped[str | None] = mapped_column(String(60))
    # Work handed out by the Marketing Director points to the Director's plan.
    parent_job_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_jobs.id", ondelete="SET NULL"), index=True
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued")
    input: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    output: Mapped[dict | None] = mapped_column(JSONB)
    error: Mapped[str | None] = mapped_column(String(300))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AIJobQueue(Base):
    """Which jobs are waiting. Holds ids and timing only - no customer content - so the
    background worker can find work across organisations without seeing any content.
    It then switches into the job's organisation (RLS) to read the job itself."""

    __tablename__ = "ai_job_queue"

    job_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ai_jobs.id", ondelete="CASCADE"), primary_key=True
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    run_after: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=func.now()
    )
    locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)


class AIEmployeeSetting(Timestamps, Base):
    """Per workspace: an AI employee switched on/off, plus the owner's extra instructions.
    No row = on, with no extra instructions. Tenant data (RLS)."""

    __tablename__ = "ai_employee_settings"
    __table_args__ = (UniqueConstraint("workspace_id", "employee", name="uq_ai_employee_ws"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=func.gen_random_uuid()
    )
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    employee: Mapped[str] = mapped_column(String(40), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    instructions: Mapped[str] = mapped_column(Text, nullable=False, default="")
