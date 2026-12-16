"""Team management: invitations, roles and member removal.

Safety rules (enforced here and tested):
- Nobody can change their own role or status (ask another admin/owner).
- Only an owner can make someone an owner, or change/remove an owner.
- An organisation always keeps at least one active owner.
- An invitation link only works for the email address it was sent to.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.deps import TenantContext
from app.core.security import new_token, token_digest
from app.core.tenancy import set_tenant_context
from app.modules.audit.service import record_event
from app.modules.identity.models import User
from app.modules.identity.service import find_user_by_email, register_user
from app.modules.organizations.models import Membership, Organization, Role
from app.modules.team.models import Invitation

INVITE_VALID_DAYS = 7
ROLE_KEYS = ("owner", "admin", "member", "viewer")
INVALID_LINK = "This invitation link is invalid or has expired"


class TeamError(ValueError):
    status_code = 400


class TeamForbidden(TeamError):
    status_code = 403


class TeamNotFound(TeamError):
    status_code = 404


class TeamConflict(TeamError):
    status_code = 409


class TeamPlanLimit(TeamError):
    status_code = 402


def _check_room(db: Session, organization_id: uuid.UUID, *, pending: int = 0) -> None:
    """The organisation's plan must have room for one more person."""
    from app.modules.billing.service import UserLimitReached, ensure_user_capacity

    try:
        ensure_user_capacity(db, organization_id, pending=pending)
    except UserLimitReached as exc:
        raise TeamPlanLimit(str(exc)) from exc


def _open_invitations_except(db: Session, email: str) -> int:
    return db.scalar(
        select(func.count())
        .select_from(Invitation)
        .where(
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
            Invitation.expires_at > _now(),
            func.lower(Invitation.email) != email,
        )
    )


def _now() -> datetime:
    return datetime.now(UTC)


def _system_role(db: Session, key: str) -> Role:
    if key not in ROLE_KEYS:
        raise TeamError(f"Role must be one of: {', '.join(ROLE_KEYS)}")
    role = db.scalar(select(Role).where(Role.key == key, Role.organization_id.is_(None)))
    if role is None:
        raise TeamError(f"Role '{key}' is not available")
    return role


def _check_can_assign(actor_role: str, role_key: str) -> None:
    if role_key == "owner" and actor_role != "owner":
        raise TeamForbidden("Only an owner can give someone the owner role")


def _active_owner_count(db: Session) -> int:
    return db.scalar(
        select(func.count())
        .select_from(Membership)
        .join(Role, Role.id == Membership.role_id)
        .where(Role.key == "owner", Membership.status == "active")
    )


# --- Invitations -------------------------------------------------------------------------


def _split_token(token: str) -> uuid.UUID:
    """Links look like '<organisation id>.<secret>'. The id tells us which org to look in."""
    org_part, _, secret = token.partition(".")
    try:
        org_id = uuid.UUID(org_part)
    except ValueError as exc:
        raise TeamNotFound(INVALID_LINK) from exc
    if len(secret) < 20:
        raise TeamNotFound(INVALID_LINK)
    return org_id


def create_invitation(
    db: Session, tenant: TenantContext, *, email: str, role_key: str
) -> tuple[Invitation, str]:
    email = email.strip().lower()
    if not tenant.user.email_verified:
        raise TeamForbidden("Confirm your own email address before inviting people")
    _check_can_assign(tenant.role_key, role_key)
    role = _system_role(db, role_key)

    already_member = db.scalar(
        select(func.count())
        .select_from(Membership)
        .join(User, User.id == Membership.user_id)
        .where(func.lower(User.email) == email)
    )
    if already_member:
        raise TeamConflict("This person is already a member")
    _check_room(db, tenant.organization.id, pending=_open_invitations_except(db, email))

    # A new invitation replaces any open one for the same email.
    for old in db.scalars(
        select(Invitation).where(
            func.lower(Invitation.email) == email,
            Invitation.accepted_at.is_(None),
            Invitation.revoked_at.is_(None),
        )
    ):
        old.revoked_at = _now()
    db.flush()

    token = f"{tenant.organization.id}.{new_token()}"
    invitation = Invitation(
        organization_id=tenant.organization.id,
        email=email,
        role_id=role.id,
        token_hash=token_digest(token),
        invited_by_user_id=tenant.user.id,
        expires_at=_now() + timedelta(days=INVITE_VALID_DAYS),
    )
    db.add(invitation)
    db.flush()
    record_event(
        db,
        action="invitation.created",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="invitation",
        target_id=str(invitation.id),
        details={"email": email, "role": role_key},
    )
    return invitation, token


