"""Email & SMS, stage 4: the campaign builder.

    draft --submit--> in_review --approve--> approved   (stage 5: --send/schedule--> ...)
                         \\--request changes--> changes_requested --submit--> in_review

- People who can approve (owners, admins) may approve straight from a draft.
- Changing the message, subject or audience after review starts review again: what is
  sent is always exactly what was approved.
- A campaign cannot be submitted while it has mistakes (unknown fields, no subject, an
  audience nobody can be reached in).
"""

from __future__ import annotations

import re
import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.audit.service import record_event
from app.modules.crm.models import Lead
from app.modules.messaging import contacts, engine, merge, senders, sms
from app.modules.messaging.accounts import SMS_TEST_SENDS_PER_HOUR, _limit_tests, _secret
from app.modules.messaging.accounts import _get as _account
from app.modules.messaging.models import CHANNELS, Audience, MessageCampaign, MessageDelivery

router = APIRouter(prefix="/api/messaging", tags=["messaging"])

EDITABLE = ("draft", "changes_requested", "in_review", "approved")
DELETABLE = ("draft", "changes_requested", "in_review", "approved", "cancelled", "failed")
SAMPLES = 3
MAX_EMAIL_BODY = 10_000
MAX_SMS_BODY = 1_000
PREVIEW_UNSUBSCRIBE = "(your unsubscribe link is added when it is sent)"
STATUS_LABEL = {
    "draft": "Draft",
    "in_review": "Waiting for approval",
    "changes_requested": "Changes requested",
    "approved": "Approved",
}

Channel = Literal[CHANNELS]  # type: ignore[valid-type]


def _clean(v: str) -> str:
    if any(ord(c) < 32 and c not in "\n\t\r" for c in v):
        raise ValueError("contains characters that are not allowed")
    return v.replace("\r\n", "\n").strip()


def _one_line(v: str) -> str:
    if any(ord(c) < 32 for c in v):
        raise ValueError("must be on one line")
    return v.strip()


def Text(max_length: int, min_length: int = 0):  # noqa: N802
    return Annotated[
        str, Field(min_length=min_length, max_length=max_length), AfterValidator(_clean)
    ]


def Line(max_length: int, min_length: int = 0):  # noqa: N802
    return Annotated[
        str, Field(min_length=min_length, max_length=max_length), AfterValidator(_one_line)
    ]


class Draft(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channel: Channel = "email"
    audience_id: uuid.UUID | None = None
    subject: Line(200) = ""
    body: Text(MAX_EMAIL_BODY) = ""
    sms_opt_out: bool = True


class CampaignIn(Draft):
    name: Line(100, 1)


class CampaignPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Line(100, 1) | None = None
    channel: Channel | None = None
    audience_id: uuid.UUID | None = None
    subject: Line(200) | None = None
    body: Text(MAX_EMAIL_BODY) | None = None
    sms_opt_out: bool | None = None


class ActionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["submit", "approve", "request_changes"]
    note: Line(500) = ""


class TestSendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    to: Line(40) | None = None  # SMS only; a test email always goes to you


# --- Helpers -----------------------------------------------------------------------------------


def business_name(tenant: TenantContext) -> str:
    # Agencies send for a client (the workspace); a business sends as itself.
    if tenant.organization.kind == "agency":
        return tenant.workspace.name
    return tenant.organization.name


def _audience(db: Session, tenant: TenantContext, audience_id) -> Audience | None:
    if audience_id is None:
        return None
    a = db.get(Audience, audience_id)
    if a is None or a.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "Audience not found")
    return a


def _campaign(db: Session, tenant: TenantContext, campaign_id: uuid.UUID) -> MessageCampaign:
    c = db.get(MessageCampaign, campaign_id)
    if c is None or c.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "Campaign not found")
    return c


def _audit(db, tenant, action, c: MessageCampaign, details=None):
    record_event(
        db,
        action=action,
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="message_campaign",
        target_id=str(c.id),
        details={"channel": c.channel, "status": c.status} | (details or {}),
    )


def _log(c: MessageCampaign, tenant: TenantContext, action: str, note: str = "") -> None:
    entry = {
        "action": action,
        "by": tenant.user.full_name,
        "at": datetime.now(UTC).isoformat(),
        "note": note,
    }
    c.history = (list(c.history or []) + [entry])[-50:]


