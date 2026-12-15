"""Email verification and password reset."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from urllib.parse import quote

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import hash_password, new_token, token_digest, validate_password
from app.modules.audit.service import record_event
from app.modules.email import templates
from app.modules.email.service import EmailMessage, queue_email
from app.modules.identity.devices import forget_all as forget_all_devices
from app.modules.identity.models import EmailToken, User, UserSession
from app.modules.identity.service import find_user_by_email

VERIFY_HOURS = 24
RESET_MINUTES = 60
VERIFY, RESET = "verify_email", "reset_password"
INVALID_LINK = "This link is invalid or has expired. Ask for a new one."


class EmailFlowError(ValueError):
    status_code = 400


def _now() -> datetime:
    return datetime.now(UTC)


def _link(path: str, token: str) -> str:
    return f"{get_settings().app_base_url.rstrip('/')}{path}?token={quote(token)}"


def _issue(db: Session, user: User, purpose: str, ttl: timedelta) -> str:
    # Only the newest link of each kind works.
    db.execute(
        update(EmailToken)
        .where(
            EmailToken.user_id == user.id,
            EmailToken.purpose == purpose,
            EmailToken.used_at.is_(None),
        )
        .values(used_at=_now())
    )
    token = new_token()
    db.add(
        EmailToken(
            user_id=user.id,
            purpose=purpose,
            token_hash=token_digest(token),
            email=user.email.lower(),
            expires_at=_now() + ttl,
        )
    )
    db.flush()
    return token


def _consume(db: Session, token: str, purpose: str) -> tuple[EmailToken, User]:
    row = db.scalar(
        select(EmailToken).where(
            EmailToken.token_hash == token_digest(token), EmailToken.purpose == purpose
        )
    )
    if row is None or row.used_at is not None or row.expires_at <= _now():
        raise EmailFlowError(INVALID_LINK)
    user = db.get(User, row.user_id)
    if user is None or not user.is_active or user.email.lower() != row.email:
        raise EmailFlowError(INVALID_LINK)
    row.used_at = _now()
    return row, user


def verification_email(db: Session, user: User) -> EmailMessage:
    token = _issue(db, user, VERIFY, timedelta(hours=VERIFY_HOURS))
    msg = templates.verify_email(user.email, user.full_name, _link("/verify-email", token))
    msg.user_id = user.id
    return queue_email(db, msg)


def confirm_email(db: Session, token: str) -> User:
    _, user = _consume(db, token, VERIFY)
    if user.email_verified_at is None:
        user.email_verified_at = _now()
        record_event(db, action="user.email_verified", organization_id=None, actor_user_id=user.id)
    return user


def password_reset_email(db: Session, email: str) -> EmailMessage | None:
    """None when there is no such active account; the caller answers the same either way."""
    user = find_user_by_email(db, email)
    if user is None or not user.is_active:
        return None
    token = _issue(db, user, RESET, timedelta(minutes=RESET_MINUTES))
    record_event(
        db, action="auth.password_reset_requested", organization_id=None, actor_user_id=user.id
    )
    msg = templates.reset_password(user.email, user.full_name, _link("/reset-password", token))
    msg.user_id = user.id
    return queue_email(db, msg)


def reset_password(db: Session, token: str, new_password: str) -> tuple[User, EmailMessage]:
    """Set a new password, end every signed-in session, and alert the user."""
    row = db.scalar(
        select(EmailToken).where(
            EmailToken.token_hash == token_digest(token), EmailToken.purpose == RESET
        )
    )
    if row is not None:
        user = db.get(User, row.user_id)
        if user is not None:
            try:
                validate_password(new_password, user.email)
            except ValueError as exc:  # check before using up the link
                raise EmailFlowError(str(exc)) from exc
    _, user = _consume(db, token, RESET)
    user.password_hash = hash_password(new_password)
    # Proving access to the inbox also proves the address.
    if user.email_verified_at is None:
        user.email_verified_at = _now()
    db.execute(
        update(UserSession)
        .where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    # Remembered devices skip the two-step code; a new password ends that too.
    forget_all_devices(db, user.id)
    record_event(db, action="auth.password_reset", organization_id=None, actor_user_id=user.id)
    return user, security_alert(db, user, "your password was changed")


def security_alert(db: Session, user: User, what: str) -> EmailMessage:
    msg = templates.security_alert(user.email, user.full_name, what)
    msg.user_id = user.id
    return queue_email(db, msg)
