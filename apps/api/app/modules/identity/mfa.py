"""Two-step login (authenticator app + one-time recovery codes)."""

import hashlib
import hmac
import secrets
import uuid
from datetime import UTC, datetime

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.core import totp
from app.core.config import get_settings
from app.core.crypto import decrypt, encrypt
from app.core.security import verify_password
from app.modules.audit.service import record_event
from app.modules.identity.models import MfaRecoveryCode, User, UserMfa, UserSession

RECOVERY_CODE_COUNT = 10
_ALPHABET = "abcdefghjkmnpqrstuvwxyz23456789"  # no look-alikes (0/o, 1/l/i)


class MfaError(ValueError):
    status_code = 400


class MfaInvalidCode(MfaError):
    status_code = 401


def _now() -> datetime:
    return datetime.now(UTC)


def _context(user_id: uuid.UUID) -> str:
    return f"mfa:{user_id}"


def _hash_recovery(code: str) -> str:
    normalised = code.strip().lower().replace("-", "").replace(" ", "")
    key = get_settings().secret_key.encode()
    return hmac.new(key, normalised.encode(), hashlib.sha256).hexdigest()


def _new_recovery_code() -> str:
    raw = "".join(secrets.choice(_ALPHABET) for _ in range(10))
    return f"{raw[:5]}-{raw[5:]}"


def get_mfa(db: Session, user_id: uuid.UUID) -> UserMfa | None:
    return db.get(UserMfa, user_id)


def is_enabled(db: Session, user_id: uuid.UUID) -> bool:
    mfa = get_mfa(db, user_id)
    return mfa is not None and mfa.enabled_at is not None


def recovery_codes_left(db: Session, user_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count())
        .select_from(MfaRecoveryCode)
        .where(MfaRecoveryCode.user_id == user_id, MfaRecoveryCode.used_at.is_(None))
    )


def start_setup(db: Session, user: User) -> tuple[str, str]:
    """Create (or replace) an unconfirmed secret. Returns (secret, otpauth URI)."""
    mfa = get_mfa(db, user.id)
    if mfa is not None and mfa.enabled_at is not None:
        raise MfaError("Two-step login is already on. Turn it off first to set it up again.")
    secret = totp.new_secret()
    if mfa is None:
        mfa = UserMfa(user_id=user.id, secret_encrypted="")
        db.add(mfa)
    mfa.secret_encrypted = encrypt(secret, _context(user.id))
    mfa.last_used_step = None
    db.flush()
    return secret, totp.provisioning_uri(secret, user.email)


def _check_totp(mfa: UserMfa, code: str) -> bool:
    secret = decrypt(mfa.secret_encrypted, _context(mfa.user_id))
    step = totp.match_step(secret, code)
    if step is None:
        return False
    if mfa.last_used_step is not None and step <= mfa.last_used_step:
        return False  # replay of a code already used
    mfa.last_used_step = step
    return True


def _new_recovery_codes(db: Session, user_id: uuid.UUID) -> list[str]:
    db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
    codes = [_new_recovery_code() for _ in range(RECOVERY_CODE_COUNT)]
    db.add_all(MfaRecoveryCode(user_id=user_id, code_hash=_hash_recovery(c)) for c in codes)
    db.flush()
    return codes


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


def enable(db: Session, user: User, session: UserSession, code: str) -> list[str]:
    """Confirm setup with a code from the app. Returns recovery codes (shown once)."""
    mfa = get_mfa(db, user.id)
    if mfa is None:
        raise MfaError("Start setup first")
    if mfa.enabled_at is not None:
        raise MfaError("Two-step login is already on")
    if not _check_totp(mfa, code):
        raise MfaInvalidCode(
            "That code is not correct. Check the time on your phone and try again."
        )
    mfa.enabled_at = _now()
    codes = _new_recovery_codes(db, user.id)
    _end_other_sessions(db, user.id, keep=session.id)
    record_event(db, action="mfa.enabled", organization_id=None, actor_user_id=user.id)
    return codes


def verify_login(db: Session, user: User, session: UserSession, code: str) -> str:
    """Second step of login. Accepts an app code or a recovery code. Returns which was used."""
    mfa = get_mfa(db, user.id)
    if mfa is None or mfa.enabled_at is None:
        raise MfaError("Two-step login is not on for this account")
    method = None
    if _check_totp(mfa, code):
        method = "app"
    else:
        hit = db.scalar(
            select(MfaRecoveryCode).where(
                MfaRecoveryCode.user_id == user.id,
                MfaRecoveryCode.code_hash == _hash_recovery(code),
                MfaRecoveryCode.used_at.is_(None),
            )
        )
        if hit is not None:
            hit.used_at = _now()
            method = "recovery_code"
    if method is None:
        record_event(db, action="mfa.failed", organization_id=None, actor_user_id=user.id)
        raise MfaInvalidCode("That code is not correct")
    session.mfa_pending = False
    record_event(
        db,
        action="mfa.verified",
        organization_id=None,
        actor_user_id=user.id,
        details={"method": method},
    )
    return method


def disable(db: Session, user: User, session: UserSession, *, password: str, code: str) -> None:
    """Needs both the password and a current code (or recovery code)."""
    mfa = get_mfa(db, user.id)
    if mfa is None or mfa.enabled_at is None:
        raise MfaError("Two-step login is not on")
    if not verify_password(password, user.password_hash):
        raise MfaInvalidCode("Password is not correct")
    verify_login(db, user, session, code)
    db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    db.delete(mfa)
    _end_other_sessions(db, user.id, keep=session.id)
    db.flush()
    record_event(db, action="mfa.disabled", organization_id=None, actor_user_id=user.id)


def regenerate_recovery_codes(
    db: Session, user: User, session: UserSession, code: str
) -> list[str]:
    mfa = get_mfa(db, user.id)
    if mfa is None or mfa.enabled_at is None:
        raise MfaError("Two-step login is not on")
    if not _check_totp(mfa, code):
        raise MfaInvalidCode("That code is not correct")
    codes = _new_recovery_codes(db, user.id)
    record_event(
        db, action="mfa.recovery_codes_regenerated", organization_id=None, actor_user_id=user.id
    )
    return codes
