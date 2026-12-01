"""Sending email.

Flow: a request decides to send an email -> `queue_email()` renders it and records an
EmailLog row (no body, no links) -> after the response, `deliver()` sends it through the
configured backend and records the result. Sending after the response keeps requests fast
and means "forgot password" answers in the same time whether or not the account exists.

Backends: resend (real), memory (tests), file (local/E2E), console (log only).
"""

from __future__ import annotations

import json
import logging
import threading
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path

import httpx
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.email.models import EmailLog

log = logging.getLogger(__name__)

RESEND_URL = "https://api.resend.com/emails"


@dataclass
class EmailMessage:
    to: str
    subject: str
    html: str
    text: str
    template: str
    log_id: uuid.UUID | None = None
    user_id: uuid.UUID | None = None
    links: dict[str, str] = field(default_factory=dict)  # for tests only, never stored


class EmailSendError(Exception):
    pass


# --- Backends ----------------------------------------------------------------------------

_memory_lock = threading.Lock()
MEMORY_OUTBOX: list[EmailMessage] = []


def _send_memory(msg: EmailMessage) -> str:
    with _memory_lock:
        MEMORY_OUTBOX.append(msg)
    return f"memory-{len(MEMORY_OUTBOX)}"


def _send_file(msg: EmailMessage) -> str:
    path = Path(get_settings().email_file_path)
    record = {
        "to": msg.to,
        "subject": msg.subject,
        "template": msg.template,
        "text": msg.text,
        "links": msg.links,
    }
    with _memory_lock, path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record) + "\n")
    return f"file-{msg.log_id}"


def _send_console(msg: EmailMessage) -> str:
    log.info("EMAIL to=%s subject=%r\n%s", msg.to, msg.subject, msg.text)
    return "console"


def _send_resend(msg: EmailMessage, client: httpx.Client | None = None) -> str:
    s = get_settings()
    payload = {
        "from": s.email_from,
        "to": [msg.to],
        "subject": msg.subject,
        "html": msg.html,
        "text": msg.text,
    }
    headers = {
        "Authorization": f"Bearer {s.resend_api_key}",
        # Resend ignores a repeat with the same key, so a retry never sends twice.
        "Idempotency-Key": str(msg.log_id or uuid.uuid4()),
    }
    own = client is None
    client = client or httpx.Client(timeout=10)
    try:
        r = client.post(RESEND_URL, json=payload, headers=headers)
    except httpx.HTTPError as exc:
        raise EmailSendError(f"Could not reach Resend: {type(exc).__name__}") from exc
    finally:
        if own:
            client.close()
    if r.status_code >= 400:
        try:
            detail = r.json().get("message", "")
        except ValueError:
            detail = ""
        raise EmailSendError(f"Resend refused the email ({r.status_code}): {detail}"[:500])
    return str(r.json().get("id", ""))


def send_now(msg: EmailMessage) -> str:
    backend = get_settings().email_backend
    return {
        "resend": _send_resend,
        "memory": _send_memory,
        "file": _send_file,
        "console": _send_console,
    }[backend](msg)


# --- Queue and deliver -----------------------------------------------------------------


def queue_email(db: Session, msg: EmailMessage) -> EmailMessage:
    entry = EmailLog(to_address=msg.to, template=msg.template, user_id=msg.user_id)
    db.add(entry)
    db.flush()
    msg.log_id = entry.id
    return msg


# Tests set this to their own session (rolled back after each test).
DELIVERY_SESSION_OVERRIDE: Session | None = None


def deliver(messages: list[EmailMessage]) -> None:
    """Send queued messages and record each result. Never raises."""
    if not messages:
        return
    own = DELIVERY_SESSION_OVERRIDE is None
    if own:
        from app.core.database import get_engine

        db = Session(get_engine(), expire_on_commit=False)
    else:
        db = DELIVERY_SESSION_OVERRIDE
    try:
        for msg in messages:
            entry = db.get(EmailLog, msg.log_id) if msg.log_id else None
            try:
                provider_id = send_now(msg)
                status, error = "sent", None
            except Exception as exc:  # recorded, not raised: the user's action still succeeded
                provider_id, status, error = None, "failed", str(exc)[:500]
                log.error("Email %s to %s failed: %s", msg.template, msg.to, error)
            if entry is not None:
                entry.status = status
                entry.error = error
                entry.provider_id = provider_id
                entry.attempts += 1
                entry.sent_at = datetime.now(UTC) if status == "sent" else None
        db.commit()
    finally:
        if own:
            db.close()
