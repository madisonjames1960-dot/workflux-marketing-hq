"""The sending engine: sends an approved campaign in small batches, in the background.

How it works
- "Send now" or "Schedule" queues a background job (the same queue the AI team uses).
- When it starts, the people to send to are fixed (a snapshot of the audience).
- Each batch sends as many messages as the account's hourly and daily limits allow, then
  queues the next batch. Only the newest batch job of a campaign may send (no doubles).
- Right before each message, the person is checked again: still agreed to messages, not on
  the do-not-contact list, address unchanged. Anyone who no longer qualifies is skipped.
- If the main account fails, the backup account takes over. Temporary problems are retried
  later (up to 4 tries); bad addresses are not retried and email addresses that bounce are
  put on the do-not-contact list.
- Each sent message is saved straight away, so a crash can never send it twice.
"""

from __future__ import annotations

import logging
import time
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.ai import jobs
from app.ai.context import Scope
from app.ai.jobs import JobInputError, handler
from app.modules.crm.models import Lead
from app.modules.messaging import contacts, merge, senders, sms, tracking
from app.modules.messaging.accounts import _get as get_account
from app.modules.messaging.accounts import _secret
from app.modules.messaging.models import (
    Audience,
    MessageCampaign,
    MessageDelivery,
    SendingAccount,
    Suppression,
)

log = logging.getLogger(__name__)

KIND = "campaign_send"
BATCH = 50
BATCH_SECONDS = 90  # a batch stops after this long; the next one carries on
GAP = timedelta(seconds=30)  # pause between batches (tests set this to zero)
LIMIT_WAIT = timedelta(minutes=10)  # check again this soon when a limit is reached
ACCOUNT_WAIT = timedelta(minutes=30)  # when the sending account itself is failing
RETRY_AFTER = (timedelta(minutes=5), timedelta(minutes=30), timedelta(hours=2))
MAX_ATTEMPTS = 4


def _now() -> datetime:
    return datetime.now(UTC)


def _business(scope: Scope) -> str:
    if scope.organization.kind == "agency":
        return scope.workspace.name
    return scope.organization.name


def queue_job(db: Session, c: MessageCampaign, user_id, run_after: datetime | None) -> None:
    job = jobs.enqueue(
        db,
        organization_id=c.organization_id,
        workspace_id=c.workspace_id,
        user_id=user_id,
        kind=KIND,
        payload={"campaign_id": str(c.id)},
        run_after=run_after,
    )
    c.batch_job_id = job.id


# --- Limits ------------------------------------------------------------------------------------


def capacity(db: Session, account: SendingAccount) -> tuple[int, str]:
    """How many more messages this account may send right now, and why not if zero."""
    now = _now()

    def sent_since(t: datetime) -> int:
        return db.scalar(
            select(func.count())
            .select_from(MessageDelivery)
            .where(
                MessageDelivery.workspace_id == account.workspace_id,
                MessageDelivery.channel == account.channel,
                MessageDelivery.via == account.role,
                MessageDelivery.sent_at > t,
            )
        )

    hour_left = account.hourly_limit - sent_since(now - timedelta(hours=1))
    day_left = account.daily_limit - sent_since(now - timedelta(days=1))
    if day_left <= 0:
        return 0, f"Daily limit reached ({account.daily_limit} a day). It continues tomorrow."
    if hour_left <= 0:
        return 0, (
            f"Hourly limit reached ({account.hourly_limit} an hour). It continues automatically."
        )
    return min(hour_left, day_left), ""


# --- Starting ----------------------------------------------------------------------------------


def _snapshot(db: Session, c: MessageCampaign) -> int:
    """Fix who gets the campaign, at the moment sending starts."""
    audience = db.get(Audience, c.audience_id) if c.audience_id else None
    if audience is None:
        raise JobInputError("The audience was deleted")
    people, _ = contacts.recipients(
        db, c.workspace_id, contacts.Filters.from_dict(audience.filters), c.channel
    )
    for p in people:
        db.add(
            MessageDelivery(
                organization_id=c.organization_id,
                workspace_id=c.workspace_id,
                campaign_id=c.id,
                lead_id=p.lead_id,
                channel=c.channel,
                name=p.name[:200],
                address=p.address,
                status="queued",
                attempts=0,
            )
        )
    c.status, c.started_at = "sending", _now()
    db.flush()
    return len(people)


# --- One message -------------------------------------------------------------------------------


