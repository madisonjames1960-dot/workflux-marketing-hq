"""Integrations: connect where content goes (webhook, Facebook Page), the publish log, and the
business's own Monid key for finding new leads."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from datetime import datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.crypto import encrypt
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.audit.service import record_event
from app.modules.integrations import monid, publishers
from app.modules.integrations.models import PUBLISH_PROVIDERS, ConnectedAccount, PublishAttempt

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


def key_context(account_id: uuid.UUID) -> str:
    return f"connected_account:{account_id}"


class AccountOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    provider: str
    name: str
    status: str
    last_error: str | None
    created_at: datetime
    target: str | None = None


def _out(a: ConnectedAccount) -> AccountOut:
    out = AccountOut.model_validate(a)
    if a.provider == "webhook":
        url = a.config.get("url", "")
        out.target = url.split("/")[2] if "://" in url else url  # host only
    elif a.provider == "monid":
        out.target = "key ending " + a.config.get("key_last4", "????")
    else:
        out.target = a.config.get("page_id")
    return out


def _audit(db, tenant, action, target_id, details=None):
    record_event(
        db,
        action=action,
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="connected_account",
        target_id=str(target_id),
        details=details or {},
    )


def _account(db: Session, tenant: TenantContext, account_id: uuid.UUID) -> ConnectedAccount:
    a = db.get(ConnectedAccount, account_id)
    if a is None or a.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "Connection not found")
    return a


@router.get("")
def overview(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    accounts = list(
        db.scalars(
            select(ConnectedAccount)
            .where(ConnectedAccount.workspace_id == tenant.workspace.id)
            .order_by(ConnectedAccount.created_at)
        )
    )
    finder = next((a for a in accounts if a.provider == "monid"), None)
    return {
        # Only places content can be posted to (the Monid key is not one of them).
        "accounts": [
            _out(a).model_dump(mode="json") for a in accounts if a.provider in PUBLISH_PROVIDERS
        ],
        "lead_finder": _out(finder).model_dump(mode="json") if finder else None,
        "available": [
            {
                "provider": "webhook",
                "label": "Webhook (Zapier, Make, n8n or your own server)",
                "ready": True,
            },
            {
                "provider": "facebook_page",
                "label": "Facebook Page",
                "ready": publishers.meta_ready(),
            },
            {
                "provider": "instagram",
                "label": "Instagram",
                "ready": False,
                "note": "Coming next; posts can go to Instagram through a webhook today",
            },
            {"provider": "linkedin", "label": "LinkedIn", "ready": False, "note": "Coming next"},
            {"provider": "x", "label": "X (Twitter)", "ready": False, "note": "Coming next"},
            {"provider": "tiktok", "label": "TikTok", "ready": False, "note": "Coming next"},
        ],
    }


class WebhookIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=200)
    url: str = Field(min_length=10, max_length=500)


@router.post("/webhook", status_code=201)
def add_webhook(
    body: WebhookIn,
    tenant=Depends(require_permission("integrations.manage")),
    db: Session = Depends(get_db),
):
    try:
        url = publishers.check_public_https_url(body.url)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    secret = "whsec_" + secrets.token_urlsafe(32)
    a = ConnectedAccount(
        id=uuid.uuid4(),
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        provider="webhook",
        name=body.name.strip(),
        config={"url": url},
        status="active",
        created_by_user_id=tenant.user.id,
    )
    a.secret_encrypted = encrypt(secret, key_context(a.id))
    db.add(a)
    db.flush()
    _audit(db, tenant, "integration.connected", a.id, {"provider": "webhook"})
    out = _out(a).model_dump(mode="json") | {"signing_secret": secret}  # shown once
    db.commit()
    return out


class MonidIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    api_key: SecretStr = Field(min_length=10, max_length=300)  # never echoed in errors


def monid_account(db: Session, workspace_id: uuid.UUID) -> ConnectedAccount | None:
    return db.scalar(
        select(ConnectedAccount).where(
            ConnectedAccount.workspace_id == workspace_id, ConnectedAccount.provider == "monid"
        )
    )


@router.put("/monid", response_model=AccountOut)
def connect_monid(
    body: MonidIn,
    tenant=Depends(require_permission("integrations.manage")),
    db: Session = Depends(get_db),
):
    """Save (or replace) this workspace's own Monid key after Monid accepts it."""
    try:
        key = monid.check_key_format(body.api_key.get_secret_value())
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    try:
        monid.verify_key(key)
    except monid.MonidError as exc:
        raise HTTPException(400, str(exc)) from None
    a = monid_account(db, tenant.workspace.id)
    replaced = a is not None
    if a is None:
        a = ConnectedAccount(
            id=uuid.uuid4(),
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            provider="monid",
            name="Monid",
            created_by_user_id=tenant.user.id,
        )
        db.add(a)
    a.config = {"key_last4": key[-4:]}
    a.secret_encrypted = encrypt(key, key_context(a.id))
    a.status, a.last_error = "active", None
    db.flush()
    _audit(db, tenant, "integration.connected", a.id, {"provider": "monid", "replaced": replaced})
    out = _out(a)
    db.commit()
    return out


class AccountUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["active", "disabled"]


@router.patch("/{account_id}", response_model=AccountOut)
def update_account(
    account_id: uuid.UUID,
    body: AccountUpdate,
    tenant=Depends(require_permission("integrations.manage")),
    db: Session = Depends(get_db),
):
    a = _account(db, tenant, account_id)
    a.status = body.status
    if body.status == "active":
        a.last_error = None
    db.flush()
    _audit(db, tenant, "integration.updated", a.id, {"status": a.status})
    out = _out(a)
    db.commit()
    return out


@router.delete("/{account_id}", status_code=204)
def remove_account(
    account_id: uuid.UUID,
    tenant=Depends(require_permission("integrations.manage")),
    db: Session = Depends(get_db),
):
    a = _account(db, tenant, account_id)
    _audit(db, tenant, "integration.removed", a.id, {"provider": a.provider})
    db.delete(a)  # content keeps existing; its auto-publish target is cleared
    db.commit()
    from fastapi import Response

    return Response(status_code=204)


@router.post("/{account_id}/test")
def test_account(
    account_id: uuid.UUID,
    tenant=Depends(require_permission("integrations.manage")),
    db: Session = Depends(get_db),
):
    """Send a harmless test event (webhook) or check the token / key (Facebook, Monid)."""
    from app.modules.integrations.tasks import secret_of

    a = _account(db, tenant, account_id)
    try:
        if a.provider == "webhook":
            publishers.send_webhook(
                a.config["url"],
                secret_of(a),
                {
                    "event": "test",
                    "workspace": tenant.workspace.name,
                    "sent_at": datetime.now().astimezone().isoformat(),
                },
            )
        elif a.provider == "monid":
            try:
                monid.verify_key(secret_of(a))
            except monid.MonidError as exc:
                raise publishers.PublishError(str(exc), retryable=False) from None
        else:
            publishers._graph(
                "GET",
                a.config["page_id"],
                params={"fields": "id,name"},
                headers={"Authorization": f"Bearer {secret_of(a)}"},
            )
        a.status, a.last_error = "active", None
        ok, message = True, "It works."
    except publishers.PublishError as exc:
        a.status, a.last_error = "error", str(exc)[:300]
        ok, message = False, str(exc)
    db.commit()
    return {"ok": ok, "message": message}