def render(
    channel: str,
    subject: str,
    body: str,
    sms_opt_out: bool,
    values: dict[str, str],
    business: str,
    unsubscribe_url: str = PREVIEW_UNSUBSCRIBE,
) -> dict:
    """What one person receives."""
    text = merge.render(body, values).strip()
    if channel == "sms":
        if sms_opt_out and "stop" not in text.lower():
            text = f"{text} {merge.SMS_OPT_OUT}".strip()
        return {"text": text, "segments": sms.segments(text).__dict__}
    footer = merge.email_footer(business, unsubscribe_url)
    return {
        "subject": merge.render(subject, values).strip(),
        "text": f"{text}\n\n--\n{footer}",
        "html": merge.email_html(text, footer),
    }


def _samples(db: Session, tenant: TenantContext, d: Draft, audience: Audience | None):
    """Real people from the audience (up to 3), and how many can be reached."""
    if audience is None:
        return [], None
    people, count = contacts.recipients(
        db, tenant.workspace.id, contacts.Filters.from_dict(audience.filters), d.channel
    )
    leads = {
        lead.id: lead
        for lead in db.scalars(
            select(Lead).where(Lead.id.in_([p.lead_id for p in people[:SAMPLES]]))
        )
    }
    return [(p, leads[p.lead_id]) for p in people[:SAMPLES] if p.lead_id in leads], count


def check(db: Session, tenant: TenantContext, d: Draft) -> dict:
    """Mistakes that block sending, notes worth knowing, and what 3 real people will get."""
    audience = _audience(db, tenant, d.audience_id)
    issues: list[str] = []
    notes: list[str] = []
    if d.channel == "email" and not d.subject.strip():
        issues.append("Add a subject line.")
    if not d.body.strip():
        issues.append("Write the message.")
    if d.channel == "sms" and len(d.body) > MAX_SMS_BODY:
        issues.append(f"An SMS can be at most {MAX_SMS_BODY} characters.")
    for p in merge.problems(d.subject) + merge.problems(d.body):
        issues.append(p)
    samples, count = _samples(db, tenant, d, audience)
    if audience is None:
        issues.append("Choose who should get it (an audience).")
    elif count is not None and count.eligible == 0:
        issues.append(
            "Nobody in this audience can get it yet (they need to have agreed to messages "
            f"and have {'an email address' if d.channel == 'email' else 'a phone number'})."
        )
    if _account(db, tenant.workspace.id, d.channel, "primary") is None:
        notes.append(
            f"Add your {'email' if d.channel == 'email' else 'SMS'} sending account before "
            "it can be sent (Sending accounts tab)."
        )
    business = business_name(tenant)
    if samples:
        rendered = [
            {"name": p.name, "address": p.address}
            | render(
                d.channel,
                d.subject,
                d.body,
                d.sms_opt_out,
                merge.values_for(lead, business),
                business,
            )
            for p, lead in samples
        ]
    else:  # nobody to show yet: an example person
        example = merge.values_for(
            SimpleNamespace(name="Ada Obi", company="Ada Foods", email="", phone=""),
            business,
        )
        rendered = [
            {"name": "Ada Obi (example)", "address": ""}
            | render(d.channel, d.subject, d.body, d.sms_opt_out, example, business)
        ]
    if d.channel == "sms":
        worst = max(r["segments"]["segments"] for r in rendered)
        if worst > 3:
            notes.append(
                f"This SMS uses {worst} parts per person, so it costs {worst}× a normal SMS."
            )
        uni = sorted({c for r in rendered for c in r["segments"]["unicode_characters"]})
        if uni:
            notes.append(
                "These characters make each SMS part shorter (70 instead of 160 letters): "
                + " ".join(uni)
            )
        if not d.sms_opt_out and "stop" not in d.body.lower():
            notes.append("Marketing SMS should tell people how to stop (e.g. Reply STOP).")
    if d.channel == "email" and re.search(r"https?://", d.body) is None:
        notes.append("Tip: add a link (your website, menu or WhatsApp) so people can act.")
    return {
        "issues": list(dict.fromkeys(issues)),
        "notes": notes,
        "reach": count.__dict__ if count else None,
        "samples": rendered,
    }


def _draft_of(c: MessageCampaign) -> Draft:
    return Draft(
        channel=c.channel,
        audience_id=c.audience_id,
        subject=c.subject,
        body=c.body,
        sms_opt_out=c.sms_opt_out,
    )


