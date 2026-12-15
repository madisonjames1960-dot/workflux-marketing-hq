"""Leads and CRM: pipeline, activity log, public lead form, CSV import/export, AI follow-ups."""

from __future__ import annotations

import csv
import io
import uuid
from datetime import UTC, date, datetime
from decimal import Decimal, InvalidOperation
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import Response
from pydantic import AfterValidator, BaseModel, ConfigDict, EmailStr, Field
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import TenantContext, client_ip, get_tenant, require_permission
from app.core.security import new_token, token_digest
from app.core.tenancy import set_tenant_context
from app.modules.audit.service import record_event
from app.modules.business.catalog import CURRENCIES
from app.modules.content.models import Campaign
from app.modules.crm import linkedin
from app.modules.crm.models import (
    LEAD_SOURCES,
    LEAD_STAGES,
    Lead,
    LeadActivity,
    LeadForm,
    LeadFormRoute,
)

router = APIRouter(prefix="/api", tags=["crm"])

MAX_IMPORT_ROWS = 2000
OPEN_STAGES = ("new", "contacted", "qualified", "proposal")


def _clean(v: str) -> str:
    if any(ord(c) < 32 and c not in "\n\t\r" for c in v):
        raise ValueError("contains characters that are not allowed")
    return v.strip()


def Text(max_length: int, min_length: int = 0):  # noqa: N802
    return Annotated[
        str, Field(min_length=min_length, max_length=max_length), AfterValidator(_clean)
    ]


Phone = Annotated[str, Field(max_length=40, pattern=r"^[0-9+()\-\s.]{5,40}$")]
LinkedIn = Annotated[str, Field(max_length=500), AfterValidator(linkedin.normalize)]


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LeadIn(_In):
    name: Text(200, 1) | None = None
    email: EmailStr | None = None
    phone: Phone | None = None
    company: Text(200) | None = None
    job_title: Text(200) | None = None
    linkedin_url: LinkedIn | None = None
    source: Literal[LEAD_SOURCES] | None = None  # type: ignore[valid-type]
    stage: Literal[LEAD_STAGES] | None = None  # type: ignore[valid-type]
    interest: Text(4000) | None = None
    value: Decimal | None = Field(None, ge=0, le=Decimal("1000000000000"), decimal_places=2)
    currency: str | None = None
    tags: list[Text(40, 1)] | None = Field(None, max_length=10)
    next_follow_up: date | None = None
    campaign_id: uuid.UUID | None = None
    marketing_consent: bool | None = None
    lost_reason: Text(300) | None = None


class LeadOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: uuid.UUID
    name: str
    email: str | None
    phone: str | None
    company: str | None
    job_title: str | None = None
    linkedin_url: str | None = None
    source: str
    stage: str
    interest: str
    value: Decimal | None
    currency: str | None
    tags: list
    next_follow_up: date | None
    campaign_id: uuid.UUID | None
    marketing_consent: bool
    consent_at: datetime | None = None
    consent_source: str | None = None
    won_at: datetime | None
    lost_reason: str | None
    created_at: datetime
    updated_at: datetime


class ActivityIn(_In):
    kind: Literal["note", "call", "message", "email", "meeting"]
    body: Text(4000, 1)


class ActivityOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    kind: str
    body: str
    details: dict
    actor_user_id: uuid.UUID | None
    created_at: datetime


def _audit(db, tenant, action, target_id, details=None):
    record_event(
        db,
        action=action,
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="lead",
        target_id=str(target_id),
        details=details or {},
    )


def _lead(db: Session, tenant: TenantContext, lead_id: uuid.UUID) -> Lead:
    lead = db.get(Lead, lead_id)
    if lead is None or lead.workspace_id != tenant.workspace.id:
        raise HTTPException(404, "Lead not found")
    return lead


def _activity(db, lead: Lead, kind: str, body: str = "", details=None, actor=None):
    if lead.id is None:  # a brand-new lead: save it first so the record can point to it
        db.flush()
    db.add(
        LeadActivity(
            organization_id=lead.organization_id,
            workspace_id=lead.workspace_id,
            lead_id=lead.id,
            kind=kind,
            body=body,
            details=details or {},
            actor_user_id=actor,
        )
    )


