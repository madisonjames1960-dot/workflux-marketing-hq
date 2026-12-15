"""Website Health Check: API, the weekly background check, reminders and the monthly report."""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime, time, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import jobs
from app.ai.context import Scope
from app.ai.jobs import handler
from app.ai.models import AIJob
from app.core import rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.audit.service import record_event
from app.modules.protection import health
from app.modules.protection.models import ProtectionSettings, WebsiteHealth

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/brand-protection/health", tags=["website-health"])

KIND = "website_health"
EVERY = timedelta(days=7)
REPORT_EVERY = timedelta(days=28)
MAX_DOMAINS = 3
CHECKS_PER_HOUR = 6
REMIND_AT = (7, 30, 60)  # days before expiry


def _domains(db: Session, workspace_id) -> list[str]:
    s = db.scalar(select(ProtectionSettings).where(ProtectionSettings.workspace_id == workspace_id))
    return list(s.domains or [])[:MAX_DOMAINS] if s else []


def _row(db: Session, org_id, ws_id, domain: str) -> WebsiteHealth:
    row = db.scalar(
        select(WebsiteHealth).where(
            WebsiteHealth.workspace_id == ws_id, WebsiteHealth.domain == domain
        )
    )
    if row is None:
        row = WebsiteHealth(
            organization_id=org_id, workspace_id=ws_id, domain=domain, items=[], alerts_sent=[]
        )
        db.add(row)
        db.flush()
    return row


def _queued(db: Session, ws_id) -> AIJob | None:
    return db.scalar(
        select(AIJob).where(
            AIJob.workspace_id == ws_id, AIJob.kind == KIND, AIJob.status == "queued"
        )
    )


def schedule(db: Session, org_id, ws_id, user_id, *, run_after: datetime | None, manual=False):
    jobs.enqueue(
        db,
        organization_id=org_id,
        workspace_id=ws_id,
        user_id=user_id,
        kind=KIND,
        payload={"manual": manual},
        employee="digital_supervisor",
        task_type="website_health",
        run_after=run_after,
    )


def ensure_weekly(db: Session, org_id, ws_id, user_id, first_run: datetime | None = None) -> None:
    """Keep one automatic check queued for the workspace."""
    if _queued(db, ws_id) is None:
        schedule(db, org_id, ws_id, user_id, run_after=first_run or datetime.now(UTC) + EVERY)


# --- Emails ------------------------------------------------------------------------------------


def _owners(db: Session, org_id) -> list[tuple[str, str]]:
    from app.modules.identity.models import User
    from app.modules.organizations.models import Membership, Role

    return list(
        db.execute(
            select(User.email, User.full_name)
            .join(Membership, Membership.user_id == User.id)
            .join(Role, Role.id == Membership.role_id)
            .where(Membership.organization_id == org_id, Role.key.in_(("owner", "admin")))
        ).all()
    )[:20]


def _send(db: Session, msg) -> None:
    from app.modules.email.models import EmailLog
    from app.modules.email.service import send_now

    entry = EmailLog(to_address=msg.to, template=msg.template)
    db.add(entry)
    try:
        entry.provider_id = send_now(msg)
        entry.status = "sent"
    except Exception as exc:  # best effort: a failed email must not stop the check
        entry.status, entry.error = "failed", str(exc)[:500]
    entry.attempts = 1


def _link() -> str:
    return get_settings().app_base_url.rstrip("/") + "/brand-protection?tab=health"


def remind(db: Session, scope: Scope, row: WebsiteHealth) -> list[str]:
    """Email owners at 60, 30 and 7 days before the domain or certificate expires (and once
    when it has expired). Each reminder is sent once."""
    from app.modules.email import templates

    sent = list(row.alerts_sent or [])
    new = []
    domain_date = row.domain_expires_at or row.manual_domain_expiry
    for kind, what, when in (
        ("domain", "domain name", domain_date),
        ("ssl", "security certificate (SSL)", row.ssl_expires_at),
    ):
        if when is None:
            continue
        days = health.days_left(when)
        step = 0 if days < 0 else next((t for t in REMIND_AT if days <= t), None)
        if step is None:
            continue
        key = f"{kind}:{when.date().isoformat()}:{step}"
        if key in sent:
            continue
        # Mark this step and the earlier (longer) ones as done, so nothing repeats.
        sent += [f"{kind}:{when.date().isoformat()}:{t}" for t in (0, *REMIND_AT) if t >= step]
        new.append(key)
        for email, name in _owners(db, scope.organization.id):
            _send(
                db,
                templates.expiry_reminder(
                    email,
                    name,
                    scope.workspace.name,
                    what,
                    row.domain,
                    when.strftime("%d %b %Y"),
                    days,
                    _link(),
                ),
            )
    row.alerts_sent = list(dict.fromkeys(sent))[-50:]
    return new


def _problems(row: WebsiteHealth) -> list[str]:
    bad = [i for i in row.items if i["status"] == "bad"] + [
        i for i in row.items if i["status"] == "warn" and i["severity"] != "low"
    ]
    return [f"{i['label']}: {i['fix'] or i['found']}" for i in bad]


# --- The background check ----------------------------------------------------------------------


