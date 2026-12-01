"""Request dependencies: who is signed in, which organisation, and what they may do.

Order of checks on a protected request:
1. Session cookie -> valid session -> active user           (401 if not)
2. Unsafe method (POST/PUT/PATCH/DELETE) -> CSRF header     (403 if wrong)
3. Selected organisation -> active membership in active org (403 if not)
4. Tenant context set on the DB session (RLS takes over)
5. Route-level permission check                             (403 if missing)
"""

import ipaddress
import uuid
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.database import get_db
from app.core.security import tokens_match
from app.core.tenancy import set_tenant_context
from app.modules.identity.models import User, UserSession
from app.modules.identity.service import load_session
from app.modules.organizations.models import Membership, Organization, Role, RolePermission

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
    membership: Membership
    role_key: str
    permissions: frozenset[str]


def client_ip(request: Request) -> str | None:
    """The caller's IP address, or None if it is not a valid IP.

    Behind a proxy this must come from a trusted X-Forwarded-For; configured at deploy time.
    """
    host = request.client.host if request.client else None
    try:
        return str(ipaddress.ip_address(host)) if host else None
    except ValueError:
        return None


def get_auth(request: Request, db: Session = Depends(get_db)) -> AuthContext:
    token = request.cookies.get(get_settings().session_cookie_name)
    session = load_session(db, token) if token else None
    if session is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Please sign in")
    if request.method in UNSAFE_METHODS:
        sent = request.headers.get(CSRF_HEADER, "")
        if not sent or not tokens_match(sent, session.csrf_token):
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, "Security check failed. Reload and try again."
            )
    user = db.get(User, session.user_id)
    return AuthContext(session=session, user=user)


def get_tenant(
    auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> TenantContext:
    org_id: uuid.UUID | None = auth.session.current_organization_id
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
    )


def require_permission(code: str) -> Callable[[TenantContext], TenantContext]:
    def checker(tenant: TenantContext = Depends(get_tenant)) -> TenantContext:
        if code not in tenant.permissions:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to do this")
        return tenant

    return checker
