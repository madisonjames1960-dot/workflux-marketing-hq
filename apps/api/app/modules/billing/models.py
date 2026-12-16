"""Billing: one subscription per organisation, its payments, and Paystack plan codes.

subscriptions and payments are tenant tables (RLS). paystack_plans is shared by everyone.
"""

import uuid
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    String,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey

SUBSCRIPTION_STATUSES = ("trialing", "active", "past_due", "cancelled", "free")
PAYMENT_STATUSES = ("pending", "success", "failed")


class Subscription(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "subscriptions"
    __table_args__ = (
        CheckConstraint(f"status IN {SUBSCRIPTION_STATUSES}", name="status_valid"),
        CheckConstraint("interval IN ('monthly', 'yearly')", name="interval_valid"),
        CheckConstraint("currency IN ('NGN', 'USD')", name="currency_valid"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("organizations.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="trialing")
    plan: Mapped[str | None] = mapped_column(String(20))
    interval: Mapped[str] = mapped_column(String(10), nullable=False, default="monthly")
    currency: Mapped[str] = mapped_column(String(3), nullable=False, default="NGN")
    trial_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    current_period_end: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    grace_ends_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    cancel_at_period_end: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    free_reason: Mapped[str] = mapped_column(
        String(300), nullable=False, default="", server_default=""
    )
    provider_customer_code: Mapped[str | None] = mapped_column(String(100), index=True)
    provider_subscription_code: Mapped[str | None] = mapped_column(String(100), index=True)
    # Paystack's token for this subscription, needed to stop it. Not a card detail.
    provider_email_token: Mapped[str | None] = mapped_column(String(100))
    provider_plan_code: Mapped[str | None] = mapped_column(String(100))


class Payment(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "payments"
    __table_args__ = (
        CheckConstraint(f"status IN {PAYMENT_STATUSES}", name="status_valid"),
        Index("ix_payments_org_created", "organization_id", "created_at"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    reference: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    plan: Mapped[str] = mapped_column(String(20), nullable=False)
    interval: Mapped[str] = mapped_column(String(10), nullable=False)
    currency: Mapped[str] = mapped_column(String(3), nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)  # kobo / cents
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # True once this payment has extended the subscription (so it never counts twice).
    applied: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL")
    )


class PaystackPlan(UUIDPrimaryKey, Timestamps, Base):
    """Paystack plan codes, created once per plan, period, currency and price."""

    __tablename__ = "paystack_plans"

    key: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    plan_code: Mapped[str] = mapped_column(String(100), nullable=False)
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
