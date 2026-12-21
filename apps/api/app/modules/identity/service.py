"""Sign-up, login and session logic. Callers own the transaction."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import (
    hash_password,
    needs_rehash,
    new_token,
    token_digest,
    validate_password,
    verify_password,
)
from app.core.tenancy import set_tenant_context
from app.modules.audit.service import record_event
from app.modules.identity.models import User, UserSession
from app.modules.organizations import approval
from app.modules.organizations.models import Membership, Organization, Role


class AuthError(Exception):
    """Login failed. The message is safe to show and never says which part was wrong."""


class RegistrationError(ValueError):
    pass


def now() -> datetime:
    return datetime.now(UTC)


def find_user_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(func.lower(User.email) == email.lower()))


def register_user(db: Session, *, email: str, password: str, full_name: str) -> User:
    try:
        validate_password(password, email)
    except ValueError as exc:
        raise RegistrationError(str(exc)) from exc
    if find_user_by_email(db, email) is not None:
        # Plain wording; does not confirm details of the existing account.
        raise RegistrationError("This email cannot be used to register. Try signing in instead.")
    user = User(email=email.lower(), full_name=full_name, password_hash=hash_password(password))
    db.add(user)
    db.flush()
    record_event(db, action="user.registered", organization_id=None, actor_user_id=user.id)
    return user


def authenticate(db: Session, *, email: str, password: str, ip: str | None) -> User:
    user = find_user_by_email(db, email)
    ok = verify_password(password, user.password_hash if user else None)
    if not ok or user is None or not user.is_active:
        record_event(
            db,
            action="auth.login_failed",
            organization_id=None,
            actor_user_id=user.id if user else None,
            ip_address=ip,
        )
        raise AuthError("Email or password is incorrect")
    if user.password_hash and needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    record_event(
        db,
        action="auth.login_succeeded",
        organization_id=None,
        actor_user_id=user.id,
        ip_address=ip,
    )
    return user


def create_session(
    db: Session,
    *,
    user: User,
    organization_id: uuid.UUID | None,
    ip: str | None,
    user_agent: str | None,
    mfa_pending: bool = False,
) -> tuple[UserSession, str]:
    """Return the session row and the raw token (sent once, in the cookie)."""
    settings = get_settings()
    token = new_token()
    session = UserSession(
        user_id=user.id,
        token_hash=token_digest(token),
        csrf_token=new_token(),
        current_organization_id=organization_id,
        mfa_pending=mfa_pending,
        expires_at=now() + timedelta(days=settings.session_absolute_days),
        ip_address=ip,
        user_agent=(user_agent or "")[:300] or None,
    )
    db.add(session)
    db.flush()
    return session, token


def load_session(db: Session, token: str) -> UserSession | None:
    """A valid, unexpired, unrevoked session for an active user, or None."""
    settings = get_settings()
    session = db.scalar(select(UserSession).where(UserSession.token_hash == token_digest(token)))
    if session is None or session.revoked_at is not None:
        return None
    current = now()
    idle_limit = session.last_seen_at + timedelta(hours=settings.session_idle_hours)
    if current >= session.expires_at or current >= idle_limit:
        return None
    user = db.get(User, session.user_id)
    if user is None or not user.is_active:
        return None
    # Update "last seen" at most once a minute to avoid a write on every request.
    if current - session.last_seen_at > timedelta(minutes=1):
        session.last_seen_at = current
    return session


def revoke_session(db: Session, session: UserSession) -> None:
    session.revoked_at = now()


def user_organizations(db: Session, user_id: uuid.UUID) -> list[dict]:
    """The user's active organisations with their role key."""
    set_tenant_context(db, None, user_id)
    rows = db.execute(
        select(Organization, Role.key)
        .join(Membership, Membership.organization_id == Organization.id)
        # Outer join: an org's custom role is hidden by RLS until that org is selected.
        .outerjoin(Role, Role.id == Membership.role_id)
        .where(
            Membership.user_id == user_id,
            Membership.status == "active",
            Organization.status == "active",
        )
        .order_by(Organization.name)
    ).all()
    return [
        {
            "id": o.id,
            "name": o.name,
            "slug": o.slug,
            "kind": o.kind,
            "role": role or "custom",
            "approval_status": approval.status_for(o),
        }
        for o, role in rows
    ]
