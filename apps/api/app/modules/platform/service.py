"""Platform administration logic."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.deps import AdminContext, TenantContext
from app.modules.audit.models import AuditEvent
from app.modules.audit.service import record_event
from app.modules.identity.models import User
from app.modules.identity.service import find_user_by_email
from app.modules.organizations.models import Membership, Organization, Role
from app.modules.platform.models import ADMIN_ROLES, PlatformAdmin, SupportAccessGrant

MAX_SUPPORT_HOURS = 72


class PlatformError(ValueError):
    status_code = 400


class PlatformNotFound(PlatformError):
    status_code = 404


class PlatformConflict(PlatformError):
    status_code = 409


def _now() -> datetime:
    return datetime.now(UTC)


# --- Customers (account metadata only) ---------------------------------------------------


def list_organizations(
    db: Session, *, search: str | None, status: str | None, limit: int, offset: int
) -> tuple[list[dict], int]:
    member_count = (
        select(func.count())
        .select_from(Membership)
        .where(Membership.organization_id == Organization.id)
        .scalar_subquery()
    )
    query = select(Organization, member_count.label("members"))
    if search:
        like = f"%{search.strip().lower()}%"
        query = query.where(
            or_(func.lower(Organization.name).like(like), Organization.slug.like(like))
        )
    if status:
        query = query.where(Organization.status == status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    rows = db.execute(
        query.order_by(Organization.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return [_org_summary(o, n) for o, n in rows], total


def _org_summary(org: Organization, members: int) -> dict:
    return {
        "id": org.id,
        "name": org.name,
        "slug": org.slug,
        "kind": org.kind,
        "status": org.status,
        "created_at": org.created_at,
        "member_count": members,
    }


def get_organization(db: Session, org_id: uuid.UUID) -> dict:
    org = db.get(Organization, org_id)
    if org is None:
        raise PlatformNotFound("Organisation not found")
    members = db.execute(
        select(User.full_name, User.email, Role.key, Membership.status)
        .join(Membership, Membership.user_id == User.id)
        .join(Role, Role.id == Membership.role_id)
        .where(Membership.organization_id == org_id)
        .order_by(User.full_name)
    ).all()
    out = _org_summary(org, len(members))
    out["members"] = [
        {"full_name": n, "email": e, "role": r, "status": s} for n, e, r, s in members
    ]
    return out


def set_organization_status(
    db: Session, admin: AdminContext, org_id: uuid.UUID, *, status: str, reason: str
) -> Organization:
    org = db.get(Organization, org_id)
    if org is None:
        raise PlatformNotFound("Organisation not found")
    if org.status == status:
        raise PlatformConflict(f"Organisation is already {status}")
    old = org.status
    org.status = status
    db.flush()
    # Recorded in the customer's own log too, so they can see what the platform did.
    record_event(
        db,
        action=f"platform.organization_{'suspended' if status == 'suspended' else 'reactivated'}",
        organization_id=org_id,
        actor_user_id=admin.user.id,
        target_type="organization",
        target_id=str(org_id),
        details={"from": old, "to": status, "reason": reason},
    )
    return org


def list_platform_events(db: Session, *, limit: int, offset: int) -> list[AuditEvent]:
    """Platform-level events only (RLS hides every customer's own log)."""
    return list(
        db.scalars(
            select(AuditEvent).order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset)
        )
    )


# --- Platform admins ---------------------------------------------------------------------


def list_admins(db: Session) -> list[tuple[PlatformAdmin, User]]:
    return list(
        db.execute(
            select(PlatformAdmin, User)
            .join(User, User.id == PlatformAdmin.user_id)
            .order_by(User.full_name)
        ).all()
    )


def add_admin(db: Session, actor: AdminContext | None, *, email: str, role: str) -> PlatformAdmin:
    if role not in ADMIN_ROLES:
        raise PlatformError(f"Role must be one of: {', '.join(ADMIN_ROLES)}")
    user = find_user_by_email(db, email)
    if user is None:
        raise PlatformNotFound("No user with that email. They must sign up first.")
    existing = db.get(PlatformAdmin, user.id)
    if existing is not None:
        existing.role = role
        admin = existing
    else:
        admin = PlatformAdmin(
            user_id=user.id, role=role, created_by_user_id=actor.user.id if actor else None
        )
        db.add(admin)
    db.flush()
    record_event(
        db,
        action="platform.admin_granted",
        organization_id=None,
        actor_user_id=actor.user.id if actor else None,
        target_type="user",
        target_id=str(user.id),
        details={"role": role, "via": "api" if actor else "cli"},
    )
    return admin