def list_open_invitations(db: Session) -> list[tuple[Invitation, str]]:
    rows = db.execute(
        select(Invitation, Role.key)
        .join(Role, Role.id == Invitation.role_id)
        .where(Invitation.accepted_at.is_(None), Invitation.revoked_at.is_(None))
        .order_by(Invitation.created_at.desc())
    ).all()
    return [(inv, key) for inv, key in rows]


def revoke_invitation(db: Session, tenant: TenantContext, invitation_id: uuid.UUID) -> None:
    inv = db.get(Invitation, invitation_id)
    if inv is None:
        raise TeamNotFound("Invitation not found")
    if inv.accepted_at or inv.revoked_at:
        raise TeamConflict("This invitation is already closed")
    inv.revoked_at = _now()
    record_event(
        db,
        action="invitation.revoked",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="invitation",
        target_id=str(inv.id),
    )


def _load_open_invitation(
    db: Session, token: str, user_id: uuid.UUID | None
) -> tuple[Invitation, Organization, Role]:
    """Find a usable invitation. Sets the tenant context to the invitation's organisation."""
    org_id = _split_token(token)
    set_tenant_context(db, org_id, user_id)
    row = db.execute(
        select(Invitation, Organization, Role)
        .join(Organization, Organization.id == Invitation.organization_id)
        .join(Role, Role.id == Invitation.role_id)
        .where(Invitation.token_hash == token_digest(token))
    ).first()
    if row is None:
        raise TeamNotFound(INVALID_LINK)
    inv, org, role = row
    if inv.accepted_at or inv.revoked_at or inv.expires_at <= _now() or org.status != "active":
        raise TeamNotFound(INVALID_LINK)
    return inv, org, role


def preview_invitation(db: Session, token: str) -> dict:
    inv, org, role = _load_open_invitation(db, token, None)
    out = {
        "organization_name": org.name,
        "organization_kind": org.kind,
        "email": inv.email,
        "role": role.key,
        "expires_at": inv.expires_at,
    }
    set_tenant_context(db, None, None)
    return out


def _join(db: Session, inv: Invitation, role: Role, user: User) -> Membership:
    membership = Membership(organization_id=inv.organization_id, user_id=user.id, role_id=role.id)
    db.add(membership)
    inv.accepted_at = _now()
    inv.accepted_by_user_id = user.id
    db.flush()
    record_event(
        db,
        action="invitation.accepted",
        organization_id=inv.organization_id,
        actor_user_id=user.id,
        target_type="invitation",
        target_id=str(inv.id),
        details={"role": role.key},
    )
    return membership


def accept_invitation(db: Session, user: User, token: str) -> Organization:
    """A signed-in user accepts an invitation sent to their email address."""
    inv, org, role = _load_open_invitation(db, token, user.id)
    if user.email.lower() != inv.email.lower():
        raise TeamForbidden("This invitation was sent to a different email address")
    # Note: RLS also shows the user's memberships in their other organisations,
    # so the organisation must be part of this check.
    existing = db.scalar(
        select(Membership).where(
            Membership.user_id == user.id, Membership.organization_id == inv.organization_id
        )
    )
    if existing is not None:
        raise TeamConflict("You are already a member of this organisation")
    _check_room(db, inv.organization_id)
    _join(db, inv, role, user)
    return org


