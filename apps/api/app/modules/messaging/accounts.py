"""Email & SMS, stage 2: the business's own sending accounts (primary + optional backup)."""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.crypto import decrypt, encrypt
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.audit.service import record_event
from app.modules.integrations.publishers import check_public_https_url
from app.modules.messaging import contacts, dnscheck, senders, sms, tracking
from app.modules.messaging.models import EMAIL_PROVIDERS, ROLES, SMS_PROVIDERS, SendingAccount

router = APIRouter(prefix="/api/messaging", tags=["messaging"])

PERMISSION = "integrations.manage"
TESTS_PER_HOUR = 20
SMS_TEST_SENDS_PER_HOUR = 5
MAX_EXTRA_FIELDS = 10
DNS_CHECKS_PER_HOUR = 30
HOST_RE = re.compile(r"^(?=.{1,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
HEADER_RE = re.compile(r"^[A-Za-z0-9-]{1,60}$")
FIELD_RE = re.compile(r"^[A-Za-z0-9_.-]{1,60}$")


def _one_line(v: str) -> str:
    if any(ord(c) < 32 for c in v):
        raise ValueError("must be on one line")
    return v.strip()


def Line(max_length: int, min_length: int = 0):  # noqa: N802
    return Annotated[
        str, Field(min_length=min_length, max_length=max_length), AfterValidator(_one_line)
    ]


class AccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal[EMAIL_PROVIDERS]  # type: ignore[valid-type]
    name: Line(100) = ""
    from_email: EmailStr
    from_name: Line(100) = ""
    reply_to: EmailStr | None = None
    hourly_limit: int = Field(100, ge=1, le=5000)
    daily_limit: int = Field(500, ge=1, le=50000)
    # SMTP
    host: Line(253) | None = None
    port: int | None = None
    security: Literal["ssl", "starttls"] | None = None
    username: Line(320) | None = None
    # HTTP API
    url: Line(500) | None = None
    auth_header: Line(60) | None = None
    to_field: Line(60) | None = None
    subject_field: Line(60) | None = None
    text_field: Line(60) | None = None
    html_field: Line(60) | None = None
    from_field: Line(60) | None = None
    # Password / API key / auth header value. Leave out to keep the saved one.
    secret: Annotated[str, Field(min_length=1, max_length=2000)] | None = None


def _context(a: SendingAccount) -> str:
    return f"sending_account:{a.id}"


def _secret(a: SendingAccount) -> str | None:
    return decrypt(a.secret_encrypted, _context(a)) if a.secret_encrypted else None


def _warnings(a: SendingAccount) -> list[str]:
    c = a.config
    out = []
    from_domain = c.get("from_email", "").rsplit("@", 1)[-1].lower()
    if a.provider == "smtp":
        user = (c.get("username") or "").lower()
        if "@" in user and user.rsplit("@", 1)[-1] != from_domain:
            out.append(
                "Your “from” address is on a different domain from the login. Many servers "
                "refuse that; use an address on the same domain, or one your provider allows."
            )
        if from_domain in ("gmail.com", "yahoo.com", "outlook.com", "hotmail.com"):
            out.append(
                "Free mailboxes (Gmail, Yahoo, Outlook) allow only a few hundred emails a day "
                "and often land in spam for bulk messages. A business domain works better."
            )
    if a.provider == "twilio" and str(c.get("sender", "")).startswith("+1"):
        out.append(
            "A US (+1) number often cannot deliver to Nigerian networks. Use an approved "
            "sender ID or a local route for Nigerian customers."
        )
    if a.daily_limit < a.hourly_limit:
        out.append("Your daily limit is lower than your hourly limit.")
    return out


def _out(a: SendingAccount | None) -> dict | None:
    if a is None:
        return None
    return {
        "id": str(a.id),
        "provider": a.provider,
        "role": a.role,
        "name": a.name,
        "config": a.config,
        "secret_set": bool(a.secret_encrypted),
        "hourly_limit": a.hourly_limit,
        "daily_limit": a.daily_limit,
        "status": a.status,
        "last_tested_at": a.last_tested_at.isoformat() if a.last_tested_at else None,
        "last_error": a.last_error,
        "warnings": _warnings(a),
        "inbound_url": (
            tracking.sms_inbound_url(a.organization_id, a.id, a.provider)
            if a.channel == "sms"
            else None
        ),
    }


def _get(db: Session, ws: uuid.UUID, channel: str, role: str) -> SendingAccount | None:
    return db.scalar(
        select(SendingAccount).where(
            SendingAccount.workspace_id == ws,
            SendingAccount.channel == channel,
            SendingAccount.role == role,
        )
    )


def _audit(db, tenant, action, a: SendingAccount, details=None):
    record_event(
        db,
        action=action,
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="sending_account",
        target_id=str(a.id),
        details={"channel": a.channel, "role": a.role, "provider": a.provider} | (details or {}),
    )


def _config(body: AccountIn) -> dict:
    """Check the settings for the chosen provider and keep only what it needs."""
    c: dict = {"from_email": str(body.from_email).lower(), "from_name": body.from_name}
    if body.reply_to:
        c["reply_to"] = str(body.reply_to).lower()
    if body.provider == "smtp":
        host = (body.host or "").lower().rstrip(".")
        if not HOST_RE.match(host):
            raise HTTPException(422, "Server: enter the server name, e.g. smtp.zoho.com")
        if body.port not in senders.SMTP_PORTS:
            raise HTTPException(422, "Port: use 465, 587, 2525 or 25")
        if not body.username:
            raise HTTPException(422, "Username: enter the login for the email server")
        c |= {
            "host": host,
            "port": body.port,
            "security": body.security or ("ssl" if body.port == 465 else "starttls"),
            "username": body.username,
        }
    elif body.provider == "http_email":
        try:
            c["url"] = check_public_https_url(body.url or "")
        except ValueError as exc:
            raise HTTPException(422, f"Address: {exc}") from None
        if body.auth_header and not HEADER_RE.match(body.auth_header):
            raise HTTPException(422, "Header name: letters, numbers and - only")
        c["auth_header"] = body.auth_header or "Authorization"
        for k, default in senders.HTTP_FIELDS.items():
            v = getattr(body, k) or default
            if not FIELD_RE.match(v):
                raise HTTPException(422, "Field names: letters, numbers, _ . - only")
            c[k] = v
    return c


# --- Accounts ----------------------------------------------------------------------------------


@router.get("/sending-accounts")
def list_accounts(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    ws = tenant.workspace.id
    return {ch: {role: _out(_get(db, ws, ch, role)) for role in ROLES} for ch in ("email", "sms")}


@router.put("/sending-accounts/email/{role}")
def save_email_account(
    role: Literal[ROLES],  # type: ignore[valid-type]
    body: AccountIn,
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    ws = tenant.workspace.id
    if role == "backup" and _get(db, ws, "email", "primary") is None:
        raise HTTPException(
            409, "Add your main account first; the backup is used only if it fails."
        )
    config = _config(body)
    a = _get(db, ws, "email", role)
    new = a is None
    # A key for one service is never reused for another.
    keeps_secret = not new and a.provider == body.provider and bool(a.secret_encrypted)
    needs_secret = body.provider in ("smtp", "resend")
    if needs_secret and body.secret is None and not keeps_secret:
        raise HTTPException(
            422,
            "Password: enter the password for the email server"
            if body.provider == "smtp"
            else "API key: paste your Resend API key",
        )
    if new:
        a = SendingAccount(
            organization_id=tenant.organization.id,
            workspace_id=ws,
            channel="email",
            role=role,
            created_by_user_id=tenant.user.id,
        )
        db.add(a)
    elif not keeps_secret:
        a.secret_encrypted = None
    a.provider = body.provider
    a.name = (
        body.name or {"smtp": "SMTP", "resend": "Resend", "http_email": "HTTP API"}[body.provider]
    )
    a.config = config
    a.hourly_limit = body.hourly_limit
    a.daily_limit = body.daily_limit
    a.status, a.last_error, a.last_tested_at = "untested", None, None
    db.flush()
    if body.secret is not None:
        a.secret_encrypted = encrypt(body.secret, _context(a))
    db.flush()
    _audit(db, tenant, "sending_account.created" if new else "sending_account.updated", a)
    out = _out(a)
    db.commit()
    return out


@router.delete("/sending-accounts/{channel}/{role}", status_code=204)
def delete_account(
    channel: Literal["email", "sms"],
    role: Literal[ROLES],  # type: ignore[valid-type]
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    ws = tenant.workspace.id
    a = _get(db, ws, channel, role)
    if a is None:
        raise HTTPException(404, "Not found")
    _audit(db, tenant, "sending_account.deleted", a)
    db.delete(a)
    db.flush()
    if role == "primary":
        backup = _get(db, ws, channel, "backup")
        if backup is not None:  # the backup takes over, so sending keeps working
            backup.role = "primary"
            _audit(db, tenant, "sending_account.promoted", backup)
    db.commit()


def _limit_tests(tenant: TenantContext) -> None:
    try:
        rate_limit.hit(
            "sending_test", str(tenant.workspace.id), limit=TESTS_PER_HOUR, window_seconds=3600
        )
    except rate_limit.RateLimited as exc:
        raise HTTPException(
            429,
            "Too many tests. Please wait a while and try again.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


def _record(db, tenant, a: SendingAccount, ok: bool, message: str, action: str) -> dict:
    a.status = "ok" if ok else "error"
    a.last_error = None if ok else message[:300]
    a.last_tested_at = datetime.now(UTC)
    _audit(db, tenant, action, a, {"ok": ok})
    out = {"ok": ok, "message": message, "account": _out(a)}
    db.commit()
    return out


@router.post("/sending-accounts/email/{role}/test")
def test_account(
    role: Literal[ROLES],  # type: ignore[valid-type]
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    """Check the account without sending anything."""
    a = _get(db, tenant.workspace.id, "email", role)
    if a is None:
        raise HTTPException(404, "Add the account first")
    _limit_tests(tenant)
    try:
        message = senders.test_connection(a.provider, a.config, _secret(a))
        ok = a.provider != "http_email"  # an HTTP API is only proven by a real send
        if not ok:
            return {"ok": None, "message": message, "account": _out(a)}
    except senders.SendError as exc:
        return _record(db, tenant, a, False, str(exc), "sending_account.tested")
    return _record(db, tenant, a, True, message, "sending_account.tested")


@router.post("/sending-accounts/email/{role}/test-send")
def test_send(
    role: Literal[ROLES],  # type: ignore[valid-type]
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    """Send a real test email, only ever to the signed-in person's own address."""
    a = _get(db, tenant.workspace.id, "email", role)
    if a is None:
        raise HTTPException(404, "Add the account first")
    _limit_tests(tenant)
    to = tenant.user.email
    out = senders.OutEmail(
        to=to,
        subject="Test email from Workflux Marketing HQ",
        text=(
            f"Hello,\n\nThis is a test from your {a.name} sending account in Workflux "
            "Marketing HQ. If you can read this, your campaigns can be sent through it.\n\n"
            "Tip: if this landed in spam, run the domain check in Email & SMS.\n"
        ),
        html=(
            "<p>Hello,</p><p>This is a test from your sending account in Workflux Marketing "
            "HQ. If you can read this, your campaigns can be sent through it.</p>"
            "<p>Tip: if this landed in spam, run the domain check in Email &amp; SMS.</p>"
        ),
    )
    try:
        senders.send_email(a.provider, a.config, _secret(a), out)
    except senders.SendError as exc:
        return _record(db, tenant, a, False, str(exc), "sending_account.test_sent")
    return _record(
        db,
        tenant,
        a,
        True,
        f"Test email sent to {to}. Check your inbox (and spam).",
        "sending_account.test_sent",
    )


@router.get("/domain-check")
def domain_check(
    domain: str | None = Query(None, max_length=253),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    """Check the DNS settings of the sending domain (or any domain the business types in)."""
    if not domain:
        a = _get(db, tenant.workspace.id, "email", "primary")
        if a is None:
            raise HTTPException(422, "Type a domain, or add a sending account first")
        domain = a.config.get("from_email", "")
    d = dnscheck.clean_domain(domain)
    if not d:
        raise HTTPException(422, "Enter a domain like yourbusiness.com")
    try:
        rate_limit.hit(
            "domain_check", str(tenant.workspace.id), limit=DNS_CHECKS_PER_HOUR, window_seconds=3600
        )
    except rate_limit.RateLimited as exc:
        raise HTTPException(
            429,
            "Too many checks. Please wait a while.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    return dnscheck.check(d)


# --- SMS accounts ------------------------------------------------------------------------------


class SmsAccountIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: Literal[SMS_PROVIDERS]  # type: ignore[valid-type]
    name: Line(100) = ""
    # Sender: a phone number (+234...), a sender name of up to 11 letters/numbers,
    # or (Twilio) a Messaging Service SID.
    sender: Line(40) = ""
    hourly_limit: int = Field(100, ge=1, le=5000)
    daily_limit: int = Field(500, ge=1, le=50000)
    # Twilio
    account_sid: Line(40) | None = None
    # Any HTTP SMS API
    url: Line(500) | None = None
    body_format: Literal["json", "form"] = "json"
    key_in: Literal["header", "body"] = "header"
    auth_header: Line(60) | None = None
    key_field: Line(60) | None = None
    to_field: Line(60) | None = None
    message_field: Line(60) | None = None
    sender_field: Line(60) | None = None
    phone_style: Literal["plus", "digits"] = "plus"
    extra_fields: dict[str, Line(200)] = Field(default_factory=dict)
    # Auth token / API key. Leave out to keep the saved one.
    secret: Annotated[str, Field(min_length=1, max_length=2000)] | None = None


def _sender_ok(sender: str) -> bool:
    return bool(
        sms.E164_RE.match(sender)
        or sms.SENDER_ID_RE.match(sender)
        or sms.TWILIO_SERVICE_RE.match(sender)
    )


def _sms_config(body: SmsAccountIn) -> dict:
    sender = body.sender.strip()
    if sender and sender[0] in "+0" and not sms.TWILIO_SERVICE_RE.match(sender):
        sender = contacts.normalize_phone(sender) or sender
    if sender and not _sender_ok(sender):
        raise HTTPException(
            422,
            "Sender: use a phone number like +2348031234567, or a sender name of up to 11 "
            "letters and numbers",
        )
    c: dict = {"sender": sender}
    if body.provider == "twilio":
        sid = (body.account_sid or "").strip()
        if not sms.TWILIO_SID_RE.match(sid):
            raise HTTPException(
                422, "Account SID: copy it from your Twilio console (starts with AC)"
            )
        if not sender:
            raise HTTPException(
                422, "Sender: enter your Twilio number, sender ID or Messaging Service SID"
            )
        return c | {"account_sid": sid}
    try:
        c["url"] = check_public_https_url(body.url or "")
    except ValueError as exc:
        raise HTTPException(422, f"Address: {exc}") from None
    if body.auth_header and not HEADER_RE.match(body.auth_header):
        raise HTTPException(422, "Header name: letters, numbers and - only")
    names = {k: getattr(body, k) or v for k, v in sms.HTTP_SMS_FIELDS.items()}
    names["key_field"] = body.key_field or "api_key"
    for v in names.values():
        if not FIELD_RE.match(v):
            raise HTTPException(422, "Field names: letters, numbers, _ . - only")
    if len(body.extra_fields) > MAX_EXTRA_FIELDS:
        raise HTTPException(422, f"Fixed fields: up to {MAX_EXTRA_FIELDS}")
    for k in body.extra_fields:
        if not FIELD_RE.match(k):
            raise HTTPException(422, "Fixed fields: names may use letters, numbers, _ . - only")
        if k in names.values():
            raise HTTPException(422, f"Fixed fields: “{k}” is already used for something else")
    return (
        c
        | names
        | {
            "body_format": body.body_format,
            "key_in": body.key_in,
            "auth_header": body.auth_header or "Authorization",
            "phone_style": body.phone_style,
            "extra_fields": dict(body.extra_fields),
        }
    )


@router.put("/sending-accounts/sms/{role}")
def save_sms_account(
    role: Literal[ROLES],  # type: ignore[valid-type]
    body: SmsAccountIn,
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    ws = tenant.workspace.id
    if role == "backup" and _get(db, ws, "sms", "primary") is None:
        raise HTTPException(
            409, "Add your main account first; the backup is used only if it fails."
        )
    config = _sms_config(body)
    a = _get(db, ws, "sms", role)
    new = a is None
    keeps_secret = not new and a.provider == body.provider and bool(a.secret_encrypted)
    if body.provider == "twilio" and body.secret is None and not keeps_secret:
        raise HTTPException(422, "Auth Token: copy it from your Twilio console")
    if new:
        a = SendingAccount(
            organization_id=tenant.organization.id,
            workspace_id=ws,
            channel="sms",
            role=role,
            created_by_user_id=tenant.user.id,
        )
        db.add(a)
    elif not keeps_secret:
        a.secret_encrypted = None
    a.provider = body.provider
    a.name = body.name or {"twilio": "Twilio", "http_sms": "SMS API"}[body.provider]
    a.config = config
    a.hourly_limit = body.hourly_limit
    a.daily_limit = body.daily_limit
    a.status, a.last_error, a.last_tested_at = "untested", None, None
    db.flush()
    if body.secret is not None:
        a.secret_encrypted = encrypt(body.secret, _context(a))
    db.flush()
    _audit(db, tenant, "sending_account.created" if new else "sending_account.updated", a)
    out = _out(a)
    db.commit()
    return out


@router.post("/sending-accounts/sms/{role}/test")
def test_sms_account(
    role: Literal[ROLES],  # type: ignore[valid-type]
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    a = _get(db, tenant.workspace.id, "sms", role)
    if a is None:
        raise HTTPException(404, "Add the account first")
    _limit_tests(tenant)
    try:
        message = sms.test_connection(a.provider, a.config, _secret(a))
    except senders.SendError as exc:
        return _record(db, tenant, a, False, str(exc), "sending_account.tested")
    if a.provider == "http_sms":  # only a real send proves an HTTP API works
        return {"ok": None, "message": message, "account": _out(a)}
    return _record(db, tenant, a, True, message, "sending_account.tested")


class TestSmsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to: Line(40, 5)


@router.post("/sending-accounts/sms/{role}/test-send")
def test_send_sms(
    role: Literal[ROLES],  # type: ignore[valid-type]
    body: TestSmsIn,
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    """Send one fixed test SMS (the text cannot be changed, so this cannot be misused)."""
    a = _get(db, tenant.workspace.id, "sms", role)
    if a is None:
        raise HTTPException(404, "Add the account first")
    to = contacts.normalize_phone(body.to)
    if not to:
        raise HTTPException(422, "Enter a phone number like 0803 123 4567")
    _limit_tests(tenant)
    try:
        rate_limit.hit(
            "sms_test_send",
            str(tenant.workspace.id),
            limit=SMS_TEST_SENDS_PER_HOUR,
            window_seconds=3600,
        )
    except rate_limit.RateLimited as exc:
        raise HTTPException(
            429,
            "Too many test SMS. Please wait a while and try again.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    # Agencies send for a client (the workspace); a business sends as itself.
    who = (
        tenant.workspace.name if tenant.organization.kind == "agency" else tenant.organization.name
    )
    business = re.sub(r"\s+", " ", who)[:40]
    text = f"Test from {business} via Workflux Marketing HQ. Your SMS account works."
    try:
        sms.send_sms(a.provider, a.config, _secret(a), to, text)
    except senders.SendError as exc:
        return _record(db, tenant, a, False, str(exc), "sending_account.test_sent")
    return _record(
        db,
        tenant,
        a,
        True,
        f"Test SMS sent to {to}. It can take a minute to arrive.",
        "sending_account.test_sent",
    )


class SegmentsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: Annotated[str, Field(max_length=2000)]


@router.post("/sms/segments")
def count_segments(body: SegmentsIn, tenant: TenantContext = Depends(get_tenant)):
    """How many SMS a message costs per person, and what makes it longer."""
    return sms.segments(body.text).__dict__