@router.get("/attempts")
def attempts(
    content: uuid.UUID | None = None,
    limit: int = Query(50, ge=1, le=200),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    q = select(PublishAttempt).where(PublishAttempt.workspace_id == tenant.workspace.id)
    if content:
        q = q.where(PublishAttempt.content_item_id == content)
    rows = db.scalars(q.order_by(PublishAttempt.created_at.desc()).limit(limit))
    return [
        {
            "content_item_id": r.content_item_id,
            "account_id": r.account_id,
            "status": r.status,
            "external_id": r.external_id,
            "error": r.error,
            "created_at": r.created_at,
        }
        for r in rows
    ]


# --- Facebook Page connection (OAuth) --------------------------------------------------------


def _sign_state(data: dict) -> str:
    raw = base64.urlsafe_b64encode(json.dumps(data, separators=(",", ":")).encode()).decode()
    mac = hmac.new(get_settings().secret_key.encode(), raw.encode(), hashlib.sha256)
    return raw + "." + mac.hexdigest()[:32]


def _read_state(state: str) -> dict:
    raw, _, mac = state.partition(".")
    good = hmac.new(get_settings().secret_key.encode(), raw.encode(), hashlib.sha256).hexdigest()[
        :32
    ]
    if not mac or not hmac.compare_digest(mac, good):
        raise HTTPException(400, "This link is not valid. Start again.")
    data = json.loads(base64.urlsafe_b64decode(raw.encode()))
    if data.get("exp", 0) < time.time():
        raise HTTPException(400, "This link has expired. Start again.")
    return data


def _redirect_uri() -> str:
    return get_settings().api_public_url.rstrip("/") + "/api/integrations/facebook/callback"


@router.post("/facebook/start")
def facebook_start(tenant=Depends(require_permission("integrations.manage"))):
    if not publishers.meta_ready():
        raise HTTPException(503, "Facebook is not set up yet (the platform needs Meta app keys).")
    state = _sign_state(
        {
            "o": str(tenant.organization.id),
            "w": str(tenant.workspace.id),
            "u": str(tenant.user.id),
            "exp": int(time.time()) + 600,
            "n": secrets.token_hex(8),
        }
    )
    s = get_settings()
    from urllib.parse import urlencode

    url = f"https://www.facebook.com/{s.meta_graph_version}/dialog/oauth?" + urlencode(
        {
            "client_id": s.meta_app_id,
            "redirect_uri": _redirect_uri(),
            "state": state,
            "scope": "pages_show_list,pages_manage_posts,pages_read_engagement",
            "response_type": "code",
        }
    )
    return {"url": url}


@router.get("/facebook/callback")
def facebook_callback(
    code: str | None = Query(None, max_length=2000),
    state: str = Query(..., max_length=2000),
    error: str | None = Query(None, max_length=200),
    tenant=Depends(require_permission("integrations.manage")),
    db: Session = Depends(get_db),
):
    base = get_settings().app_base_url.rstrip("/") + "/integrations"
    data = _read_state(state)
    if (data["o"], data["w"], data["u"]) != (
        str(tenant.organization.id),
        str(tenant.workspace.id),
        str(tenant.user.id),
    ):
        raise HTTPException(400, "Please finish connecting in the same account and workspace.")
    if error or not code:
        return RedirectResponse(base + "?facebook=cancelled", status_code=303)
    try:
        user_token = publishers.facebook_exchange_code(code, _redirect_uri())
        pages = publishers.facebook_pages(user_token)
    except publishers.PublishError:
        return RedirectResponse(base + "?facebook=failed", status_code=303)
    existing = {
        a.config.get("page_id"): a
        for a in db.scalars(
            select(ConnectedAccount).where(
                ConnectedAccount.workspace_id == tenant.workspace.id,
                ConnectedAccount.provider == "facebook_page",
            )
        )
    }
    for p in pages[:20]:
        a = existing.get(p["id"])
        if a is None:
            a = ConnectedAccount(
                id=uuid.uuid4(),
                organization_id=tenant.organization.id,
                workspace_id=tenant.workspace.id,
                provider="facebook_page",
                name=str(p.get("name", "Facebook Page"))[:200],
                config={"page_id": str(p["id"])},
                created_by_user_id=tenant.user.id,
            )
            db.add(a)
        a.secret_encrypted = encrypt(p["access_token"], key_context(a.id))
        a.status, a.last_error = "active", None
    db.flush()
    _audit(
        db,
        tenant,
        "integration.connected",
        tenant.workspace.id,
        {"provider": "facebook_page", "pages": len(pages)},
    )
    db.commit()
    return RedirectResponse(f"{base}?facebook=connected&pages={len(pages)}", status_code=303)
