"""Numbers people enter from their social apps (until those apps are connected). RLS."""

import uuid
from datetime import date

from sqlalchemy import CheckConstraint, Date, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey


class ChannelMetric(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "channel_metrics"
    __table_args__ = (
        UniqueConstraint("workspace_id", "channel", "month", name="uq_channel_metrics_month"),
        CheckConstraint("extract(day from month) = 1", name="month_is_first_day"),
        CheckConstraint(
            "coalesce(followers, 0) >= 0 AND coalesce(reach, 0) >= 0 AND "
            "coalesce(engagements, 0) >= 0 AND coalesce(clicks, 0) >= 0 AND "
            "coalesce(messages, 0) >= 0",
            name="numbers_positive",
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("workspaces.id", ondelete="CASCADE"), nullable=False
    )
    channel: Mapped[str] = mapped_column(String(40), nullable=False)
    month: Mapped[date] = mapped_column(Date, nullable=False)
    followers: Mapped[int | None] = mapped_column(Integer)
    reach: Mapped[int | None] = mapped_column(Integer)
    engagements: Mapped[int | None] = mapped_column(Integer)
    clicks: Mapped[int | None] = mapped_column(Integer)
    messages: Mapped[int | None] = mapped_column(Integer)
    notes: Mapped[str] = mapped_column(Text, nullable=False, default="")
