"""Imports every model so SQLAlchemy and Alembic see the full schema."""

from app.modules.audit.models import AuditEvent
from app.modules.identity.models import User, UserSession
from app.modules.organizations.models import (
    Membership,
    Organization,
    Permission,
    Role,
    RolePermission,
    Workspace,
)

__all__ = [
    "AuditEvent",
    "Membership",
    "Organization",
    "Permission",
    "Role",
    "RolePermission",
    "User",
    "UserSession",
    "Workspace",
]