def remove_admin(db: Session, actor: AdminContext, user_id: uuid.UUID) -> None:
    if user_id == actor.user.id:
        raise PlatformError("You cannot remove your own admin access")
    admin = db.get(PlatformAdmin, user_id)
    if admin is None:
        raise PlatformNotFound("Admin not found")
    if admin.role == "superadmin":
        supers = db.scalar(
            select(func.count())
            .select_from(PlatformAdmin)
            .where(PlatformAdmin.role == "superadmin")
        )
        if supers <= 1:
            raise PlatformConflict("There must always be at least one superadmin")
    db.delete(admin)
    db.flush()
    record_event(
        db,
        action="platform.admin_removed",
        organization_id=None,
        actor_user_id=actor.user.id,
        target_type="user",
        target_id=str(user_id),
    )


# --- Support access: admin side ----------------------------------------------------------


def request_support_access(
    db: Session, admin: AdminContext, *, organization_id: uuid.UUID, reason: str
) -> SupportAccessGrant:
    if db.get(Organization, organization_id) is None:
        raise PlatformNotFound("Organisation not found")
    grant = SupportAccessGrant(
        organization_id=organization_id, requested_by_user_id=admin.user.id, reason=reason
    )
    db.add(grant)
    db.flush()
    record_event(
        db,
        action="support.requested",
        organization_id=organization_id,
        actor_user_id=admin.user.id,
        target_type="support_grant",
        target_id=str(grant.id),
        details={"reason": reason},
    )
    return grant


def list_my_support_grants(db: Session, admin: AdminContext) -> list[SupportAccessGrant]:
    return list(
        db.scalars(
            select(SupportAccessGrant)
            .where(SupportAccessGrant.requested_by_user_id == admin.user.id)
            .order_by(SupportAccessGrant.created_at.desc())
        )
    )


def enter_support_mode(db: Session, admin: AdminContext, grant_id: uuid.UUID) -> SupportAccessGrant:
    grant = db.get(SupportAccessGrant, grant_id)
    if grant is None or grant.requested_by_user_id != admin.user.id:
        raise PlatformNotFound("Support grant not found")
    if grant.status != "approved" or not grant.expires_at or grant.expires_at <= _now():
        raise PlatformConflict("This support access is not approved or has expired")
    admin.session.current_organization_id = grant.organization_id
    admin.session.support_grant_id = grant.id
    record_event(
        db,
        action="support.started",
        organization_id=grant.organization_id,
        actor_user_id=admin.user.id,
        target_type="support_grant",
        target_id=str(grant.id),
    )
    return grant


def exit_support_mode(db: Session, admin: AdminContext) -> None:
    admin.session.current_organization_id = None
    admin.session.support_grant_id = None


# --- Support access: customer side ------------------------------------------------------


def list_org_support_grants(db: Session) -> list[SupportAccessGrant]:
    return list(
        db.scalars(select(SupportAccessGrant).order_by(SupportAccessGrant.created_at.desc()))
    )


def decide_support_grant(
    db: Session, tenant: TenantContext, grant_id: uuid.UUID, *, decision: str, hours: int | None
) -> SupportAccessGrant:
    grant = db.get(SupportAccessGrant, grant_id)
    if grant is None:
        raise PlatformNotFound("Support request not found")
    if decision in ("approved", "denied") and grant.status != "requested":
        raise PlatformConflict("This request has already been decided")
    if decision == "revoked" and grant.status != "approved":
        raise PlatformConflict("Only approved access can be revoked")
    if decision == "approved":
        if hours is None or not 1 <= hours <= MAX_SUPPORT_HOURS:
            raise PlatformError(f"Choose between 1 and {MAX_SUPPORT_HOURS} hours")
        grant.expires_at = _now() + timedelta(hours=hours)
    grant.status = decision
    grant.decided_by_user_id = tenant.user.id
    grant.decided_at = _now()
    db.flush()
    record_event(
        db,
        action=f"support.{decision}",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="support_grant",
        target_id=str(grant.id),
        details={"hours": hours} if hours else {},
    )
    return grant
