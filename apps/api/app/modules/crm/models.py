"""Leads and CRM. Tenant data (RLS, migration 0015)."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import (
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey

LEAD_STAGES = ("new", "contacted", "qualified", "proposal", "won", "lost")
LEAD_SOURCES = (
    "manual",
    "web_form",
    "whatsapp",
    "instagram",
    "facebook",
    "referral",
    "walk_in",
    "phone",
    "email",
    "ads",
    "import",
    "other",
    "found_by_ai",  # people found with the business's own Monid key
)
ACTIVITY_KINDS = (
    "note",
    "call",
    "message",
    "email",
    "meeting",
    "stage_change",
    "form",
    "consent",
)
CONSENT_SOURCES = ("web_form", "import", "manual")


class Lead(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "leads"
    __table_args__ = (
        CheckConstraint(f"stage IN {LEAD_STAGES}", name="stage_valid"),
        CheckConstraint(f"source IN {LEAD_SOURCES}", name="source_valid"),
        CheckConstraint("value IS NULL OR value >= 0", name="value_positive"),
        CheckConstraint(
            f"consent_source IS NULL OR consent_source IN {CONSENT_SOURCES}",
            name="consent_source_valid",
        ),
        Index("ix_leads_ws_stage", "workspace_id", "stage"),
        Index("ix_leads_ws_follow_up", "workspace_id", "next_follow_up"),
        Index("ix_leads_ws_linkedin", "workspace_id", "linkedin_url"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    email: Mapped[str | None] = mapped_column(String(320))
    phone: Mapped[str | None] = mapped_column(String(40))
    company: Mapped[str | None] = mapped_column(String(200))
    job_title: Mapped[str | None] = mapped_column(String(200))
    # Always stored in one form (see crm.linkedin), so duplicates can be found.
    linkedin_url: Mapped[str | None] = mapped_column(String(300))
    source: Mapped[str] = mapped_column(String(20), nullable=False, default="manual")
    stage: Mapped[str] = mapped_column(String(20), nullable=False, default="new")
    interest: Mapped[str] = mapped_column(Text, nullable=False, default="")
    value: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str | None] = mapped_column(String(3))
    tags: Mapped[list] = mapped_column(JSONB, nullable=False, default=list)
    next_follow_up: Mapped[date | None] = mapped_column(Date)
    campaign_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("campaigns.id", ondelete="SET NULL")
    )
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    won_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    lost_reason: Mapped[str | None] = mapped_column(String(300))
    # Consent to marketing messages (needed before broadcasts; recorded with its source).
    marketing_consent: Mapped[bool] = mapped_column(nullable=False, default=False)
    # When and how consent was given (kept as proof; cleared when consent is withdrawn).
    consent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consent_source: Mapped[str | None] = mapped_column(String(20))


class LeadActivity(UUIDPrimaryKey, Base):
    __tablename__ = "lead_activities"
    __table_args__ = (CheckConstraint(f"kind IN {ACTIVITY_KINDS}", name="kind_valid"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    lead_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("leads.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(20), nullable=False)
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    details: Mapped[dict] = mapped_column(JSONB, nullable=False, default=dict)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )


class LeadForm(UUIDPrimaryKey, Timestamps, Base):
    """A public "contact us" form for one workspace. The token in its address is the only
    way in; it can be turned off or replaced at any time."""

    __tablename__ = "lead_forms"
    __table_args__ = (UniqueConstraint("token_digest", name="uq_lead_forms_token"),)

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    token_digest: Mapped[str] = mapped_column(String(64), nullable=False)
    token_hint: Mapped[str] = mapped_column(String(8), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    intro: Mapped[str] = mapped_column(Text, nullable=False, default="")
    thank_you: Mapped[str] = mapped_column(Text, nullable=False, default="")
    enabled: Mapped[bool] = mapped_column(nullable=False, default=True)


class LeadFormRoute(Base):
    """Public form address -> organisation. Ids only, no customer content and no RLS, so a
    visitor's request can find which organisation to switch into (then RLS applies)."""

    __tablename__ = "lead_form_routes"

    token_digest: Mapped[str] = mapped_column(String(64), primary_key=True)
    organization_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    form_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("lead_forms.id", ondelete="CASCADE"), nullable=False
    )