def _apply(db: Session, tenant: TenantContext, lead: Lead, fields: dict) -> None:
    if fields.get("currency") and fields["currency"] not in CURRENCIES:
        raise HTTPException(422, "Unsupported currency")
    if fields.get("campaign_id"):
        c = db.get(Campaign, fields["campaign_id"])
        if c is None or c.workspace_id != tenant.workspace.id:
            raise HTTPException(404, "Campaign not found")
    old_stage = lead.stage
    old_consent = lead.marketing_consent
    for k, v in fields.items():
        if k == "tags":
            v = list(dict.fromkeys(v or []))
        if k in ("interest",) and v is None:
            v = ""
        setattr(lead, k, v)
    if lead.value is not None and not lead.currency:
        raise HTTPException(422, "Choose a currency for the value")
    if "marketing_consent" in fields and lead.marketing_consent != old_consent:
        _record_consent(db, lead, lead.marketing_consent, "manual", actor=tenant.user.id)
    if "stage" in fields and fields["stage"] != old_stage:
        lead.won_at = datetime.now(UTC) if lead.stage == "won" else None
        if lead.stage != "lost":
            lead.lost_reason = None
        _activity(
            db,
            lead,
            "stage_change",
            details={"from": old_stage, "to": lead.stage},
            actor=tenant.user.id,
        )


def _record_consent(db, lead: Lead, agreed: bool, source: str, actor=None) -> None:
    """Keep proof of when and how consent was given or withdrawn."""
    lead.marketing_consent = agreed
    lead.consent_at = datetime.now(UTC) if agreed else None
    lead.consent_source = source if agreed else None
    _activity(
        db,
        lead,
        "consent",
        "Agreed to marketing messages" if agreed else "Marketing consent withdrawn",
        details={"agreed": agreed, "source": source},
        actor=actor,
    )


# --- Leads -----------------------------------------------------------------------------------


