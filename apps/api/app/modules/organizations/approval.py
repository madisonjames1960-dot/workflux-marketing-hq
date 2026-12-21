"""Sign-up approval: a new organisation waits until a platform admin lets it in.

Organization.approval_status:
  pending   signed up, waiting for a decision
  approved  can use Marketing HQ
  declined  the admin said no to the sign-up
  removed   was approved, then the admin took access away (can be approved again)
Nothing is deleted at any step. Callers own the transaction.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.email import templates
from app.modules.email.service import EmailMessage, queue_email
from app.modules.identity.models import User
from app.modules.organizations.models import Membership, Organization, Role

ACTIONS = {"approve": "approved", "decline": "declined", "remove": "removed"}

MESSAGES = {
    "pending": "Your Marketing HQ account is waiting for approval. We will email you as soon "
    "as it is approved.",
    "declined": "Your Marketing HQ sign-up was not approved. Reply to any of our emails if you "
    "think this is a mistake.",
    "removed": "Access to Marketing HQ has been turned off for this organisation. Reply to any "
    "of our emails for help.",
}


class ApprovalError(ValueError):
    status_code = 400


def required() -> bool:
    return get_settings().signup_approval_required


def status_for(org: Organization) -> str:
    """The organisation's status as the app should treat it right now."""
    if not required():
        return "approved"
    return org.approval_status or "approved"


def is_approved(org: Organization) -> bool:
    return status_for(org) == "approved"


def message_for(org: Organization) -> str:
    return MESSAGES.get(status_for(org), MESSAGES["pending"])


def admin_emails() -> list[str]:
    """Who hears about new sign-ups: the PLATFORM_ADMIN_EMAILS list on the server."""
    raw = get_settings().platform_admin_emails
    return sorted({item.strip().lower() for item in raw.split(",") if item.strip()})


def mark_new_signup(db: Session, org: Organization, user: User) -> list[EmailMessage]:
    """A brand-new organisation from a sign-up. Returns the emails to deliver."""
    if not required():
        return []
    org.approval_status = "pending"
    db.flush()
    base = get_settings().app_base_url.rstrip("/")
    emails = [queue_email(db, templates.signup_waiting(user.email, user.full_name, org.name))]
    for to in admin_emails():
        emails.append(
            queue_email(
                db,
                templates.signup_for_admin(
                    to, user.full_name, user.email, org.name, f"{base}/admin/billing"
                ),
            )
        )
    return emails


def owner(db: Session, org: Organization) -> User | None:
    return db.scalar(
        select(User)
        .join(Membership, Membership.user_id == User.id)
        .join(Role, Role.id == Membership.role_id)
        .where(Membership.organization_id == org.id, Role.key == "owner")
        .order_by(Membership.created_at)
        .limit(1)
    )


def decide(db: Session, org: Organization, action: str) -> list[EmailMessage]:
    """Approve, decline or remove. Returns the emails to deliver."""
    if action not in ACTIONS:
        raise ApprovalError("Choose approve, decline or remove")
    current = org.approval_status or "approved"
    if action == "decline" and current != "pending":
        raise ApprovalError("Only an organisation that is waiting can be declined")
    if action == "remove" and current != "approved":
        raise ApprovalError("Only an approved organisation can have its access removed")
    new_status = ACTIONS[action]
    if current == new_status:
        return []
    org.approval_status = new_status
    org.approval_decided_at = datetime.now(UTC)
    db.flush()
    if new_status != "approved":
        return []
    person = owner(db, org)
    if person is None:
        return []
    link = get_settings().app_base_url.rstrip("/") + "/login"
    return [
        queue_email(db, templates.account_approved(person.email, person.full_name, org.name, link))
    ]