def _skip_reason(db: Session, d: MessageDelivery) -> str | None:
    lead = db.get(Lead, d.lead_id) if d.lead_id else None
    if lead is None:
        return "The lead was deleted"
    if not lead.marketing_consent:
        return "No longer agreed to messages"
    current = contacts.normalize(d.channel, lead.email if d.channel == "email" else lead.phone)
    if current != d.address:
        return "Their address changed"
    blocked = db.scalar(
        select(Suppression.id).where(
            Suppression.workspace_id == d.workspace_id,
            Suppression.channel == d.channel,
            Suppression.value == d.address,
        )
    )
    return "On the do-not-contact list" if blocked else None


def _build(c: MessageCampaign, d: MessageDelivery, lead: Lead, business: str) -> dict:
    token = tracking.make("delivery", d.organization_id, d.id)
    values = merge.values_for(lead, business)
    text = merge.render(c.body, values).strip()
    if c.channel == "sms":
        if c.sms_opt_out and "stop" not in text.lower():
            text = f"{text} {merge.SMS_OPT_OUT}".strip()
        return {
            "text": text,
            "status_callback": f"{tracking.base_url()}/api/public/sms/status/{token}",
        }
    unsub = tracking.unsubscribe_page(token)
    footer = merge.email_footer(business, unsub)
    html = merge.email_html(text, footer)
    html = tracking.with_pixel(tracking.track_links(html, token, keep={unsub}), token)
    return {
        "email": senders.OutEmail(
            to=d.address,
            subject=merge.render(c.subject, values).strip(),
            text=f"{text}\n\n--\n{footer}",
            html=html,
            headers={
                "List-Unsubscribe": f"<{tracking.unsubscribe_one_click(token)}>",
                "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
            },
        )
    }


def _send_with(account: SendingAccount, c: MessageCampaign, msg: dict, d: MessageDelivery) -> str:
    if c.channel == "sms":
        callback = msg["status_callback"] if account.provider == "twilio" else None
        return sms.send_sms(
            account.provider, account.config, _secret(account), d.address, msg["text"], callback
        )
    return senders.send_email(account.provider, account.config, _secret(account), msg["email"])


def _suppress(db: Session, d: MessageDelivery, reason: str) -> None:
    exists = db.scalar(
        select(Suppression.id).where(
            Suppression.workspace_id == d.workspace_id,
            Suppression.channel == d.channel,
            Suppression.value == d.address,
        )
    )
    if not exists:
        db.add(
            Suppression(
                organization_id=d.organization_id,
                workspace_id=d.workspace_id,
                channel=d.channel,
                value=d.address,
                reason=reason,
                note="Added automatically while sending a campaign",
            )
        )


# --- The batch job -----------------------------------------------------------------------------


