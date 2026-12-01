"""Imports every model so SQLAlchemy and Alembic see the full schema."""

from app.modules.audit.models import AuditEvent
from app.modules.identity.models import MfaRecoveryCode, User, UserMfa, UserSession
from app.modules.organizations.models import (
    Membership,
    Organization,
    Permission,
    Role,
    RolePermission,
    Workspace,
)
from app.modules.platform.models import PlatformAdmin, SupportAccessGrant
from app.modules.team.models import Invitation

__all__ = [
    "AuditEvent",
    "Invitation",
    "Membership",
    "MfaRecoveryCode",
    "Organization",
    "Permission",
    "PlatformAdmin",
    "Role",
    "RolePermission",
    "SupportAccessGrant",
    "User",
    "UserMfa",
    "UserSession",
    "Workspace",
]