def report(db: Session, c: MessageCampaign) -> dict:
    """What happened when it was sent (numbers only; addresses stay on the campaign page)."""
    by_status = dict(
        db.execute(
            select(MessageDelivery.status, func.count())
            .where(MessageDelivery.campaign_id == c.id)
            .group_by(MessageDelivery.status)
        ).all()
    )
    events = db.execute(
        select(
            func.count(MessageDelivery.opened_at),
            func.count(MessageDelivery.clicked_at),
            func.count(MessageDelivery.unsubscribed_at),
            func.count().filter(MessageDelivery.via == "backup"),
            func.count().filter(
                MessageDelivery.status == "queued", MessageDelivery.next_attempt_at.is_not(None)
            ),
        ).where(MessageDelivery.campaign_id == c.id)
    ).one()
    total = sum(by_status.values())
    reached = by_status.get("sent", 0) + by_status.get("delivered", 0)
    return {
        "total": total,
        "queued": by_status.get("queued", 0),
        "sent": reached,
        "delivered": by_status.get("delivered", 0),
        "failed": by_status.get("failed", 0),
        "skipped": by_status.get("skipped", 0),
        "opened": events[0],
        "clicked": events[1],
        "unsubscribed": events[2],
        "via_backup": events[3],
        "retrying": events[4],
    }


def _out(c: MessageCampaign, audience_name: str | None = None) -> dict:
    return {
        "id": str(c.id),
        "name": c.name,
        "channel": c.channel,
        "audience_id": str(c.audience_id) if c.audience_id else None,
        "audience_name": audience_name,
        "subject": c.subject,
        "body": c.body,
        "sms_opt_out": c.sms_opt_out,
        "status": c.status,
        "review_note": c.review_note,
        "history": list(reversed(c.history or [])),
        "approved_at": c.approved_at.isoformat() if c.approved_at else None,
        "scheduled_at": c.scheduled_at.isoformat() if c.scheduled_at else None,
        "started_at": c.started_at.isoformat() if c.started_at else None,
        "finished_at": c.finished_at.isoformat() if c.finished_at else None,
        "send_note": c.send_note or "",
        "created_at": c.created_at.isoformat(),
        "updated_at": c.updated_at.isoformat(),
    }


def _audience_name(db: Session, c: MessageCampaign) -> str | None:
    a = db.get(Audience, c.audience_id) if c.audience_id else None
    return a.name if a else None


# --- Endpoints ---------------------------------------------------------------------------------


