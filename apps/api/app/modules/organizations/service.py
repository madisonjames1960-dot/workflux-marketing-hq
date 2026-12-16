"""Organisation business logic. Callers own the transaction (commit/rollback)."""

import re
import secrets
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.tenancy import set_tenant_context
from app.modules.audit.service import record_event
from app.modules.identity.models import User
from app.modules.organizations.models import (
    ORG_KINDS,
    Membership,
    Organization,
    Role,
    Workspace,
)

SLUG_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{1,78}[a-z0-9])$")


class OrganizationError(ValueError):
    pass


def slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug[:80].strip("-")


def get_system_role(db: Session, key: str) -> Role:
    role = db.scalar(select(Role).where(Role.key == key, Role.organization_id.is_(None)))
    if role is None:
        raise OrganizationError(f"System role '{key}' is missing")
    return role


def create_organization(
    db: Session, *, owner: User, name: str, slug: str | None = None, kind: str = "business"
) -> Organization:
    """Create an organisation, its default workspace and the owner's membership.

    Switches the session's tenant context to the new organisation.
    """
    name = name.strip()
    if not 2 <= len(name) <= 200:
        raise OrganizationError("Organisation name must be 2-200 characters")
    if kind not in ORG_KINDS:
        raise OrganizationError(f"kind must be one of {ORG_KINDS}")
    explicit_slug = slug is not None
    slug = slug or slugify(name)
    if not explicit_slug and len(slug) < 3:
        slug = f"org-{slug}".strip("-")
    if not SLUG_RE.match(slug):
        raise OrganizationError("Slug must be 3-80 lowercase letters, numbers or hyphens")

    org_id = uuid.uuid4()
    set_tenant_context(db, org_id, owner.id)

    # Slugs are unique across all customers, but RLS hides other customers' slugs,
    # so we try to insert and add a short random suffix if the name is taken.
    org = None
    for attempt in range(5):
        candidate = slug if attempt == 0 else f"{slug[:72]}-{secrets.token_hex(3)}"
        try:
            with db.begin_nested():
                org = Organization(id=org_id, name=name, slug=candidate, kind=kind)
                db.add(org)
                db.flush()
            break
        except IntegrityError as exc:
            if explicit_slug:
                raise OrganizationError("That organisation address is already taken") from exc
            org = None
    if org is None:
        raise OrganizationError("Could not create the organisation. Please try again.")
    db.add(
        Workspace(
            organization_id=org_id,
            name="Main" if kind == "business" else "Agency HQ",
            slug="main",
            is_default=True,
        )
    )
    db.add(
        Membership(
            organization_id=org_id,
            user_id=owner.id,
            role_id=get_system_role(db, "owner").id,
        )
    )
    from app.modules.billing.service import start_subscription

    start_subscription(db, org_id)  # every new organisation starts a 14-day free trial
    record_event(
        db,
        action="organization.created",
        organization_id=org_id,
        actor_user_id=owner.id,
        target_type="organization",
        target_id=str(org_id),
        details={"kind": kind},
    )
    db.flush()
    return org


def add_member(
    db: Session, *, organization_id: uuid.UUID, actor: User, user: User, role_key: str
) -> Membership:
    """Add `user` to the organisation currently in context."""
    membership = Membership(
        organization_id=organization_id,
        user_id=user.id,
        role_id=get_system_role(db, role_key).id,
    )
    db.add(membership)
    record_event(
        db,
        action="membership.added",
        organization_id=organization_id,
        actor_user_id=actor.id,
        target_type="user",
        target_id=str(user.id),
        details={"role": role_key},
    )
    db.flush()
    return membership


def list_my_organizations(db: Session, user_id: uuid.UUID) -> list[Organization]:
    """Organisations the user actively belongs to (works with no organisation selected)."""
    set_tenant_context(db, None, user_id)
    return list(
        db.scalars(
            select(Organization)
            .join(Membership, Membership.organization_id == Organization.id)
            .where(Membership.user_id == user_id, Membership.status == "active")
            .order_by(Organization.name)
        )
    )
