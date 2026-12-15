"""Public endpoints used by people who received a campaign, and by SMS providers.

No login. Every link carries a signed token (see tracking.py), so it only works for the one
message it was made for. Nothing personal is shown beyond the business name and whether
the person is unsubscribed.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from datetime import UTC, datetime
from urllib.parse import urlsplit

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.database import get_db
from app.core.deps import client_ip
from app.core.tenancy import set_tenant_context
from app.modules.crm.models import Lead, LeadActivity
from app.modules.messaging import contacts, tracking
from app.modules.messaging.accounts import _secret
from app.modules.messaging.models import MessageDelivery, SendingAccount, Suppression
from app.modules.organizations.models import Organization, Workspace

router = APIRouter(prefix="/api/public", tags=["messaging-public"])

STOP_WORDS = {"stop", "stopall", "unsubscribe", "cancel", "end", "quit", "optout", "opt-out"}
GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


def _now() -> datetime:
    return datetime.now(UTC)


def _limit(request: Request, scope: str, limit: int) -> None:
    try:
        rate_limit.hit(scope, client_ip(request) or "unknown", limit=limit, window_seconds=3600)
    except rate_limit.RateLimited as exc:
        raise HTTPException(
            429, "Too many requests.", headers={"Retry-After": str(exc.retry_after)}
        ) from exc


def _delivery(db: Session, token: str) -> MessageDelivery | None:
    found = tracking.read("delivery", token)
    if not found:
        return None
    org_id, delivery_id = found
    set_tenant_context(db, org_id, None)
    d = db.get(MessageDelivery, delivery_id)
    return d if d is not None and d.organization_id == org_id else None


def _business(db: Session, d: MessageDelivery) -> str:
    org = db.get(Organization, d.organization_id)
    if org is not None and org.kind == "agency":
        ws = db.get(Workspace, d.workspace_id)
        return ws.name if ws else org.name
    return org.name if org else ""


def opt_out(db: Session, workspace_id, organization_id, channel: str, address: str, how: str):
    """The person asked to stop: do-not-contact list + consent withdrawn on their leads."""
    if not db.scalar(
        select(Suppression.id).where(
            Suppression.workspace_id == workspace_id,
            Suppression.channel == channel,
            Suppression.value == address,
        )
    ):
        db.add(
            Suppression(
                organization_id=organization_id,
                workspace_id=workspace_id,
                channel=channel,
                value=address,
                reason="unsubscribed" if channel == "email" else "stop_reply",
                note=how,
            )
        )
    column = Lead.email if channel == "email" else Lead.phone
    for lead in db.scalars(
        select(Lead).where(Lead.workspace_id == workspace_id, column.is_not(None))
    ):
        raw = lead.email if channel == "email" else lead.phone
        if contacts.normalize(channel, raw) == address and lead.marketing_consent:
            lead.marketing_consent, lead.consent_at, lead.consent_source = False, None, None
            db.add(
                LeadActivity(
                    organization_id=lead.organization_id,
                    workspace_id=lead.workspace_id,
                    lead_id=lead.id,
                    kind="consent",
                    body="Marketing consent withdrawn: " + how.lower(),
                    details={"agreed": False, "source": "opt_out"},
                )
            )


# --- Unsubscribe -------------------------------------------------------------------------------


@router.get("/u/{token}")
def unsubscribe_info(token: str, request: Request, db: Session = Depends(get_db)):
    _limit(request, "public_unsub", 120)
    d = _delivery(db, token)
    if d is None:
        raise HTTPException(404, "This link is not valid")
    return {"business": _business(db, d), "unsubscribed": d.unsubscribed_at is not None}


@router.post("/u/{token}")
def unsubscribe(token: str, request: Request, db: Session = Depends(get_db)):
    """Also used by email apps' one-click "Unsubscribe" button (RFC 8058)."""
    _limit(request, "public_unsub", 120)
    d = _delivery(db, token)
    if d is None:
        raise HTTPException(404, "This link is not valid")
    if d.unsubscribed_at is None:
        d.unsubscribed_at = _now()
        how = "Unsubscribed from an email" if d.channel == "email" else "Opted out from an SMS"
        opt_out(db, d.workspace_id, d.organization_id, d.channel, d.address, how)
    business = _business(db, d)
    db.commit()
    return {"business": business, "unsubscribed": True}


# --- Opens and clicks --------------------------------------------------------------------------


@router.get("/o/{token}.gif")
def opened(token: str, db: Session = Depends(get_db)):
    d = _delivery(db, token)
    if d is not None and d.opened_at is None:
        d.opened_at = _now()
        db.commit()
    return Response(GIF, media_type="image/gif", headers={"Cache-Control": "no-store"})