@router.post("/campaigns/preview")
def preview(
    body: Draft, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    """Check and preview an unsaved message."""
    return check(db, tenant, body)


@router.get("/campaigns")
def list_campaigns(
    status: str | None = Query(None, max_length=20),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    stmt = select(MessageCampaign).where(MessageCampaign.workspace_id == tenant.workspace.id)
    if status:
        stmt = stmt.where(MessageCampaign.status == status)
    rows = list(db.scalars(stmt.order_by(MessageCampaign.updated_at.desc()).limit(200)))
    names = dict(
        db.execute(
            select(Audience.id, Audience.name).where(
                Audience.id.in_([c.audience_id for c in rows if c.audience_id])
            )
        ).all()
    )
    return [_out(c, names.get(c.audience_id)) for c in rows]


@router.post("/campaigns", status_code=201)
def create_campaign(
    body: CampaignIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    _audience(db, tenant, body.audience_id)
    if body.channel == "sms" and len(body.body) > MAX_SMS_BODY:
        raise HTTPException(422, f"An SMS can be at most {MAX_SMS_BODY} characters")
    c = MessageCampaign(
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        name=body.name,
        channel=body.channel,
        audience_id=body.audience_id,
        subject=body.subject if body.channel == "email" else "",
        body=body.body,
        sms_opt_out=body.sms_opt_out,
        status="draft",
        review_note="",
        history=[],
        created_by_user_id=tenant.user.id,
    )
    _log(c, tenant, "created")
    db.add(c)
    db.flush()
    _audit(db, tenant, "message_campaign.created", c)
    out = _out(c, _audience_name(db, c))
    db.commit()
    return out


@router.get("/campaigns/{campaign_id}")
def get_campaign(
    campaign_id: uuid.UUID,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    c = _campaign(db, tenant, campaign_id)
    out = _out(c, _audience_name(db, c)) | {"check": check(db, tenant, _draft_of(c))}
    if c.status in ("scheduled", "sending", "sent", "cancelled", "failed"):
        out["report"] = report(db, c)
    return out


@router.patch("/campaigns/{campaign_id}")
def update_campaign(
    campaign_id: uuid.UUID,
    body: CampaignPatch,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    c = _campaign(db, tenant, campaign_id)
    if c.status not in EDITABLE:
        raise HTTPException(409, "This campaign can no longer be changed")
    fields = body.model_dump(exclude_unset=True)
    if "audience_id" in fields:
        _audience(db, tenant, fields["audience_id"])
    channel = fields.get("channel", c.channel)
    if channel == "sms" and len(fields.get("body", c.body)) > MAX_SMS_BODY:
        raise HTTPException(422, f"An SMS can be at most {MAX_SMS_BODY} characters")
    changed = {k for k, v in fields.items() if getattr(c, k) != v}
    for k in changed:
        setattr(c, k, fields[k])
    if c.channel == "sms":
        c.subject = ""
    # What goes out must be exactly what was approved: changing it starts review again.
    if changed - {"name"} and c.status in ("in_review", "approved"):
        c.status = "draft"
        c.approved_at, c.approved_by_user_id = None, None
        _log(c, tenant, "edited_after_review")
    db.flush()
    if changed:
        _audit(db, tenant, "message_campaign.updated", c, {"fields": sorted(changed)})
    out = _out(c, _audience_name(db, c))
    db.commit()
    return out


@router.delete("/campaigns/{campaign_id}", status_code=204)
def delete_campaign(
    campaign_id: uuid.UUID,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    c = _campaign(db, tenant, campaign_id)
    if c.status not in DELETABLE:
        raise HTTPException(409, "A campaign that is sending or sent cannot be deleted")
    _audit(db, tenant, "message_campaign.deleted", c)
    db.delete(c)
    db.commit()


@router.post("/campaigns/{campaign_id}/action")
def campaign_action(
    campaign_id: uuid.UUID,
    body: ActionIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    c = _campaign(db, tenant, campaign_id)
    can_approve = "content.approve" in tenant.permissions
    if body.action in ("approve", "request_changes") and not can_approve:
        raise HTTPException(403, "Only people who can approve content can do this")

    if body.action in ("submit", "approve"):
        allowed = (
            ("draft", "changes_requested")
            if body.action == "submit"
            else (
                "draft",
                "changes_requested",
                "in_review",
            )
        )
        if c.status not in allowed:
            raise HTTPException(
                409, f"It is already {STATUS_LABEL.get(c.status, c.status).lower()}"
            )
        issues = check(db, tenant, _draft_of(c))["issues"]
        if issues:
            raise HTTPException(422, "Fix these first: " + " ".join(issues))
        if body.action == "submit":
            c.status = "in_review"
        else:
            c.status = "approved"
            c.approved_at = datetime.now(UTC)
            c.approved_by_user_id = tenant.user.id
        c.review_note = ""
    else:  # request_changes
        if c.status != "in_review":
            raise HTTPException(409, "Only a campaign waiting for approval can be sent back")
        if not body.note:
            raise HTTPException(422, "Say what should change")
        c.status = "changes_requested"
        c.review_note = body.note
    _log(c, tenant, body.action, body.note)
    db.flush()
    _audit(db, tenant, f"message_campaign.{body.action}", c)
    out = _out(c, _audience_name(db, c))
    db.commit()
    return out


@router.post("/campaigns/{campaign_id}/test-send")
def test_send(
    campaign_id: uuid.UUID,
    body: TestSendIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    """Send this campaign once, as the first person in the audience would get it, to yourself."""
    c = _campaign(db, tenant, campaign_id)
    account = _account(db, tenant.workspace.id, c.channel, "primary")
    if account is None:
        raise HTTPException(409, "Add your sending account first (Sending accounts tab)")
    result = check(db, tenant, _draft_of(c))
    blocking = [i for i in result["issues"] if not i.startswith(("Choose who", "Nobody in"))]
    if blocking:
        raise HTTPException(422, "Fix these first: " + " ".join(blocking))
    sample = result["samples"][0]
    if c.channel == "sms":
        to = contacts.normalize_phone(body.to or "")
        if not to:
            raise HTTPException(422, "Enter your phone number for the test SMS")
    else:
        to = tenant.user.email
    _limit_tests(tenant)
    if c.channel == "sms":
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
    try:
        if c.channel == "sms":
            sms.send_sms(account.provider, account.config, _secret(account), to, sample["text"])
        else:
            senders.send_email(
                account.provider,
                account.config,
                _secret(account),
                senders.OutEmail(
                    to=to,
                    subject=f"[Test] {sample['subject']}",
                    text=sample["text"],
                    html=sample["html"],
                ),
            )
    except senders.SendError as exc:
        return {"ok": False, "message": str(exc)}
    _log(c, tenant, "test_sent")
    _audit(db, tenant, "message_campaign.test_sent", c)
    db.commit()
    who = sample["name"]
    return {
        "ok": True,
        "message": f"Test sent to {to}, filled in as {who} would see it.",
    }


# --- Sending (stage 5) -------------------------------------------------------------------------

MAX_SCHEDULE_AHEAD = timedelta(days=60)


class SendIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    at: datetime | None = None  # empty = send now


@router.post("/campaigns/{campaign_id}/send")
def send_campaign(
    campaign_id: uuid.UUID,
    body: SendIn,
    tenant=Depends(require_permission("content.approve")),
    db: Session = Depends(get_db),
):
    """Send an approved campaign now, or schedule it."""
    c = _campaign(db, tenant, campaign_id)
    if c.status != "approved":
        raise HTTPException(409, "Only an approved campaign can be sent")
    issues = check(db, tenant, _draft_of(c))["issues"]
    if issues:
        raise HTTPException(422, "Fix these first: " + " ".join(issues))
    if _account(db, tenant.workspace.id, c.channel, "primary") is None:
        raise HTTPException(409, "Add your sending account first (Sending accounts tab)")
    now = datetime.now(UTC)
    at = body.at
    if at is not None:
        if at.tzinfo is None:
            raise HTTPException(422, "Give the time with its time zone")
        if at <= now + timedelta(minutes=1):
            at = None  # in the past or right now: send now
        elif at > now + MAX_SCHEDULE_AHEAD:
            raise HTTPException(422, "You can schedule up to 60 days ahead")
    c.status = "scheduled"
    c.scheduled_at = at or now
    c.send_note = ""
    engine.queue_job(db, c, tenant.user.id, at)
    _log(c, tenant, "scheduled" if at else "send_now", at.isoformat() if at else "")
    db.flush()
    _audit(db, tenant, "message_campaign.send", c, {"scheduled": bool(at)})
    out = _out(c, _audience_name(db, c))
    db.commit()
    return out


@router.post("/campaigns/{campaign_id}/cancel")
def cancel_campaign(
    campaign_id: uuid.UUID,
    tenant=Depends(require_permission("content.approve")),
    db: Session = Depends(get_db),
):
    c = _campaign(db, tenant, campaign_id)
    if c.status not in ("scheduled", "sending"):
        raise HTTPException(409, "Only a scheduled or sending campaign can be stopped")
    if c.status == "scheduled" and c.started_at is None:
        # Nothing sent yet: back to approved, so it can be changed or sent another time.
        c.status, c.batch_job_id, c.scheduled_at, c.send_note = "approved", None, None, ""
        _log(c, tenant, "unscheduled")
        db.flush()
        _audit(db, tenant, "message_campaign.unscheduled", c)
        out = _out(c, _audience_name(db, c))
        db.commit()
        return out
    skipped = engine.cancel(db, c)
    _log(c, tenant, "cancelled", f"{skipped} not sent")
    db.flush()
    _audit(db, tenant, "message_campaign.cancelled", c, {"not_sent": skipped})
    out = _out(c, _audience_name(db, c)) | {"report": report(db, c)}
    db.commit()
    return out


DELIVERY_FILTERS = ("failed", "skipped", "queued", "sent", "opened", "clicked", "unsubscribed")


@router.get("/campaigns/{campaign_id}/deliveries")
def list_deliveries(
    campaign_id: uuid.UUID,
    show: Literal[DELIVERY_FILTERS] = "failed",  # type: ignore[valid-type]
    limit: int = Query(50, ge=1, le=200),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    c = _campaign(db, tenant, campaign_id)
    stmt = select(MessageDelivery).where(MessageDelivery.campaign_id == c.id)
    if show in ("opened", "clicked", "unsubscribed"):
        stmt = stmt.where(getattr(MessageDelivery, f"{show}_at").is_not(None))
    elif show == "sent":
        stmt = stmt.where(MessageDelivery.status.in_(("sent", "delivered")))
    else:
        stmt = stmt.where(MessageDelivery.status == show)
    rows = db.scalars(stmt.order_by(MessageDelivery.created_at).limit(limit))
    return [
        {
            "name": d.name,
            "address": d.address,
            "status": d.status,
            "error": d.error,
            "attempts": d.attempts,
            "via": d.via,
            "sent_at": d.sent_at.isoformat() if d.sent_at else None,
            "lead_id": str(d.lead_id) if d.lead_id else None,
        }
        for d in rows
    ]