@router.get("/leads", response_model=list[LeadOut])
def list_leads(
    stage: Literal[LEAD_STAGES] | None = None,  # type: ignore[valid-type]
    q: str | None = Query(None, max_length=100),
    due: bool = False,
    limit: int = Query(200, ge=1, le=500),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    stmt = select(Lead).where(Lead.workspace_id == tenant.workspace.id)
    if stage:
        stmt = stmt.where(Lead.stage == stage)
    if q:
        like = "%" + q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        stmt = stmt.where(
            or_(
                Lead.name.ilike(like),
                Lead.email.ilike(like),
                Lead.phone.ilike(like),
                Lead.company.ilike(like),
            )
        )
    if due:
        stmt = stmt.where(Lead.next_follow_up <= date.today(), Lead.stage.in_(OPEN_STAGES))
    return list(db.scalars(stmt.order_by(Lead.updated_at.desc()).limit(limit)))


@router.get("/leads/summary")
def leads_summary(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    ws = tenant.workspace.id
    by_stage = dict(
        db.execute(
            select(Lead.stage, func.count()).where(Lead.workspace_id == ws).group_by(Lead.stage)
        ).all()
    )
    open_value = db.execute(
        select(Lead.currency, func.sum(Lead.value))
        .where(Lead.workspace_id == ws, Lead.stage.in_(OPEN_STAGES), Lead.value.is_not(None))
        .group_by(Lead.currency)
    ).all()
    due = db.scalar(
        select(func.count())
        .select_from(Lead)
        .where(
            Lead.workspace_id == ws,
            Lead.next_follow_up <= date.today(),
            Lead.stage.in_(OPEN_STAGES),
        )
    )
    return {
        "by_stage": {s: by_stage.get(s, 0) for s in LEAD_STAGES},
        "open_value": {c or "": str(v) for c, v in open_value},
        "follow_ups_due": due,
    }


@router.post("/leads", response_model=LeadOut, status_code=201)
def create_lead(
    body: LeadIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    fields = body.model_dump(exclude_unset=True)
    if not fields.get("name"):
        raise HTTPException(422, "Name is required")
    if not (fields.get("email") or fields.get("phone") or fields.get("linkedin_url")):
        raise HTTPException(422, "Add an email, a phone number or a LinkedIn link")
    lead = Lead(
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        name=fields.pop("name"),
        source=fields.pop("source", "manual"),
        stage="new",
        interest="",
        tags=[],
        owner_user_id=tenant.user.id,
    )
    db.add(lead)
    _apply(db, tenant, lead, fields)
    db.flush()
    _audit(db, tenant, "lead.created", lead.id, {"source": lead.source})
    out = LeadOut.model_validate(lead)
    db.commit()
    return out


@router.get("/leads/export.csv")
def export_leads(tenant=Depends(require_permission("org.manage")), db: Session = Depends(get_db)):
    cols = [
        "name",
        "email",
        "phone",
        "company",
        "job_title",
        "linkedin_url",
        "source",
        "stage",
        "interest",
        "value",
        "currency",
        "tags",
        "next_follow_up",
        "marketing_consent",
        "created_at",
    ]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(cols)
    for lead in db.scalars(
        select(Lead).where(Lead.workspace_id == tenant.workspace.id).order_by(Lead.created_at)
    ):
        row = []
        for c in cols:
            v = getattr(lead, c)
            v = ";".join(v) if isinstance(v, list) else ("" if v is None else str(v))
            # Stop spreadsheet apps from running a cell as a formula (CSV injection).
            if v[:1] in ("=", "+", "-", "@", "\t", "\r"):
                v = "'" + v
            row.append(v)
        w.writerow(row)
    _audit(db, tenant, "lead.exported", tenant.workspace.id)
    db.commit()
    return Response(
        buf.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="leads.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.post("/leads/import")
def import_leads(
    file: UploadFile = File(...),
    tenant=Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    raw = file.file.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024:
        raise HTTPException(413, "File is too big (max 2 MB)")
    try:
        text_ = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise HTTPException(400, "Save the file as CSV (UTF-8)") from None
    reader = csv.DictReader(io.StringIO(text_))
    if not reader.fieldnames or "name" not in [h.strip().lower() for h in reader.fieldnames]:
        raise HTTPException(400, "The first row must have column names, including 'name'")
    created, skipped, errors = 0, 0, []
    for n, row in enumerate(reader, start=2):
        if n - 1 > MAX_IMPORT_ROWS:
            errors.append(f"Stopped after {MAX_IMPORT_ROWS} rows")
            break
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in row.items()}
        data = {k: row.get(k) or None for k in ("name", "email", "phone", "company", "interest")}
        consent = (row.get("consent") or row.get("marketing_consent") or "").lower() in (
            "yes",
            "y",
            "true",
            "1",
        )
        tags = [t.strip()[:40] for t in (row.get("tags") or "").replace(",", ";").split(";")]
        tags = list(dict.fromkeys(t for t in tags if t))[:10]
        stage = row.get("stage") or "new"
        if stage not in LEAD_STAGES:
            stage = "new"
        try:
            value = Decimal(row["value"]) if row.get("value") else None
        except InvalidOperation:
            value = None
        try:
            checked = LeadIn(
                **{k: v for k, v in data.items() if v},
                stage=stage,
                value=value,
                currency=row.get("currency") or None,
            )
        except Exception:
            errors.append(f"Row {n}: not valid")
            continue
        if not checked.name or not (checked.email or checked.phone):
            skipped += 1
            continue
        dup = db.scalar(
            select(Lead.id)
            .where(
                Lead.workspace_id == tenant.workspace.id,
                or_(
                    Lead.email == checked.email if checked.email else False,
                    Lead.phone == checked.phone if checked.phone else False,
                ),
            )
            .limit(1)
        )
        if dup:
            skipped += 1
            continue
        lead = Lead(
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            name=checked.name,
            email=checked.email,
            phone=checked.phone,
            company=checked.company,
            source="import",
            stage=stage,
            interest=checked.interest or "",
            value=checked.value,
            currency=checked.currency if checked.value is not None else None,
            tags=tags,
            owner_user_id=tenant.user.id,
        )
        if lead.value is not None and (not lead.currency or lead.currency not in CURRENCIES):
            lead.value, lead.currency = None, None
        db.add(lead)
        if consent:
            db.flush()  # the consent record needs the lead's id
            _record_consent(db, lead, True, "import", actor=tenant.user.id)
        created += 1
    db.flush()
    _audit(db, tenant, "lead.imported", tenant.workspace.id, {"created": created})
    db.commit()
    return {"created": created, "skipped": skipped, "errors": errors[:20]}


@router.get("/leads/{lead_id}")
def get_lead(
    lead_id: uuid.UUID, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    lead = _lead(db, tenant, lead_id)
    acts = db.scalars(
        select(LeadActivity)
        .where(LeadActivity.lead_id == lead.id)
        .order_by(LeadActivity.created_at.desc())
        .limit(200)
    )
    from app.modules.messaging.router import lead_blocked

    return {
        "lead": LeadOut.model_validate(lead).model_dump(mode="json"),
        "activities": [ActivityOut.model_validate(a).model_dump(mode="json") for a in acts],
        "do_not_contact": lead_blocked(db, lead),
    }


@router.patch("/leads/{lead_id}", response_model=LeadOut)
def update_lead(
    lead_id: uuid.UUID,
    body: LeadIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    lead = _lead(db, tenant, lead_id)
    fields = body.model_dump(exclude_unset=True)
    if "name" in fields and not fields["name"]:
        raise HTTPException(422, "Name is required")
    _apply(db, tenant, lead, fields)
    if not (lead.email or lead.phone or lead.linkedin_url):
        raise HTTPException(422, "Keep an email, a phone number or a LinkedIn link")
    db.flush()
    _audit(db, tenant, "lead.updated", lead.id, {"fields": sorted(fields)})
    out = LeadOut.model_validate(lead)
    db.commit()
    return out


@router.post("/leads/{lead_id}/activities", response_model=ActivityOut, status_code=201)
def add_activity(
    lead_id: uuid.UUID,
    body: ActivityIn,
    tenant=Depends(require_permission("content.create")),
    db: Session = Depends(get_db),
):
    lead = _lead(db, tenant, lead_id)
    act = LeadActivity(
        organization_id=lead.organization_id,
        workspace_id=lead.workspace_id,
        lead_id=lead.id,
        kind=body.kind,
        body=body.body,
        details={},
        actor_user_id=tenant.user.id,
    )
    db.add(act)
    lead.updated_at = datetime.now(UTC)
    db.flush()
    out = ActivityOut.model_validate(act)
    db.commit()
    return out


@router.delete("/leads/{lead_id}", status_code=204)
def delete_lead(
    lead_id: uuid.UUID,
    tenant=Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
):
    lead = _lead(db, tenant, lead_id)
    _audit(db, tenant, "lead.deleted", lead.id)  # no personal data in the audit log
    db.delete(lead)
    db.commit()
    return Response(status_code=204)


@router.post("/leads/{lead_id}/ai-follow-up", status_code=202)
def ai_follow_up(
    lead_id: uuid.UUID,
    tenant=Depends(require_permission("agents.run")),
    db: Session = Depends(get_db),
):
    """Ask the Lead & CRM Assistant for follow-up messages for this lead."""
    from app.ai import jobs
    from app.ai.router import JobOut, _require_ai

    lead = _lead(db, tenant, lead_id)
    _require_ai(db)
    recent = db.scalars(
        select(LeadActivity.body)
        .where(LeadActivity.lead_id == lead.id, LeadActivity.body != "")
        .order_by(LeadActivity.created_at.desc())
        .limit(3)
    ).all()
    situation = (
        f"Customer first name: {lead.name.split()[0]}. Stage: {lead.stage}. "
        f"Came from: {lead.source}. Interested in: {lead.interest or 'not stated'}. "
        + (f"Latest notes: {' | '.join(recent)}" if recent else "")
    )[:1000]
    job = jobs.enqueue(
        db,
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        user_id=tenant.user.id,
        kind="employee_task",
        payload={
            "employee": "crm",
            "task": "follow_up_messages",
            "inputs": {"situation": situation},
        },
        employee="crm",
        task_type="follow_up_messages",
    )
    out = JobOut.model_validate(job)
    db.commit()
    return out


# --- Lead form (settings) ------------------------------------------------------------------


class FormIn(_In):
    title: Text(200, 1) | None = None
    intro: Text(1000) | None = None
    thank_you: Text(500) | None = None
    enabled: bool | None = None


def _form_out(form: LeadForm, token: str | None = None) -> dict:
    out = {
        "title": form.title,
        "intro": form.intro,
        "thank_you": form.thank_you,
        "enabled": form.enabled,
        "token_hint": form.token_hint,
    }
    if token:  # shown once: only the digest is stored
        out["url"] = f"{get_settings().app_base_url.rstrip('/')}/f/{token}"
        out["token"] = token
    return out


def _new_route(db: Session, form: LeadForm) -> str:
    token = new_token()
    form.token_digest = token_digest(token)
    form.token_hint = token[:6]
    db.add(
        LeadFormRoute(
            token_digest=form.token_digest, organization_id=form.organization_id, form_id=form.id
        )
    )
    return token


@router.get("/lead-form")
def get_form(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    form = db.scalar(select(LeadForm).where(LeadForm.workspace_id == tenant.workspace.id))
    return _form_out(form) if form else None


@router.put("/lead-form")
def save_form(
    body: FormIn, tenant=Depends(require_permission("org.manage")), db: Session = Depends(get_db)
):
    form = db.scalar(select(LeadForm).where(LeadForm.workspace_id == tenant.workspace.id))
    token = None
    if form is None:
        form = LeadForm(
            id=uuid.uuid4(),
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            title="Contact us",
            intro="Tell us what you need and we will get back to you.",
            thank_you="Thank you! We will contact you soon.",
            enabled=True,
            token_digest="",
            token_hint="",
        )
        db.add(form)
        db.flush()
        token = _new_route(db, form)
    for k, v in body.model_dump(exclude_unset=True).items():
        if v is not None:
            setattr(form, k, v)
    db.flush()
    _audit(db, tenant, "lead_form.saved", form.id)
    out = _form_out(form, token)
    db.commit()
    return out


@router.post("/lead-form/new-address")
def rotate_form(tenant=Depends(require_permission("org.manage")), db: Session = Depends(get_db)):
    form = db.scalar(select(LeadForm).where(LeadForm.workspace_id == tenant.workspace.id))
    if form is None:
        raise HTTPException(404, "Create the form first")
    db.query(LeadFormRoute).filter(LeadFormRoute.form_id == form.id).delete()
    token = _new_route(db, form)
    db.flush()
    _audit(db, tenant, "lead_form.address_changed", form.id)
    out = _form_out(form, token)
    db.commit()
    return out


# --- Public lead form (no login) -----------------------------------------------------------


class PublicLeadIn(_In):
    name: Text(200, 1)
    email: EmailStr | None = None
    phone: Phone | None = None
    message: Text(2000) = ""
    consent: bool = False
    website: str = Field("", max_length=200)  # honeypot: people never fill this in


def _public_form(db: Session, token: str) -> LeadForm:
    if not (20 <= len(token) <= 100):
        raise HTTPException(404, "This form is not available")
    route = db.get(LeadFormRoute, token_digest(token))
    if route is None:
        raise HTTPException(404, "This form is not available")
    set_tenant_context(db, route.organization_id, None)
    form = db.get(LeadForm, route.form_id)
    if form is None or not form.enabled or form.token_digest != route.token_digest:
        raise HTTPException(404, "This form is not available")
    return form


@router.get("/public/forms/{token}")
def public_form(token: str, db: Session = Depends(get_db)):
    from app.modules.organizations.models import Workspace

    form = _public_form(db, token)
    ws = db.get(Workspace, form.workspace_id)
    return {"business": ws.name if ws else "", "title": form.title, "intro": form.intro}


@router.post("/public/forms/{token}", status_code=201)
def submit_public_form(
    token: str, body: PublicLeadIn, request: Request, db: Session = Depends(get_db)
):
    ip = client_ip(request) or "unknown"
    try:
        rate_limit.hit("lead_form_ip", ip, limit=10, window_seconds=3600)
        rate_limit.hit("lead_form_token", token_digest(token)[:32], limit=200, window_seconds=3600)
    except rate_limit.RateLimited as exc:
        raise HTTPException(
            429,
            "Too many messages. Please try again later.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc
    form = _public_form(db, token)
    if body.website:  # a bot filled the hidden field: pretend success, save nothing
        return {"message": form.thank_you}
    if not body.email and not body.phone:
        raise HTTPException(422, "Please add your email or phone number")
    lead = Lead(
        organization_id=form.organization_id,
        workspace_id=form.workspace_id,
        name=body.name,
        email=body.email,
        phone=body.phone,
        source="web_form",
        stage="new",
        interest=body.message,
        tags=[],
        marketing_consent=body.consent,
        consent_at=datetime.now(UTC) if body.consent else None,
        consent_source="web_form" if body.consent else None,
    )
    db.add(lead)
    db.flush()
    _activity(
        db,
        lead,
        "form",
        body.message,
        details={"consent": body.consent, "consent_at": datetime.now(UTC).isoformat()},
    )
    db.commit()
    return {"message": form.thank_you}
