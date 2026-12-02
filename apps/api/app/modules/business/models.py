"""Business and brand profiles: one of each per workspace (an agency has one per client).

Both are tenant data protected by Row-Level Security (migration 0009).
"""

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, Numeric, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey


class _WorkspaceScoped:
    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    updated_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class BusinessProfile(UUIDPrimaryKey, Timestamps, _WorkspaceScoped, Base):
    __tablename__ = "business_profiles"

    business_name: Mapped[str | None] = mapped_column(String(200))
    industry: Mapped[str | None] = mapped_column(String(50))
    description: Mapped[str | None] = mapped_column(Text)
    website: Mapped[str | None] = mapped_column(String(300))
    headquarters: Mapped[str | None] = mapped_column(String(200))
    operating_markets: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    products_services: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, nullable=False, default=list
    )
    target_customers: Mapped[str | None] = mapped_column(Text)
    customer_demographics: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict
    )
    competitors: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    marketing_objectives: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    marketing_channels: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    monthly_budget: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    budget_currency: Mapped[str | None] = mapped_column(String(3))
    onboarding_step: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    onboarding_completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class BrandProfile(UUIDPrimaryKey, Timestamps, _WorkspaceScoped, Base):
    __tablename__ = "brand_profiles"

    has_guidelines: Mapped[bool | None] = mapped_column(Boolean)
    tagline: Mapped[str | None] = mapped_column(String(200))
    mission: Mapped[str | None] = mapped_column(Text)
    positioning: Mapped[str | None] = mapped_column(Text)
    values: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    tone_traits: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    tone_do: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    tone_dont: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    words_to_avoid: Mapped[list[str]] = mapped_column(JSONB, nullable=False, default=list)
    colours: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    fonts: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    logo_asset_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("brand_assets.id", ondelete="SET NULL")
    )