@router.get("/c/{token}")
def clicked(
    token: str,
    u: str = Query(..., max_length=2000),
    s: str = Query(..., max_length=40),
    db: Session = Depends(get_db),
):
    # Only links that were really in the message (signed), and only web links.
    if not hmac.compare_digest(s, tracking.link_sig(token, u)):
        raise HTTPException(404, "This link is not valid")
    if urlsplit(u).scheme not in ("http", "https"):
        raise HTTPException(404, "This link is not valid")
    d = _delivery(db, token)
    if d is not None:
        now = _now()
        if d.clicked_at is None:
            d.clicked_at = now
        if d.opened_at is None:
            d.opened_at = now
        db.commit()
    return RedirectResponse(u, status_code=302)


# --- SMS: replies (STOP) and delivery reports -------------------------------------------------


def _account(db: Session, token: str) -> SendingAccount | None:
    found = tracking.read("sms-inbound", token)
    if not found:
        return None
    org_id, account_id = found
    set_tenant_context(db, org_id, None)
    a = db.get(SendingAccount, account_id)
    return a if a is not None and a.organization_id == org_id and a.channel == "sms" else None


def twilio_signature_ok(request_url: str, params: dict, auth_token: str, sent: str) -> bool:
    data = request_url + "".join(f"{k}{params[k]}" for k in sorted(params))
    digest = hmac.new(auth_token.encode(), data.encode(), hashlib.sha1).digest()
    return hmac.compare_digest(base64.b64encode(digest).decode(), sent or "")


def _is_stop(text: str) -> bool:
    words = re.findall(r"[a-z-]+", (text or "").lower())
    return bool(words) and words[0] in STOP_WORDS


def _handle_reply(db: Session, a: SendingAccount, sender: str, text: str) -> bool:
    phone = contacts.normalize_phone(sender)
    if not phone or not _is_stop(text):
        return False
    opt_out(db, a.workspace_id, a.organization_id, "sms", phone, "Replied STOP by SMS")
    return True


async def _params(request: Request) -> dict:
    if request.headers.get("content-type", "").startswith("application/json"):
        try:
            body = await request.json()
        except ValueError:
            body = {}
        return {k: str(v) for k, v in body.items()} if isinstance(body, dict) else {}
    if request.method == "POST":
        form = await request.form()
        return {k: str(v) for k, v in form.items()}
    return dict(request.query_params)


@router.post("/sms/twilio/{token}")
async def twilio_inbound(token: str, request: Request, db: Session = Depends(get_db)):
    """Twilio calls this when someone replies to the business's number."""
    a = _account(db, token)
    if a is None or a.provider != "twilio":
        raise HTTPException(404, "Not found")
    params = await _params(request)
    url = f"{tracking.base_url()}/api/public/sms/twilio/{token}"
    if not twilio_signature_ok(
        url, params, _secret(a) or "", request.headers.get("x-twilio-signature", "")
    ):
        raise HTTPException(403, "Bad signature")
    if _handle_reply(db, a, params.get("From", ""), params.get("Body", "")):
        db.commit()
    return Response('<?xml version="1.0" encoding="UTF-8"?><Response/>', media_type="text/xml")


SENDER_KEYS = ("from", "sender", "msisdn", "phone", "From", "mobile", "number")
TEXT_KEYS = ("text", "message", "body", "sms", "Body", "content")


@router.api_route("/sms/inbound/{token}", methods=["GET", "POST"])
async def generic_inbound(token: str, request: Request, db: Session = Depends(get_db)):
    """Other SMS companies forward replies here (the secret link itself is the password)."""
    _limit(request, "sms_inbound", 600)
    a = _account(db, token)
    if a is None:
        raise HTTPException(404, "Not found")
    params = await _params(request)
    sender = next((params[k] for k in SENDER_KEYS if params.get(k)), "")
    text = next((params[k] for k in TEXT_KEYS if params.get(k)), "")
    stopped = _handle_reply(db, a, sender, text)
    if stopped:
        db.commit()
    return {"ok": True, "opted_out": stopped}


@router.post("/sms/status/{token}")
async def twilio_status(token: str, request: Request, db: Session = Depends(get_db)):
    """Twilio reports whether an SMS reached the phone."""
    d = _delivery(db, token)
    if d is None:
        raise HTTPException(404, "Not found")
    params = await _params(request)
    account = db.scalar(
        select(SendingAccount).where(
            SendingAccount.workspace_id == d.workspace_id,
            SendingAccount.channel == "sms",
            SendingAccount.role == (d.via or "primary"),
        )
    )
    url = f"{tracking.base_url()}/api/public/sms/status/{token}"
    if (
        account is None
        or account.provider != "twilio"
        or not twilio_signature_ok(
            url, params, _secret(account) or "", request.headers.get("x-twilio-signature", "")
        )
    ):
        raise HTTPException(403, "Bad signature")
    status = params.get("MessageStatus", "").lower()
    if status == "delivered" and d.status in ("sent", "delivered"):
        d.status, d.delivered_at = "delivered", _now()
    elif status in ("undelivered", "failed") and d.status in ("sent", "delivered"):
        d.status = "failed"
        d.error = (
            f"Not delivered by the phone network (Twilio code {params.get('ErrorCode') or '?'})"
        )
    db.commit()
    return Response(status_code=204)
