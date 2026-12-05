"""Two-step login with a 6-digit code sent by email.

The authenticator app and recovery codes were removed at the owner's request (12/2026).
An account that had the authenticator turned on keeps two-step login on: its codes now
come by email instead.

Safety rules:
- Only a hash of each code is stored (HMAC with the server secret and the user id).
- A code works once, for one purpose (login / setup / disable), for 10 minutes, and
  allows 5 wrong tries. Sending a new code cancels the older ones.
- Codes can only be sent to a confirmed email address (except for login, where the
  account already has two-step login on), at most 5 per 15 minutes, 30 seconds apart.
"""

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.config import get_settings
from app.core.security import verify_password
from app.modules.audit.service import record_event
from app.modules.email import templates
from app.modules.email.service import EmailMessage, queue_email
from app.modules.identity.models import MfaEmailCode, MfaRecoveryCode, User, UserMfa, UserSession

CODE_TTL = timedelta(minutes=10)
MAX_TRIES = 5
SEND_LIMIT, SEND_WINDOW = 5, 900
MIN_GAP = timedelta(seconds=30)
PURPOSES = ("login", "setup", "disable")


class MfaError(ValueError):
    status_code = 400


class MfaInvalidCode(MfaError):
    status_code = 401


class MfaTooSoon(MfaError):
    status_code = 429


def _now() -> datetime:
    return datetime.now(UTC)


def _hash(user_id: uuid.UUID, purpose: str, code: str) -> str:
    key = get_settings().secret_key.encode()
    return hmac.new(key, f"mfa:{user_id}:{purpose}:{code}".encode(), hashlib.sha256).hexdigest()


def mask_email(email: str) -> str:
    name, _, domain = email.partition("@")
    shown = name[:2] if len(name) > 2 else name[:1]
    return f"{shown}{'•' * max(1, len(name) - len(shown))}@{domain}"


def get_mfa(db: Session, user_id: uuid.UUID) -> UserMfa | None:
    return db.get(UserMfa, user_id)


def is_enabled(db: Session, user_id: uuid.UUID) -> bool:
    m = get_mfa(db, user_id)
    return m is not None and m.enabled_at is not None


def send_code(db: Session, user: User, purpose: str) -> EmailMessage:
    """Make a new code and queue the email. The caller commits, then delivers."""
    if purpose not in PURPOSES:
        raise MfaError("Unknown code type")
    if purpose != "login" and not user.email_verified_at:
        raise MfaError("Confirm your email address first, so codes reach you")
    last = db.scalar(
        select(MfaEmailCode.created_at)
        .where(MfaEmailCode.user_id == user.id, MfaEmailCode.purpose == purpose)
        .order_by(MfaEmailCode.created_at.desc())
        .limit(1)
    )
    if last is not None and _now() - last < MIN_GAP:
        raise MfaTooSoon("Please wait a few seconds before asking for another code")
    try:
        rate_limit.hit("mfa-send:user", str(user.id), limit=SEND_LIMIT, window_seconds=SEND_WINDOW)
    except rate_limit.RateLimited as exc:
        raise MfaTooSoon("Too many codes sent. Please wait and try again.") from exc
    # Older codes for the same purpose stop working.
    db.execute(
        update(MfaEmailCode)
        .where(
            MfaEmailCode.user_id == user.id,
            MfaEmailCode.purpose == purpose,
            MfaEmailCode.used_at.is_(None),
        )
        .values(used_at=_now())
    )
    code = f"{secrets.randbelow(1_000_000):06d}"
    db.add(
        MfaEmailCode(
            user_id=user.id,
            purpose=purpose,
            code_hash=_hash(user.id, purpose, code),
            expires_at=_now() + CODE_TTL,
        )
    )
    db.flush()
    record_event(
        db,
        action="mfa.code_sent",
        organization_id=None,
        actor_user_id=user.id,
        details={"purpose": purpose},
    )
    return queue_email(db, templates.login_code(user.email, user.full_name, code, purpose))


def _use_code(db: Session, user: User, purpose: str, code: str) -> None:
    code = "".join(ch for ch in (code or "") if ch.isdigit())
    row = db.scalar(
        select(MfaEmailCode)
        .where(
            MfaEmailCode.user_id == user.id,
            MfaEmailCode.purpose == purpose,
            MfaEmailCode.used_at.is_(None),
        )
        .order_by(MfaEmailCode.created_at.desc())
        .limit(1)
        .with_for_update()
    )
    if row is None or row.expires_at <= _now() or row.attempts >= MAX_TRIES:
        record_event(db, action="mfa.failed", organization_id=None, actor_user_id=user.id)
        raise MfaInvalidCode("That code has expired. Ask for a new one.")
    if len(code) != 6 or not hmac.compare_digest(row.code_hash, _hash(user.id, purpose, code)):
        row.attempts += 1
        record_event(db, action="mfa.failed", organization_id=None, actor_user_id=user.id)
        left = MAX_TRIES - row.attempts
        raise MfaInvalidCode(
            "That code is not correct."
            + (f" {left} tries left." if left else " Ask for a new one.")
        )
    row.used_at = _now()


def _end_other_sessions(db: Session, user_id: uuid.UUID, keep: uuid.UUID) -> None:
    db.execute(
        update(UserSession)
        .where(
            UserSession.user_id == user_id,
            UserSession.id != keep,
            UserSession.revoked_at.is_(None),
        )
        .values(revoked_at=_now())
    )


def enable(db: Session, user: User, session: UserSession, code: str) -> None:
    """Turn on with the code from a 'setup' email. Signs out other devices."""
    if is_enabled(db, user.id):
        raise MfaError("Two-step login is already on")
    _use_code(db, user, "setup", code)
    m = get_mfa(db, user.id)
    if m is None:
        m = UserMfa(user_id=user.id, secret_encrypted="")
        db.add(m)
    m.enabled_at = _now()
    _end_other_sessions(db, user.id, keep=session.id)
    db.flush()
    record_event(
        db,
        action="mfa.enabled",
        organization_id=None,
        actor_user_id=user.id,
        details={"method": "email"},
    )


def verify_login(db: Session, user: User, session: UserSession, code: str) -> str:
    if not is_enabled(db, user.id):
        raise MfaError("Two-step login is not on for this account")
    _use_code(db, user, "login", code)
    session.mfa_pending = False
    record_event(
        db,
        action="mfa.verified",
        organization_id=None,
        actor_user_id=user.id,
        details={"method": "email"},
    )
    return "email"


def disable(db: Session, user: User, session: UserSession, *, password: str, code: str) -> None:
    """Needs the password and the code from a 'disable' email."""
    m = get_mfa(db, user.id)
    if m is None or m.enabled_at is None:
        raise MfaError("Two-step login is not on")
    if not verify_password(password, user.password_hash):
        raise MfaInvalidCode("Password is not correct")
    _use_code(db, user, "disable", code)
    db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    db.delete(m)
    _end_other_sessions(db, user.id, keep=session.id)
    db.flush()
    record_event(db, action="mfa.disabled", organization_id=None, actor_user_id=user.id)
