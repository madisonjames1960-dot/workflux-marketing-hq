"""Table for rate-limit counters when Redis is not used (see app/core/rate_limit.py)."""

from datetime import datetime

from sqlalchemy import DateTime, Integer, String
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


class RateLimitCounter(Base):
    __tablename__ = "rate_limits"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, nullable=False)
    window_ends: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
