"""Request dependencies: who is signed in, which organisation, and what they may do.

Order of checks on a protected request:
1. Session cookie -> valid session -> active user           (401 if not)
2. Unsafe method (POST/PUT/PATCH/DELETE) -> CSRF header     (403 if wrong)
3. Selected organisation -> active membership in active org (403 if not)
4. Tenant context set on the DB session (RLS takes over)
5. Unsafe method while the plan has ended -> view-only      (402, billing paths excepted)
6. Route-level permission check                             (403 if missing)
"""

import ipaddress
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import tokens_match
from app.core.tenancy import set_platform_admin_context, set_tenant_context
from app.modules.identity.models import User, UserSession
from app.modules.identity.service import load_session
from app.modules.organizations.models import (
    Membership,
    Organization,
    Role,
    RolePermission,
    Workspace,
)

UNSAFE_METHODS = {"POST", "PUT", "PATCH", "DELETE"}
CSRF_HEADER = "X-CSRF-Token"


@dataclass
class AuthContext:
    session: UserSession
    user: User


@dataclass
class TenantContext:
    session: UserSession
    user: User
    organization: Organization
    membership: Membership | None  # None in support mode (platform admin, not a member)
    role_key: str
    permissions: frozenset[str]
    workspace: "Workspace | None" = None  # the client/workspace being worked in
    is_support: bool = False


@dataclass
class AdminContext:
    session: UserSession
    user: User
    admin_role: str


def client_ip(request: Request) -> str | None:
    """The caller's IP address, or None if it is not a valid IP.

    Behind a proxy this must come from a trusted X-Forwarded-For; configured at deploy time.
    """
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


def _load_auth(request: Request, db: Session, *, allow_mfa_pending: bool) -> AuthContext:
    token = request.cookies.get(get_settings().session_cookie_name)
    session = load_session(db, token) if token else None
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in")
    if session.mfa_pending and not allow_mfa_pending:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Enter your two-step login code")
    if request.method in UNSAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not tokens_match(sent, session.csrf_token):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "Security check failed. Reload and try again."
            )
    user = db.get(User, session.user_id)
    return AuthContext(session=session, user=user)


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    """A fully signed-in user (password and, if turned on, two-step code)."""
    return _load_auth(request, db, allow_mfa_pending=False)


def get_auth_mfa_pending(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    """Also accepts a session still waiting for its two-step code (verify / log out only)."""
    return _load_auth(request, db, allow_mfa_pending=True)


def get_tenant(
    request: Request, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> TenantContext:
    org_id: uuid.UUID | None = auth.session.current_organization_id
    if auth.session.support_grant_id is not None:
        return _support_tenant(request, auth, db)
    if org_id is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Choose an organisation first")

    set_tenant_context(db, org_id, auth.user.id)
    row = db.execute(
        select(Organization, Membership, Role)
        .join(Membership, Membership.organization_id == Organization.id)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Organization.id == org_id,
            Membership.user_id == auth.user.id,
            Membership.status == "active",
            Organization.status == "active",
        )
    ).first()
    if row is None:
        # Membership removed or org suspended since the session started.
        set_tenant_context(db, None, auth.user.id)
        raise HTTPException(
            status.HTTP_403_FORBIDDEN, "You no longer have access to this organisation"
        )

    organization, membership, role = row
    from app.modules.organizations import approval

    if not approval.is_approved(organization):
        # Signed up but not approved yet (or declined, or access removed): nothing works.
        raise HTTPException(status.HTTP_403_FORBIDDEN, approval.message_for(organization))
    if request.method in UNSAFE_METHODS and not _open_while_read_only(request.url.path):
        from app.modules.billing.service import READ_ONLY_MESSAGE, is_read_only

        if is_read_only(db, organization.id):
            raise HTTPException(status.HTTP_402_PAYMENT_REQUIRED, READ_ONLY_MESSAGE)
    permissions = frozenset(
        db.scalars(select(RolePermission.permission_code).where(RolePermission.role_id == role.id))
    )
    return TenantContext(
        session=auth.session,
        user=auth.user,
        organization=organization,
        membership=membership,
        role_key=role.key,
        permissions=permissions,
        workspace=_resolve_workspace(db, auth.session),
    )


# What still works when the plan has ended and the account is view-only: paying, signing
# in and out, moving between workspaces, and answering a support-access request.
READ_ONLY_OPEN_PREFIXES = ("/api/billing/", "/api/auth/", "/api/support-access/")


def _open_while_read_only(path: str) -> bool:
    if path.startswith(READ_ONLY_OPEN_PREFIXES):
        return True
    return path.startswith("/api/workspaces/") and path.endswith("/select")


def _resolve_workspace(db: Session, session: UserSession) -> Workspace:
    """The session's workspace if it is in the current organisation, else the default one.
    RLS already limits the query to the current organisation."""
    ws = None
    if session.current_workspace_id:
        ws = db.get(Workspace, session.current_workspace_id)
    if ws is None:
        ws = db.scalar(select(Workspace).where(Workspace.is_default.is_(True)))
    if ws is None:
        ws = db.scalar(select(Workspace).order_by(Workspace.created_at))
    if ws is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "This organisation has no workspace")
    if session.current_workspace_id != ws.id:
        session.current_workspace_id = ws.id
    return ws


