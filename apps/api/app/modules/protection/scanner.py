"""The Digital Supervisor's daily scan (a background task on the shared job queue)."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.context import Scope
from app.ai.jobs import handler
from app.modules.protection import analysis, lookalikes, sources
from app.modules.protection.models import BrandThreat, ProtectionSettings, ThreatEvent

log = logging.getLogger(__name__)

OPEN = ("new", "watching", "reported")
MAX_DETAILED_CHECKS = 40
SCAN_EVERY = timedelta(hours=24)


def _event(db, t: BrandThreat, kind: str, body: str = "", actor=None) -> None:
    db.add(
        ThreatEvent(
            organization_id=t.organization_id,
            workspace_id=t.workspace_id,
            threat_id=t.id,
            kind=kind,
            body=body[:2000],
            actor_user_id=actor,
        )
    )


def _original(settings: ProtectionSettings) -> analysis.Page | None:
    o = settings.original_page or {}
    if not o.get("text") and not o.get("title"):
        return None
    page = analysis.read_page(
        f"<title>{o.get('title', '')}</title><body>{o.get('text', '')}</body>"
    )
    return page


def check_target(
    db: Session, settings: ProtectionSettings, threat: BrandThreat, *, fresh: bool
) -> None:
    """Visit one address and (re)score it."""
    domain = threat.evidence.get("domain") or threat.target
    ips = sources.resolve(domain)
    fetched = sources.fetch_page(domain) if ips else None
    page = analysis.read_page(fetched.html) if fetched else None
    ev = dict(threat.evidence)
    ev.update({"domain": domain, "ips": ips[:5], "registered": bool(ips)})
    if fetched:
        ev.update(
            {
                "final_url": fetched.url[:500],
                "http_status": fetched.status,
                "title": page.title,
                "login_form": page.password_field,
                "card_form": page.card_field,
            }
        )
    if fresh or "registrar" not in ev:
        reg = sources.registration(domain)
        ev.update(
            {
                "registered_on": reg.created.isoformat() if reg.created else None,
                "registrar": reg.registrar,
                "abuse_email": reg.abuse_email,
            }
        )
    created = datetime.fromisoformat(ev["registered_on"]) if ev.get("registered_on") else None
    original = _original(settings)
    if page and original:
        ev["similarity"] = analysis.similarity(page, original)
    found = analysis.score(
        kind=threat.kind,
        registered=bool(ips),
        online=bool(fetched),
        created=created,
        page=page,
        original=original,
        own_domains=settings.domains,
        keywords=settings.keywords,
    )
    was_online, old_risk = threat.online, threat.risk
    threat.evidence, threat.score, threat.risk, threat.reasons = (
        ev,
        found.score,
        found.risk,
        found.reasons,
    )
    threat.online = bool(fetched)
    threat.last_checked_at = datetime.now(UTC)
    if not fresh:
        if was_online and not threat.online:
            _event(db, threat, "went_offline", "The site no longer answers.")
            if threat.status == "reported":
                threat.status = "taken_down"
                _event(db, threat, "status", "Marked as taken down: the site went offline.")
        elif was_online is False and threat.online:
            _event(db, threat, "came_online", "A website is now live at this address.")
        if old_risk != threat.risk:
            _event(db, threat, "risk", f"Risk changed from {old_risk} to {threat.risk}.")


@handler("brand_scan")
def brand_scan(db: Session, scope: Scope, payload: dict, user_id) -> dict:
    settings = db.scalar(
        select(ProtectionSettings).where(ProtectionSettings.workspace_id == scope.workspace.id)
    )
    if settings is None or not settings.enabled or not settings.domains:
        return {"result": "skipped", "reason": "Brand protection is off or has no addresses"}
    own = set(settings.domains) | set(settings.allowlist)
    notes: list[str] = []

    # 1. Your real website, to compare against.
    home = sources.fetch_page(settings.domains[0])
    if home:
        p = analysis.read_page(home.html)
        settings.original_page = {"title": p.title, "text": p.text[:20_000]}
    else:
        notes.append(f"Could not open your own website {settings.domains[0]}")

    # 2. Look-alike addresses that are actually registered.
    cands: list[str] = []
    for d in settings.domains:
        cands += [c for c in lookalikes.candidates(d) if c not in own]
    cands = list(dict.fromkeys(cands))[:600]
    with ThreadPoolExecutor(max_workers=16) as pool:
        registered = [
            d for d, ips in zip(cands, pool.map(sources.resolve, cands), strict=True) if ips
        ]

    # 3. New certificates using the brand name.
    certs: list[str] = []
    for kw in [k for k in settings.keywords if len(k) >= 4][:3]:
        try:
            certs += [
                d
                for d in sources.certificate_domains(kw)
                if d not in own
                and not any(d.endswith("." + o) for o in own)
                and lookalikes.mentions_brand(d, settings.keywords)
            ]
        except sources.SourceError as exc:
            notes.append(f"Certificate search unavailable for '{kw}': {exc}")
    certs = list(dict.fromkeys(certs))

    existing = {
        t.target: t
        for t in db.scalars(
            select(BrandThreat).where(BrandThreat.workspace_id == scope.workspace.id)
        )
    }
    new_found: list[BrandThreat] = []
    todo: list[tuple[BrandThreat, bool]] = []
    for domain, kind in [(d, "lookalike_domain") for d in registered] + [
        (d, "certificate") for d in certs
    ]:
        if domain in existing or domain in own:
            continue
        t = BrandThreat(
            organization_id=scope.organization.id,
            workspace_id=scope.workspace.id,
            kind=kind,
            target=domain,
            status="new",
            risk="low",
            score=0,
            reasons=[],
            evidence={"domain": domain},
            note="",
        )
        db.add(t)
        db.flush()
        existing[domain] = t
        _event(
            db,
            t,
            "found",
            "Found by the daily scan ("
            + (
                "registered look-alike address"
                if kind == "lookalike_domain"
                else "new certificate with your business name"
            )
            + ").",
        )
        new_found.append(t)
        todo.append((t, True))
    for t in existing.values():  # re-check open cases (social profiles are tracked by people)
        if t.status in OPEN and t.kind != "social_profile" and t not in new_found:
            todo.append((t, False))

    checked = 0
    for t, fresh in todo[:MAX_DETAILED_CHECKS]:
        try:
            check_target(db, settings, t, fresh=fresh)
            checked += 1
        except Exception:  # one bad site must not stop the scan
            log.exception("brand check failed for a target")
    if len(todo) > MAX_DETAILED_CHECKS:
        notes.append(f"{len(todo) - MAX_DETAILED_CHECKS} addresses will be checked next time")

    alerts = [t for t in new_found if t.risk in ("medium", "high")]
    if alerts:
        _alert(db, scope, alerts)
    settings.last_scan_at = datetime.now(UTC)
    settings.last_scan_summary = {
        "checked_lookalikes": len(cands),
        "registered_lookalikes": len(registered),
        "certificate_matches": len(certs),
        "new_threats": len(new_found),
        "rechecked": checked,
        "alerts": len(alerts),
        "notes": notes[:10],
    }
    db.flush()
    schedule_next(db, scope.organization.id, scope.workspace.id)
    return settings.last_scan_summary


def schedule_next(
    db: Session, org_id, ws_id, *, delay: timedelta = SCAN_EVERY, user_id=None
) -> None:
    """Keep exactly one future scan queued for the workspace."""
    from app.ai import jobs
    from app.ai.models import AIJob

    waiting = db.scalar(
        select(AIJob.id).where(
            AIJob.workspace_id == ws_id, AIJob.kind == "brand_scan", AIJob.status == "queued"
        )
    )
    if waiting:
        return
    jobs.enqueue(
        db,
        organization_id=org_id,
        workspace_id=ws_id,
        user_id=user_id,
        kind="brand_scan",
        payload={},
        employee="digital_supervisor",
        task_type="scan",
        run_after=datetime.now(UTC) + delay,
    )


def _alert(db: Session, scope: Scope, threats: list[BrandThreat]) -> None:
    """Email owners and admins about new medium/high findings. Best effort."""
    from app.core.config import get_settings
    from app.modules.email import templates
    from app.modules.email.models import EmailLog
    from app.modules.email.service import send_now
    from app.modules.identity.models import User
    from app.modules.organizations.models import Membership, Role

    rows = db.execute(
        select(User.email, User.full_name)
        .join(Membership, Membership.user_id == User.id)
        .join(Role, Role.id == Membership.role_id)
        .where(
            Membership.organization_id == scope.organization.id, Role.key.in_(("owner", "admin"))
        )
    ).all()
    link = get_settings().app_base_url.rstrip("/") + "/brand-protection"
    items = [(t.target, t.risk) for t in threats]
    for email, name in rows[:20]:
        msg = templates.brand_threat_alert(email, name, scope.workspace.name, items, link)
        entry = EmailLog(to_address=email, template=msg.template)
        db.add(entry)
        try:
            entry.provider_id = send_now(msg)
            entry.status = "sent"
        except Exception as exc:
            entry.status, entry.error = "failed", str(exc)[:500]
        entry.attempts = 1