def accept_invitation_as_new_user(
    db: Session, token: str, *, full_name: str, password: str
) -> tuple[User, Organization]:
    """Someone without an account accepts: their account is created with the invited email."""
    inv, org, role = _load_open_invitation(db, token, None)
    if find_user_by_email(db, inv.email) is not None:
        raise TeamConflict("An account with this email already exists. Sign in, then accept.")
    _check_room(db, inv.organization_id)
    try:
        user = register_user(db, email=inv.email, password=password, full_name=full_name)
    except ValueError as exc:
        raise TeamError(str(exc)) from exc
    set_tenant_context(db, org.id, user.id)
    _join(db, inv, role, user)
    return user, org


# --- Members -----------------------------------------------------------------------------


def list_members(db: Session) -> list[tuple[Membership, User, str]]:
    rows = db.execute(
        select(Membership, User, Role.key)
        .join(User, User.id == Membership.user_id)
        .join(Role, Role.id == Membership.role_id)
        .order_by(User.full_name)
    ).all()
    return [(m, u, k) for m, u, k in rows]


def _load_member(db: Session, tenant: TenantContext, membership_id: uuid.UUID):
    row = db.execute(
        select(Membership, Role.key)
        .join(Role, Role.id == Membership.role_id)
        .where(Membership.id == membership_id)
    ).first()
    if row is None:
        raise TeamNotFound("Member not found")
    membership, role_key = row
    if role_key == "owner" and tenant.role_key != "owner":
        raise TeamForbidden("Only an owner can change or remove an owner")
    return membership, role_key


def _would_leave_no_owner(db, membership, current_role, new_role, new_status) -> bool:
    was_active_owner = current_role == "owner" and membership.status == "active"
    stays_active_owner = new_role == "owner" and new_status == "active"
    return was_active_owner and not stays_active_owner and _active_owner_count(db) <= 1


def update_member(
    db: Session,
    tenant: TenantContext,
    membership_id: uuid.UUID,
    *,
    role_key: str | None,
    status: str | None,
) -> Membership:
    membership, current_role = _load_member(db, tenant, membership_id)
    if membership.user_id == tenant.user.id:
        raise TeamForbidden("You cannot change your own role or status")
    new_role = role_key or current_role
    new_status = status or membership.status
    if new_status not in ("active", "disabled"):
        raise TeamError("Status must be 'active' or 'disabled'")
    if role_key:
        _check_can_assign(tenant.role_key, role_key)
    if _would_leave_no_owner(db, membership, current_role, new_role, new_status):
        raise TeamConflict("An organisation must keep at least one active owner")
    if new_status == "active" and membership.status != "active":
        _check_room(db, tenant.organization.id)

    if role_key and role_key != current_role:
        membership.role_id = _system_role(db, role_key).id
    membership.status = new_status
    db.flush()
    record_event(
        db,
        action="member.updated",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="membership",
        target_id=str(membership.id),
        details={"role": [current_role, new_role], "status": new_status},
    )
    return membership


def remove_member(db: Session, tenant: TenantContext, membership_id: uuid.UUID) -> None:
    """Remove a member. Members may also remove themselves (leave), unless last owner."""
    leaving = False
    own = db.scalar(select(Membership).where(Membership.id == membership_id))
    if own is not None and own.user_id == tenant.user.id:
        leaving = True
        membership, current_role = own, tenant.role_key
    else:
        if "members.manage" not in tenant.permissions:
            raise TeamForbidden("You do not have permission to do this")
        membership, current_role = _load_member(db, tenant, membership_id)
    if _would_leave_no_owner(db, membership, current_role, None, None):
        raise TeamConflict("An organisation must keep at least one active owner")
    user_id = membership.user_id
    db.delete(membership)
    db.flush()
    record_event(
        db,
        action="member.left" if leaving else "member.removed",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="user",
        target_id=str(user_id),
    )