@handler(KIND)
def campaign_send(db: Session, scope: Scope, payload: dict, user_id) -> dict:
    try:
        cid = uuid.UUID(str(payload["campaign_id"]))
    except (KeyError, ValueError):
        raise JobInputError("Bad campaign") from None
    c = db.get(MessageCampaign, cid, with_for_update=True)
    if c is None or c.workspace_id != scope.workspace.id:
        return {"result": "skipped", "reason": "campaign no longer exists"}
    if c.batch_job_id != scope.task_id:
        return {"result": "skipped", "reason": "a newer batch is in charge"}
    if c.status not in ("scheduled", "sending"):
        return {"result": "skipped", "reason": f"campaign is {c.status}"}

    if c.status == "scheduled":
        try:
            total = _snapshot(db, c)
        except JobInputError as exc:
            c.status, c.send_note, c.batch_job_id = "failed", str(exc), None
            c.finished_at = _now()
            return {"result": "failed", "reason": str(exc)}
        if total == 0:
            c.status, c.finished_at, c.batch_job_id = "sent", _now(), None
            c.send_note = "Nobody in the audience could be reached when sending started."
            return {"result": "sent", "sent": 0}

    primary = get_account(db, c.workspace_id, c.channel, "primary")
    backup = get_account(db, c.workspace_id, c.channel, "backup")
    if primary is None:
        c.send_note = "Add a sending account (Sending accounts tab). Sending waits until then."
        queue_job(db, c, user_id, _now() + ACCOUNT_WAIT)
        return {"result": "waiting", "reason": "no sending account"}

    use_backup = False
    room, why = capacity(db, primary)
    if room <= 0 and backup is not None:
        room, why = capacity(db, backup)
        use_backup = room > 0
    if room <= 0:
        c.send_note = why
        queue_job(db, c, user_id, _now() + LIMIT_WAIT)
        return {"result": "waiting", "reason": why}

    business = _business(scope)
    sent = failed = skipped = 0
    started = time.monotonic()
    account_problem: str | None = None
    batch = list(
        db.scalars(
            select(MessageDelivery)
            .where(
                MessageDelivery.campaign_id == c.id,
                MessageDelivery.status == "queued",
                (MessageDelivery.next_attempt_at.is_(None))
                | (MessageDelivery.next_attempt_at <= _now()),
            )
            .order_by(MessageDelivery.created_at, MessageDelivery.id)
            .limit(min(room, BATCH))
        )
    )
    campaign_id = c.id
    for d in batch:
        if time.monotonic() - started > BATCH_SECONDS:
            break
        reason = _skip_reason(db, d)
        if reason:
            d.status, d.error = "skipped", reason
            skipped += 1
            db.commit()
            continue
        lead = db.get(Lead, d.lead_id)
        msg = _build(c, d, lead, business)
        d.attempts += 1
        error: senders.SendError | None = None
        for role, account in (
            (("backup", backup),)
            if use_backup
            else (
                ("primary", primary),
                ("backup", backup),
            )
        ):
            if account is None:
                continue
            try:
                d.provider_message_id = _send_with(account, c, msg, d)[:200] or None
                d.status, d.via, d.sent_at, d.error = "sent", role, _now(), None
                error = None
                if role == "backup" and not use_backup:
                    use_backup = True
                    c.send_note = "The main account failed, so the backup account is sending."
                break
            except senders.SendError as exc:
                error = exc
                if exc.bad_recipient:
                    break  # another account would not help
        if error is None:
            sent += 1
        elif error.bad_recipient:
            d.status, d.error = "failed", str(error)[:300]
            failed += 1
            if error.opted_out:
                _suppress(db, d, "stop_reply")
            elif c.channel == "email":
                _suppress(db, d, "bounced")
        elif error.retryable and d.attempts < MAX_ATTEMPTS:
            d.next_attempt_at = _now() + RETRY_AFTER[min(d.attempts - 1, len(RETRY_AFTER) - 1)]
            d.error = str(error)[:300]
        elif not error.retryable:
            # The account itself is refusing (e.g. wrong password): pause instead of failing
            # everyone; the owner fixes the account and sending carries on.
            d.attempts -= 1
            d.error = str(error)[:300]
            account_problem = str(error)[:250]
        else:
            d.status, d.error = "failed", str(error)[:300]
            failed += 1
        db.commit()  # saved now: a crash later can never send this message again
        if account_problem:
            break

    # Reload after the commits (the lock was released; only this job may continue anyway).
    c = db.get(MessageCampaign, campaign_id)
    left = db.scalar(
        select(func.count())
        .select_from(MessageDelivery)
        .where(MessageDelivery.campaign_id == campaign_id, MessageDelivery.status == "queued")
    )
    if c.status != "sending":  # cancelled while we were sending
        return {"result": "stopped", "sent": sent}
    if account_problem:
        problem = account_problem.rstrip()
        if not problem.endswith((".", "!", "?")):
            problem += "."
        c.send_note = (
            f"Your sending account has a problem: {problem} Fix it in Sending "
            "accounts; sending tries again every 30 minutes."
        )
        queue_job(db, c, user_id, _now() + ACCOUNT_WAIT)
    elif left:
        next_due = db.scalar(
            select(func.min(MessageDelivery.next_attempt_at)).where(
                MessageDelivery.campaign_id == campaign_id,
                MessageDelivery.status == "queued",
            )
        )
        waiting_only = not db.scalar(
            select(func.count())
            .select_from(MessageDelivery)
            .where(
                MessageDelivery.campaign_id == campaign_id,
                MessageDelivery.status == "queued",
                MessageDelivery.next_attempt_at.is_(None),
            )
        )
        run_at = _now() + GAP
        if waiting_only and next_due and next_due > run_at:
            run_at = next_due
            c.send_note = "Some messages will be tried again shortly."
        elif not c.send_note.startswith("The main account failed"):
            c.send_note = ""
        queue_job(db, c, user_id, run_at)
    else:
        c.finished_at, c.batch_job_id = _now(), None
        delivered = db.scalar(
            select(func.count())
            .select_from(MessageDelivery)
            .where(
                MessageDelivery.campaign_id == campaign_id,
                MessageDelivery.status.in_(("sent", "delivered")),
            )
        )
        c.status = "sent" if delivered else "failed"
        if not delivered:
            c.send_note = "No message could be sent. See the reasons below."
    db.flush()
    return {"result": "batch", "sent": sent, "failed": failed, "skipped": skipped, "left": left}


def cancel(db: Session, c: MessageCampaign) -> int:
    """Stop a scheduled or sending campaign. Messages not yet sent are skipped."""
    c.status, c.batch_job_id, c.finished_at = "cancelled", None, _now()
    c.send_note = "Cancelled."
    result = db.execute(
        update(MessageDelivery)
        .where(MessageDelivery.campaign_id == c.id, MessageDelivery.status == "queued")
        .values(status="skipped", error="Cancelled")
    )
    return result.rowcount or 0