@handler(KIND)
def website_health(db: Session, scope: Scope, payload: dict, user_id) -> dict:
    ws, org = scope.workspace, scope.organization
    domains = _domains(db, ws.id)
    if not domains:
        return {"result": "skipped", "reason": "no domains set"}
    out = {}
    rows = []
    for domain in domains:
        row = _row(db, org.id, ws.id, domain)
        try:
            r = health.check(domain, row.manual_domain_expiry)
        except Exception:  # one broken site must not stop the others
            log.exception("website health check failed for %s", domain)
            continue
        row.items, row.score, row.checked_at = r.items, r.score, datetime.now(UTC)
        row.domain_expires_at = r.domain_expires_at
        row.ssl_expires_at = r.ssl_expires_at
        out[domain] = {"score": r.score, "reminders": remind(db, scope, row)}
        rows.append(row)
    # Monthly report (only from the automatic weekly checks).
    if rows and not payload.get("manual"):
        last = min((r.last_report_at for r in rows if r.last_report_at), default=None)
        if last is None or datetime.now(UTC) - last >= REPORT_EVERY:
            from app.modules.email import templates

            for email, name in _owners(db, org.id):
                _send(
                    db,
                    templates.website_health_report(
                        email,
                        name,
                        ws.name,
                        [(r.domain, r.score or 0, _problems(r)) for r in rows],
                        _link(),
                    ),
                )
            for r in rows:
                r.last_report_at = datetime.now(UTC)
            out["report"] = "sent"
    ensure_weekly(db, org.id, ws.id, user_id)
    db.flush()
    return {"result": "checked", "domains": out}


# --- API ---------------------------------------------------------------------------------------


def _out(row: WebsiteHealth) -> dict:
    return {
        "domain": row.domain,
        "checked_at": row.checked_at.isoformat() if row.checked_at else None,
        "score": row.score,
        "items": row.items,
        "domain_expires_at": row.domain_expires_at.isoformat() if row.domain_expires_at else None,
        "manual_domain_expiry": (
            row.manual_domain_expiry.date().isoformat() if row.manual_domain_expiry else None
        ),
        "ssl_expires_at": row.ssl_expires_at.isoformat() if row.ssl_expires_at else None,
    }


@router.get("")
def get_health(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    domains = _domains(db, tenant.workspace.id)
    rows = {
        r.domain: r
        for r in db.scalars(
            select(WebsiteHealth).where(WebsiteHealth.workspace_id == tenant.workspace.id)
        )
    }
    running = db.scalar(
        select(AIJob.id).where(
            AIJob.workspace_id == tenant.workspace.id,
            AIJob.kind == KIND,
            AIJob.status.in_(("queued", "running")),
            (AIJob.input["manual"].as_boolean().is_(True)) | (AIJob.status == "running"),
        )
    )
    from app.ai.models import AIJobQueue

    nxt = db.scalar(
        select(AIJobQueue.run_after)
        .join(AIJob, AIJob.id == AIJobQueue.job_id)
        .where(AIJob.workspace_id == tenant.workspace.id, AIJob.kind == KIND)
        .order_by(AIJobQueue.run_after.desc())
        .limit(1)
    )
    return {
        "domains": domains,
        "results": [
            _out(rows[d]) if d in rows else {"domain": d, "checked_at": None} for d in domains
        ],
        "checking": running is not None,
        "next_check_at": nxt.isoformat() if nxt else None,
    }


@router.post("/check", status_code=202)
def check_now(tenant=Depends(require_permission("org.manage")), db: Session = Depends(get_db)):
    if not _domains(db, tenant.workspace.id):
        raise HTTPException(409, "Add your website address in Brand Protection settings first")
    try:
        rate_limit.hit(
            "website_health", str(tenant.workspace.id), limit=CHECKS_PER_HOUR, window_seconds=3600
        )
    except rate_limit.RateLimited as exc:
        raise HTTPException(
            429,
            "Checked several times already. Please wait a while.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    schedule(
        db, tenant.organization.id, tenant.workspace.id, tenant.user.id, run_after=None, manual=True
    )
    record_event(
        db,
        action="website_health.check",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="workspace",
        target_id=str(tenant.workspace.id),
        details={},
    )
    db.commit()
    return {"checking": True}


class ExpiryIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    domain: str = Field(min_length=3, max_length=253)
    expires_on: date | None = None


@router.put("/expiry")
def set_expiry(
    body: ExpiryIn, tenant=Depends(require_permission("org.manage")), db: Session = Depends(get_db)
):
    """For domains whose registry does not publish the date: the owner types it once."""
    domain = body.domain.strip().lower()
    if domain not in _domains(db, tenant.workspace.id):
        raise HTTPException(404, "This is not one of your website addresses")
    if body.expires_on and not (
        date.today() - timedelta(days=365) <= body.expires_on <= date.today() + timedelta(days=3650)
    ):
        raise HTTPException(422, "Enter the real expiry date (within the next 10 years)")
    row = _row(db, tenant.organization.id, tenant.workspace.id, domain)
    row.manual_domain_expiry = (
        datetime.combine(body.expires_on, time(12, 0), UTC) if body.expires_on else None
    )
    if row.domain_expires_at is None:
        row.items = [i for i in row.items if i["key"] != "domain_expiry"]
        when = row.manual_domain_expiry
        item = (
            health._expiry_item(
                "domain_expiry",
                "Domain name renewal",
                when,
                "Renew your domain with your registrar before it expires.",
                " — date you entered",
            )
            if when
            else None
        )
        if item:
            row.items = [item, *row.items]
            if row.checked_at:
                row.score = health.score(row.items)
    db.flush()
    out = _out(row)
    db.commit()
    return out
