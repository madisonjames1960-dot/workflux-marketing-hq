"""Email & SMS, stage 1: audiences and the do-not-contact list."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.audit.service import record_event
from app.modules.crm.models import LEAD_SOURCES, LEAD_STAGES, Lead
from app.modules.messaging import contacts
from app.modules.messaging.models import (
    CHANNELS,
    PERMANENT_REASONS,
    Audience,
    Suppression,
)

router = APIRouter(prefix="/api/messaging", tags=["messaging"])

MAX_AUDIENCES = 50
MAX_BULK_LINES = 500
SAMPLE = 5

Channel = Literal[CHANNELS]  # type: ignore[valid-type]


def _clean(v: str) -> str:
    if any(ord(c) < 32 and c not in "\n\t\r" for c in v):
        raise ValueError("contains characters that are not allowed")
    return v.strip()


def Text(max_length: int, min_length: int = 0):  # noqa: N802
    return Annotated[
        str, Field(min_length=min_length, max_length=max_length), AfterValidator(_clean)
    ]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FiltersIn(_In):
    stages: list[Literal[LEAD_STAGES]] = Field(default_factory=list, max_length=6)  # type: ignore[valid-type]
    tags: list[Text(40, 1)] = Field(default_factory=list, max_length=20)
    sources: list[Literal[LEAD_SOURCES]] = Field(default_factory=list, max_length=20)  # type: ignore[valid-type]


class AudienceIn(_In):
    name: Text(100, 1)
    description: Text(300) = ""
    filters: FiltersIn = Field(default_factory=FiltersIn)


class AudiencePatch(_In):
    name: Text(100, 1) | None = None
    description: Text(300) | None = None
    filters: FiltersIn | None = None


class SuppressionIn(_In):
    channel: Channel
    # One address per line (or separated by commas). Up to 500 at once.
    values: Text(40_000, 1)
    note: Text(300) = ""


def _audit(db, tenant, action, target_type, target_id, details=None):
    record_event(
        db,
        action=action,
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type=target_type,
        target_id=str(target_id),
        details=details or {},
    )


def _filters(f: FiltersIn) -> contacts.Filters:
    d = f.model_dump()
    d["tags"] = list(dict.fromkeys(d["tags"]))
    return contacts.Filters.from_dict(d)


def _reach(db: Session, ws: uuid.UUID, f: contacts.Filters) -> dict:
    out = {}
    for ch in CHANNELS:
        people, count = contacts.recipients(db, ws, f, ch)
        out[ch] = {
            **count.__dict__,
            "sample": [{"name": p.name, "address": p.address} for p in people[:SAMPLE]],
        }
    return out


def _audience_out(a: Audience, reach: dict | None = None) -> dict:
    d = {
        "id": str(a.id),
        "name": a.name,
        "description": a.description,
        "filters": contacts.Filters.from_dict(a.filters).as_dict(),
        "created_at": a.created_at.isoformat(),
        "updated_at": a.updated_at.isoformat(),
    }
    if reach is not None:
        d["reach"] = reach
    return d


def _audience(db: Session, tenant: TenantContext, audience_id: uuid.UUID) -> Audience:
    a = db.get(Audience, audience_id)
    if a is None or a.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "Audience not found")
    return a


# --- Overview ---------------------------------------------------------------------------------


@router.get("/overview")
def overview(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    ws = tenant.workspace.id
    total = db.scalar(select(func.count()).select_from(Lead).where(Lead.workspace_id == ws))
    agreed = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(Lead.workspace_id == ws, Lead.marketing_consent.is_(True))
    )
    tags = sorted(
        set(
            db.scalars(
                select(func.jsonb_array_elements_text(Lead.tags)).where(Lead.workspace_id == ws)
            )
        ),
        key=lambda t: (t.lower(), t),
    )
    blocked = dict(
        db.execute(
            select(Suppression.channel, func.count())
            .where(Suppression.workspace_id == ws)
            .group_by(Suppression.channel)
        ).all()
    )
    return {
        "leads": total,
        "with_consent": agreed,
        "tags": tags[:200],
        "stages": list(LEAD_STAGES),
        "sources": list(LEAD_SOURCES),
        "do_not_contact": {ch: blocked.get(ch, 0) for ch in CHANNELS},
    }


# --- Audiences --------------------------------------------------------------------------------


@router.post("/audiences/preview")
def preview(
    body: FiltersIn, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    """How many people a set of filters reaches, without saving anything."""
    return _reach(db, tenant.workspace.id, _filters(body))


@router.get("/audiences")
def list_audiences(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    rows = db.scalars(
        select(Audience).where(Audience.workspace_id == tenant.workspace.id).order_by(Audience.name)
    )
    out = []
    for a in rows:
        reach = _reach(db, tenant.workspace.id, contacts.Filters.from_dict(a.filters))
        out.append(_audience_out(a, {ch: {"eligible": r["eligible"]} for ch, r in reach.items()}))
    return out


@router.get("/audiences/{audience_id}")
def get_audience(
    audience_id: uuid.UUID,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    a = _audience(db, tenant, audience_id)
    return _audience_out(a, _reach(db, tenant.workspace.id, contacts.Filters.from_dict(a.filters)))


@router.post("/audiences", status_code=201)
def create_audience(
    body: AudienceIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    n = db.scalar(
        select(func.count())
        .select_from(Audience)
        .where(Audience.workspace_id == tenant.workspace.id)
    )
    if n >= MAX_AUDIENCES:
        raise HTTPException(409, f"You can keep up to {MAX_AUDIENCES} audiences. Delete one first.")
    a = Audience(
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        name=body.name,
        description=body.description,
        filters=_filters(body.filters).as_dict(),
        created_by_user_id=tenant.user.id,
    )
    db.add(a)
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "You already have an audience with this name") from None
    _audit(db, tenant, "audience.created", "audience", a.id)
    out = _audience_out(a, _reach(db, tenant.workspace.id, contacts.Filters.from_dict(a.filters)))
    db.commit()
    return out


@router.patch("/audiences/{audience_id}")
def update_audience(
    audience_id: uuid.UUID,
    body: AudiencePatch,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    a = _audience(db, tenant, audience_id)
    if body.name is not None:
        a.name = body.name
    if body.description is not None:
        a.description = body.description
    if body.filters is not None:
        a.filters = _filters(body.filters).as_dict()
    try:
        db.flush()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, "You already have an audience with this name") from None
    _audit(db, tenant, "audience.updated", "audience", a.id)
    out = _audience_out(a, _reach(db, tenant.workspace.id, contacts.Filters.from_dict(a.filters)))
    db.commit()
    return out


@router.delete("/audiences/{audience_id}", status_code=204)
def delete_audience(
    audience_id: uuid.UUID,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    a = _audience(db, tenant, audience_id)
    _audit(db, tenant, "audience.deleted", "audience", a.id)
    db.delete(a)
    db.commit()


# --- Do-not-contact list ----------------------------------------------------------------------


def _suppression_out(s: Suppression) -> dict:
    return {
        "id": str(s.id),
        "channel": s.channel,
        "value": s.value,
        "reason": s.reason,
        "note": s.note,
        "removable": s.reason not in PERMANENT_REASONS,
        "created_at": s.created_at.isoformat(),
    }


@router.get("/do-not-contact")
def list_suppressions(
    channel: Channel | None = None,
    q: str | None = Query(None, max_length=100),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    stmt = select(Suppression).where(Suppression.workspace_id == tenant.workspace.id)
    if channel:
        stmt = stmt.where(Suppression.channel == channel)
    if q:
        like = "%" + q.lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(Suppression.value.ilike(like))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(Suppression.created_at.desc()).offset(offset).limit(limit))
    return {"total": total, "items": [_suppression_out(s) for s in rows]}


@router.post("/do-not-contact", status_code=201)
def add_suppressions(
    body: SuppressionIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    raw = [v.strip() for v in body.values.replace(",", "\n").replace(";", "\n").splitlines()]
    raw = [v for v in raw if v]
    if len(raw) > MAX_BULK_LINES:
        raise HTTPException(422, f"Add up to {MAX_BULK_LINES} at a time")
    existing = contacts.suppressed(db, tenant.workspace.id, body.channel)
    added, already, invalid = 0, 0, []
    for v in raw:
        norm = contacts.normalize(body.channel, v)
        if not norm:
            invalid.append(v[:80])
            continue
        if norm in existing:
            already += 1
            continue
        existing.add(norm)
        db.add(
            Suppression(
                organization_id=tenant.organization.id,
                workspace_id=tenant.workspace.id,
                channel=body.channel,
                value=norm,
                reason="manual",
                note=body.note,
                created_by_user_id=tenant.user.id,
            )
        )
        added += 1
    db.flush()
    # Counts only: addresses are personal data and stay out of the audit log.
    _audit(
        db,
        tenant,
        "do_not_contact.added",
        "workspace",
        tenant.workspace.id,
        {"channel": body.channel, "added": added},
    )
    db.commit()
    return {"added": added, "already_listed": already, "invalid": invalid[:20]}


@router.delete("/do-not-contact/{suppression_id}", status_code=204)
def remove_suppression(
    suppression_id: uuid.UUID,
    tenant=Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    s = db.get(Suppression, suppression_id)
    if s is None or s.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "Not found")
    if s.reason in PERMANENT_REASONS:
        raise HTTPException(
            409, "This person asked not to be contacted. Only they can change that."
        )
    _audit(
        db,
        tenant,
        "do_not_contact.removed",
        "workspace",
        tenant.workspace.id,
        {"channel": s.channel, "reason": s.reason},
    )
    db.delete(s)
    db.commit()


def lead_blocked(db: Session, lead: Lead) -> dict[str, bool]:
    """Whether this lead's email / phone is on the do-not-contact list."""
    out = {}
    for ch, raw in (("email", lead.email), ("sms", lead.phone)):
        norm = contacts.normalize(ch, raw)
        out[ch] = bool(
            norm
            and db.scalar(
                select(Suppression.id).where(
                    Suppression.workspace_id == lead.workspace_id,
                    Suppression.channel == ch,
                    Suppression.value == norm,
                )
            )
        )
    return out
