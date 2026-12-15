"""Brand Protection: settings, scans, the list of suspicious addresses and their cases."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai.models import AIJob
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.audit.service import record_event
from app.modules.protection import lookalikes, scanner
from app.modules.protection.models import (
    THREAT_STATUSES,
    BrandThreat,
    ProtectionSettings,
    ThreatEvent,
)

router = APIRouter(prefix="/api/brand-protection", tags=["brand protection"])

MIN_MINUTES_BETWEEN_MANUAL_SCANS = 30


def _settings(db: Session, tenant: TenantContext) -> ProtectionSettings | None:
    return db.scalar(
        select(ProtectionSettings).where(ProtectionSettings.workspace_id == tenant.workspace.id)
    )


def _audit(db, tenant, action, target_id, details=None):
    record_event(
        db,
        action=action,
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="brand_threat",
        target_id=str(target_id),
        details=details or {},
    )


def _settings_out(s: ProtectionSettings | None, db: Session, tenant: TenantContext) -> dict:
    next_scan = db.scalar(
        select(AIJob.created_at).where(
            AIJob.workspace_id == tenant.workspace.id,
            AIJob.kind == "brand_scan",
            AIJob.status.in_(("queued", "running")),
        )
    )
    running = db.scalar(
        select(AIJob.id).where(
            AIJob.workspace_id == tenant.workspace.id,
            AIJob.kind == "brand_scan",
            AIJob.status == "running",
        )
    )
    if s is None:
        return {
            "configured": False,
            "enabled": False,
            "domains": [],
            "keywords": [],
            "allowlist": [],
            "last_scan_at": None,
            "last_scan_summary": {},
            "scan_queued": bool(next_scan),
            "scan_running": bool(running),
        }
    return {
        "configured": True,
        "enabled": s.enabled,
        "domains": s.domains,
        "keywords": s.keywords,
        "allowlist": s.allowlist,
        "last_scan_at": s.last_scan_at,
        "last_scan_summary": s.last_scan_summary,
        "scan_queued": bool(next_scan),
        "scan_running": bool(running),
    }


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool = True
    domains: list[str] = Field(min_length=1, max_length=5)
    keywords: list[str] = Field(default_factory=list, max_length=5)
    allowlist: list[str] = Field(default_factory=list, max_length=50)


@router.get("/settings")
def get_settings_(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    return _settings_out(_settings(db, tenant), db, tenant)


@router.put("/settings")
def save_settings(
    body: SettingsIn,
    tenant=Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    try:
        domains = list(dict.fromkeys(lookalikes.normalise_domain(d) for d in body.domains))
        allow = list(dict.fromkeys(lookalikes.normalise_domain(d) for d in body.allowlist))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    keywords = []
    for k in body.keywords + [lookalikes.split(d)[0] for d in domains]:
        k = "".join(ch for ch in k.lower() if ch.isalnum())
        if len(k) >= 3 and k not in keywords:
            keywords.append(k[:40])
    s = _settings(db, tenant)
    first = s is None
    if s is None:
        s = ProtectionSettings(
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            last_scan_summary={},
            original_page={},
        )
        db.add(s)
    s.enabled, s.domains, s.keywords, s.allowlist = body.enabled, domains, keywords[:8], allow
    db.flush()
    if s.enabled and first:  # first scan in a minute, then daily
        scanner.schedule_next(
            db,
            tenant.organization.id,
            tenant.workspace.id,
            delay=timedelta(minutes=1),
            user_id=tenant.user.id,
        )
    if domains:  # Website Health Check: first check in two minutes, then weekly
        from app.modules.protection.health_router import ensure_weekly

        ensure_weekly(
            db,
            tenant.organization.id,
            tenant.workspace.id,
            tenant.user.id,
            first_run=datetime.now(UTC) + timedelta(minutes=2),
        )
    record_event(
        db,
        action="brand_protection.settings_saved",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="workspace",
        target_id=str(tenant.workspace.id),
        details={"domains": len(domains), "enabled": s.enabled},
    )
    out = _settings_out(s, db, tenant)
    db.commit()
    return out


@router.post("/scan", status_code=202)
def scan_now(tenant=Depends(require_permission("org.manage")), db: Session = Depends(get_db)):
    s = _settings(db, tenant)
    if s is None or not s.enabled:
        raise HTTPException(409, "Turn on brand protection and add your web address first")
    if s.last_scan_at and datetime.now(UTC) - s.last_scan_at < timedelta(
        minutes=MIN_MINUTES_BETWEEN_MANUAL_SCANS
    ):
        raise HTTPException(429, "A scan ran recently. Please wait 30 minutes between scans.")
    from app.ai import jobs
    from app.ai.models import AIJobQueue

    queued = db.scalar(
        select(AIJob).where(
            AIJob.workspace_id == tenant.workspace.id,
            AIJob.kind == "brand_scan",
            AIJob.status.in_(("queued", "running")),
        )
    )
    if queued and queued.status == "running":
        raise HTTPException(409, "A scan is already running")
    if queued:  # bring the waiting daily scan forward instead of adding another
        q = db.get(AIJobQueue, queued.id)
        if q:
            q.run_after = datetime.now(UTC)
        job = queued
    else:
        job = jobs.enqueue(
            db,
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            user_id=tenant.user.id,
            kind="brand_scan",
            payload={},
            employee="digital_supervisor",
            task_type="scan",
        )
    db.commit()
    return {"job_id": str(job.id)}


class ThreatOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    kind: str
    target: str
    status: str
    risk: str
    score: int
    reasons: list
    evidence: dict
    online: bool | None
    first_seen_at: datetime
    last_checked_at: datetime | None
    note: str


@router.get("/summary")
def summary(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    rows = db.execute(
        select(BrandThreat.risk, func.count())
        .where(
            BrandThreat.workspace_id == tenant.workspace.id, BrandThreat.status.in_(scanner.OPEN)
        )
        .group_by(BrandThreat.risk)
    ).all()
    s = _settings(db, tenant)
    return {
        "open_by_risk": {r: 0 for r in ("high", "medium", "low")} | dict(rows),
        "enabled": bool(s and s.enabled),
        "last_scan_at": s.last_scan_at if s else None,
    }


@router.get("/threats", response_model=list[ThreatOut])
def list_threats(
    status: Literal[THREAT_STATUSES] | None = None,  # type: ignore[valid-type]
    open_only: bool = True,
    limit: int = Query(200, ge=1, le=500),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    q = select(BrandThreat).where(BrandThreat.workspace_id == tenant.workspace.id)
    if status:
        q = q.where(BrandThreat.status == status)
    elif open_only:
        q = q.where(BrandThreat.status.in_(scanner.OPEN))
    return list(
        db.scalars(
            q.order_by(BrandThreat.score.desc(), BrandThreat.first_seen_at.desc()).limit(limit)
        )
    )


def _threat(db: Session, tenant: TenantContext, threat_id: uuid.UUID) -> BrandThreat:
    t = db.get(BrandThreat, threat_id)
    if t is None or t.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "Not found")
    return t


@router.get("/threats/{threat_id}")
def get_threat(
    threat_id: uuid.UUID, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    t = _threat(db, tenant, threat_id)
    events = db.scalars(
        select(ThreatEvent)
        .where(ThreatEvent.threat_id == t.id)
        .order_by(ThreatEvent.created_at.desc())
        .limit(100)
    )
    return {
        "threat": ThreatOut.model_validate(t).model_dump(mode="json"),
        "events": [{"kind": e.kind, "body": e.body, "created_at": e.created_at} for e in events],
    }


class ReportIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["reported_url", "social_profile"]
    target: str = Field(min_length=3, max_length=500)
    note: str = Field("", max_length=2000)


@router.post("/threats", response_model=ThreatOut, status_code=201)
def report(
    body: ReportIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    """A person reports a fake site or account they saw."""
    if body.kind == "reported_url":
        try:
            target = lookalikes.normalise_domain(body.target)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        evidence = {"domain": target, "reported_link": body.target.strip()[:500]}
    else:
        target = body.target.strip()
        if any(ord(c) < 32 for c in target):
            raise HTTPException(422, "Not allowed characters")
        evidence = {"profile": target}
    if db.scalar(
        select(BrandThreat.id).where(
            BrandThreat.workspace_id == tenant.workspace.id, BrandThreat.target == target
        )
    ):
        raise HTTPException(409, "This is already on your list")
    t = BrandThreat(
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        kind=body.kind,
        target=target,
        status="new",
        risk="medium",
        score=40,
        reasons=["Reported by your team"],
        evidence=evidence,
        note=body.note,
        reported_by_user_id=tenant.user.id,
    )
    db.add(t)
    db.flush()
    scanner._event(db, t, "found", "Reported by a team member.", actor=tenant.user.id)
    _audit(db, tenant, "brand_threat.reported", t.id, {"kind": body.kind})
    out = ThreatOut.model_validate(t)
    db.commit()
    return out


class StatusIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal[THREAT_STATUSES]  # type: ignore[valid-type]
    note: str = Field("", max_length=2000)


@router.patch("/threats/{threat_id}", response_model=ThreatOut)
def set_status(
    threat_id: uuid.UUID,
    body: StatusIn,
    tenant=Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    t = _threat(db, tenant, threat_id)
    if body.status != t.status:
        labels = {
            "new": "New",
            "watching": "Watching",
            "reported": "Reported",
            "taken_down": "Taken down",
            "dismissed": "Not a threat",
        }
        scanner._event(
            db,
            t,
            "status",
            f"{labels[t.status]} → {labels[body.status]}" + (f": {body.note}" if body.note else ""),
            actor=tenant.user.id,
        )
        t.status = body.status
    if body.status == "dismissed":  # never flag it again
        s = _settings(db, tenant)
        if s and t.kind in ("lookalike_domain", "certificate") and t.target not in s.allowlist:
            s.allowlist = [*s.allowlist, t.target][:200]
    db.flush()
    _audit(db, tenant, "brand_threat.status", t.id, {"status": t.status})
    out = ThreatOut.model_validate(t)
    db.commit()
    return out


def _evidence_text(t: BrandThreat, business: str, real: list[str]) -> str:
    e = t.evidence
    lines = [
        f"Business: {business}",
        f"Our real website(s): {', '.join(real) or 'not set'}",
        f"Suspicious {'account' if t.kind == 'social_profile' else 'address'}: {t.target}",
    ]
    for label, key in (
        ("Live page address", "final_url"),
        ("Page title", "title"),
        ("Registered on", "registered_on"),
        ("Registrar", "registrar"),
        ("Server IP addresses", "ips"),
    ):
        if e.get(key):
            v = e[key]
            lines.append(f"{label}: {', '.join(v) if isinstance(v, list) else v}")
    if e.get("similarity") is not None:
        lines.append(f"Text similarity with our site: {int(float(e['similarity']) * 100)}%")
    if e.get("login_form") or e.get("card_form"):
        lines.append("The page asks visitors for a password or card details")
    lines += [f"- {r}" for r in t.reasons]
    if t.note:
        lines.append(f"Team note: {t.note}")
    return "\n".join(lines)[:4000]


class AskIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: Literal["takedown_request", "customer_warning"]
    recipient: Literal["registrar", "hosting", "platform"] = "registrar"
    channel: Literal["whatsapp", "instagram", "facebook", "email"] = "whatsapp"


@router.post("/threats/{threat_id}/ask-ai", status_code=202)
def ask_ai(
    threat_id: uuid.UUID,
    body: AskIn,
    tenant=Depends(require_permission("agents.run")),
    db: Session = Depends(get_db),
):
    """Bayo writes a takedown request or a customer warning from the evidence."""
    from app.ai import jobs
    from app.ai.router import JobOut, _require_ai

    t = _threat(db, tenant, threat_id)
    _require_ai(db)
    s = _settings(db, tenant)
    details = _evidence_text(t, tenant.workspace.name, s.domains if s else [])
    inputs = {"details": details}
    if body.task == "takedown_request":
        inputs["recipient"] = "platform" if t.kind == "social_profile" else body.recipient
    else:
        inputs["channel"] = body.channel
    job = jobs.enqueue(
        db,
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        user_id=tenant.user.id,
        kind="employee_task",
        payload={"employee": "digital_supervisor", "task": body.task, "inputs": inputs},
        employee="digital_supervisor",
        task_type=body.task,
    )
    scanner._event(
        db,
        t,
        "ai",
        "Asked Bayo for a "
        + ("takedown request" if body.task == "takedown_request" else "customer warning")
        + ".",
        actor=tenant.user.id,
    )
    out = JobOut.model_validate(job)
    db.commit()
    return out
