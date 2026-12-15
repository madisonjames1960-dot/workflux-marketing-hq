"""Brand protection: what to watch, what was found, and what happened to each case. RLS."""

import uuid
from datetime import datetime

from sqlalchemy import (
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

THREAT_KINDS = ("lookalike_domain", "certificate", "reported_url", "social_profile")
THREAT_STATUSES = ("new", "watching", "reported", "taken_down", "dismissed")
RISKS = ("low", "medium", "high")


def _org():
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )


def _ws():
    return mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )


class ProtectionSettings(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "protection_settings"
    __table_args__ = (UniqueConstraint("workspace_id", name="uq_protection_settings_ws"),)

    organization_id: Mapped[uuid.UUID] = _org()
    workspace_id: Mapped[uuid.UUID] = _ws()
    enabled: Mapped[bool] = mapped_column(nullable=False, default=True)
    domains: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    keywords: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    # Addresses that are really yours or harmless, so they are never flagged.
    allowlist: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    last_scan_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_scan_summary: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    original_page: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)


class BrandThreat(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "brand_threats"
    __table_args__ = (
        UniqueConstraint("workspace_id", "target", name="uq_brand_threats_ws_target"),
        CheckConstraint(f"kind IN {THREAT_KINDS}", name="kind_valid"),
        CheckConstraint(f"status IN {THREAT_STATUSES}", name="status_valid"),
        CheckConstraint(f"risk IN {RISKS}", name="risk_valid"),
        CheckConstraint("score BETWEEN 0 AND 100", name="score_valid"),
        Index("ix_brand_threats_ws_status", "workspace_id", "status"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    workspace_id: Mapped[uuid.UUID] = _ws()
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    target: Mapped[str] = mapped_column(String(500), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="new")
    risk: Mapped[str] = mapped_column(String(10), nullable=False, default="low")
    score: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reasons: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    evidence: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    online: Mapped[bool | None] = mapped_column()
    first_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("now()")
    )
    last_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    note: Mapped[str] = mapped_column(Text, nullable=False, default="")
    reported_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class ThreatEvent(UUIDPrimaryKey, Base):
    __tablename__ = "brand_threat_events"

    organization_id: Mapped[uuid.UUID] = _org()
    workspace_id: Mapped[uuid.UUID] = _ws()
    threat_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("brand_threats.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(30), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )


class WebsiteHealth(UUIDPrimaryKey, Timestamps, Base):
    """The latest Website Health Check of one of the business's own domains."""

    __tablename__ = "website_health"
    __table_args__ = (
        UniqueConstraint("workspace_id", "domain", name="uq_website_health_ws_domain"),
    )

    organization_id: Mapped[uuid.UUID] = _org()
    workspace_id: Mapped[uuid.UUID] = _ws()
    domain: Mapped[str] = mapped_column(String(253), nullable=False)
    checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    score: Mapped[int | None] = mapped_column(Integer)
    # [{"key", "group", "label", "status": good|warn|bad|unknown, "found", "fix", "severity"}]
    items: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    domain_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Typed in by the owner when the registry does not publish the date (some .ng names).
    manual_domain_expiry: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    ssl_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # Which reminders were already emailed, e.g. "domain:2027-01-10:30".
    alerts_sent: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    last_report_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