def _support_tenant(request: Request, auth: AuthContext, db: Session) -> TenantContext:
    """Read-only view of a customer, allowed only by an approved, unexpired support grant."""
    from app.modules.platform.models import PlatformAdmin, SupportAccessGrant

    grant_id = auth.session.support_grant_id
    org_id = auth.session.current_organization_id
    from app.modules.identity.mfa import is_enabled as mfa_enabled

    still_admin = db.get(PlatformAdmin, auth.user.id) is not None and mfa_enabled(db, auth.user.id)
    set_tenant_context(db, org_id, auth.user.id)
    grant = db.get(SupportAccessGrant, grant_id) if org_id else None
    valid = (
        still_admin
        and grant is not None
        and grant.organization_id == org_id
        and grant.requested_by_user_id == auth.user.id
        and grant.status == "approved"
        and grant.expires_at is not None
        and grant.expires_at > datetime.now(UTC)
    )
    if not valid:
        auth.session.support_grant_id = None
        auth.session.current_organization_id = None
        set_tenant_context(db, None, auth.user.id)
        db.commit()
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Support access has ended")
    if request.method in UNSAFE_METHODS:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Support access is read-only")

    organization = db.get(Organization, org_id)
    # Every page viewed under support access is recorded in the customer's own audit log.
    from app.modules.audit.service import record_event

    record_event(
        db,
        action="support.viewed",
        organization_id=org_id,
        actor_user_id=auth.user.id,
        target_type="support_grant",
        target_id=str(grant_id),
        details={"path": request.url.path},
    )
    db.commit()
    return TenantContext(
        session=auth.session,
        user=auth.user,
        organization=organization,
        membership=None,
        role_key="support",
        permissions=frozenset(),
        workspace=_resolve_workspace(db, auth.session),
        is_support=True,
    )


def get_platform_admin(
    auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> AdminContext:
    from app.modules.identity.mfa import is_enabled as mfa_enabled
    from app.modules.platform.models import PlatformAdmin

    admin = db.get(PlatformAdmin, auth.user.id)
    if admin is None:
        # Same answer as a missing page: do not reveal that an admin area exists.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not found")
    if not mfa_enabled(db, auth.user.id):
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            "Turn on two-step login in your account settings to use the admin area",
        )
    set_platform_admin_context(db, auth.user.id)
    return AdminContext(session=auth.session, user=auth.user, admin_role=admin.role)


def require_superadmin(admin: AdminContext = Depends(get_platform_admin)) -> AdminContext:
    if admin.admin_role != "superadmin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a superadmin can do this")
    return admin


def require_permission(code: str) -> Callable[[TenantContext], TenantContext]:
    def checker(tenant: TenantContext = Depends(get_tenant)) -> TenantContext:
        if code not in tenant.permissions:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do this")
        return tenant

    return checker
