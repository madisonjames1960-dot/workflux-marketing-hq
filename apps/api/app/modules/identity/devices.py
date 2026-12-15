"""Remember this device: skip the emailed two-step code on a browser the user trusts.

Safety rules:
- Only after a correct two-step code, and only when the user ticks the box.
- The browser gets a random 256-bit token in an HttpOnly, Secure, SameSite=Lax cookie that is
  sent only to /api/auth. Only its SHA-256 hash is stored.
- A remembered device skips the code only for the user it was made for, and the password is
  still needed. It ends on its expiry date (not extended by use).
- All of a user's remembered devices end when the password is reset, when two-step login is
  turned on or off, or when the user presses "Forget all devices".
"""

import uuid
from datetime import UTC, datetime, timedelta

from fastapi import Request, Response
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.security import new_token, token_digest
from app.modules.audit.service import record_event
from app.modules.identity.models import TrustedDevice

COOKIE_PATH = "/api/auth"


def _now() -> datetime:
    return datetime.now(UTC)


def _active(db: Session, token: str | None) -> TrustedDevice | None:
    if not token:
        return None
    row = db.scalar(select(TrustedDevice).where(TrustedDevice.token_hash == token_digest(token)))
    if row is None or row.revoked_at is not None or row.expires_at <= _now():
        return None
    return row


def cookie_token(request: Request) -> str | None:
    return request.cookies.get(get_settings().trusted_device_cookie_name)


def find_for_user(db: Session, request: Request, user_id: uuid.UUID) -> TrustedDevice | None:
    """This browser's remembered device, if it is valid and belongs to this user."""
    row = _active(db, cookie_token(request))
    return row if row is not None and row.user_id == user_id else None


def use(db: Session, device: TrustedDevice, user_id: uuid.UUID, ip: str | None) -> None:
    device.last_used_at = _now()
    record_event(
        db,
        action="mfa.skipped_remembered_device",
        organization_id=None,
        actor_user_id=user_id,
        target_type="trusted_device",
        target_id=str(device.id),
        ip_address=ip,
    )


def remember(db: Session, request: Request, user_id: uuid.UUID) -> str:
    """Make a remembered device for this browser and return the raw token (for the cookie).
    Replaces this browser's earlier remembered device, if any."""
    old = _active(db, cookie_token(request))
    if old is not None:
        old.revoked_at = _now()
    token = new_token()
    device = TrustedDevice(
        user_id=user_id,
        token_hash=token_digest(token),
        expires_at=_now() + timedelta(days=get_settings().trusted_device_days),
        user_agent=(request.headers.get("user-agent") or "")[:300] or None,
    )
    db.add(device)
    db.flush()
    record_event(
        db,
        action="mfa.device_remembered",
        organization_id=None,
        actor_user_id=user_id,
        target_type="trusted_device",
        target_id=str(device.id),
    )
    return token


def forget_all(db: Session, user_id: uuid.UUID) -> int:
    """End every remembered device of this user. Returns how many were ended."""
    result = db.execute(
        update(TrustedDevice)
        .where(TrustedDevice.user_id == user_id, TrustedDevice.revoked_at.is_(None))
        .values(revoked_at=_now())
    )
    return result.rowcount or 0


def count_active(db: Session, user_id: uuid.UUID) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(TrustedDevice)
            .where(
                TrustedDevice.user_id == user_id,
                TrustedDevice.revoked_at.is_(None),
                TrustedDevice.expires_at > _now(),
            )
        )
        or 0
    )


def set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        key=s.trusted_device_cookie_name,
        value=token,
        max_age=s.trusted_device_days * 24 * 3600,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path=COOKIE_PATH,
    )


def clear_cookie(response: Response) -> None:
    response.delete_cookie(get_settings().trusted_device_cookie_name, path=COOKIE_PATH)
