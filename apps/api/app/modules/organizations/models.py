"""Organisations, workspaces, roles, permissions and memberships.

Every table here except `permissions` is protected by PostgreSQL Row-Level Security
(see the migration). Rows are only visible inside the current organisation context.
"""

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
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base
from app.core.models import Timestamps, UUIDPrimaryKey

ORG_KINDS = ("business", "agency")
ORG_STATUSES = ("active", "suspended", "closed")
# pending: signed up, waiting for a platform admin. removed: was approved, access taken away.
ORG_APPROVAL_STATUSES = ("pending", "approved", "declined", "removed")
MEMBERSHIP_STATUSES = ("active", "invited", "disabled")


class Organization(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "organizations"
    __table_args__ = (
        CheckConstraint(f"kind IN {ORG_KINDS}", name="kind_valid"),
        CheckConstraint(f"status IN {ORG_STATUSES}", name="status_valid"),
        CheckConstraint(
            f"approval_status IN {ORG_APPROVAL_STATUSES}", name="approval_status_valid"
        ),
    )

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False, unique=True)
    kind: Mapped[str] = mapped_column(String(20), nullable=False, server_default="business")
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
    # Set by a platform admin; empty means the platform default (AI_DEFAULT_MONTHLY_BUDGET_USD).
    ai_monthly_budget_usd: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    # Whether a platform admin has let this organisation use Marketing HQ.
    approval_status: Mapped[str] = mapped_column(
        String(20), nullable=False, server_default="approved"
    )
    approval_decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Workspace(UUIDPrimaryKey, Timestamps, Base):
    """A business has one workspace. An agency has one per client."""

    __tablename__ = "workspaces"
    __table_args__ = (
        UniqueConstraint("organization_id", "slug", name="uq_workspaces_org_slug"),
        Index(
            "uq_workspaces_one_default",
            "organization_id",
            unique=True,
            postgresql_where=text("is_default"),
        ),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    slug: Mapped[str] = mapped_column(String(80), nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="false")


class Permission(Base):
    """Global catalogue of permission codes (not tenant data)."""

    __tablename__ = "permissions"

    code: Mapped[str] = mapped_column(String(80), primary_key=True)
    description: Mapped[str] = mapped_column(String(255), nullable=False)


class Role(UUIDPrimaryKey, Timestamps, Base):
    """System roles have no organisation (shared, read-only). Custom roles belong to one org."""

    __tablename__ = "roles"
    __table_args__ = (
        Index(
            "uq_roles_system_key",
            "key",
            unique=True,
            postgresql_where=text("organization_id IS NULL"),
        ),
        UniqueConstraint("organization_id", "key", name="uq_roles_org_key"),
    )

    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE")
    )
    key: Mapped[str] = mapped_column(String(50), nullable=False)
    name: Mapped[str] = mapped_column(String(100), nullable=False)


class RolePermission(Base):
    __tablename__ = "role_permissions"

    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id", ondelete="CASCADE"), primary_key=True
    )
    permission_code: Mapped[str] = mapped_column(
        String(80), ForeignKey("permissions.code", ondelete="CASCADE"), primary_key=True
    )
    # Copied from the role so RLS can check it without a join. NULL = system role.
    organization_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE")
    )


class Membership(UUIDPrimaryKey, Timestamps, Base):
    __tablename__ = "memberships"
    __table_args__ = (
        UniqueConstraint("organization_id", "user_id", name="uq_memberships_org_user"),
        CheckConstraint(f"status IN {MEMBERSHIP_STATUSES}", name="status_valid"),
        Index("ix_memberships_user_id", "user_id"),
    )

    organization_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("organizations.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    role_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("roles.id", ondelete="RESTRICT"), nullable=False
    )
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="active")
