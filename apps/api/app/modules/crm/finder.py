"""Find new leads with the business's OWN Monid key (Ngozi, the Lead & CRM Assistant).

Flow: the owner describes who they want -> a background job asks Monid (about a minute)
-> the owner sees a preview (name, job, company, place, LinkedIn) -> they tick people ->
only those are saved as leads. Nothing is sent to anyone.

Rules:
- Saved people get source 'found_by_ai' and marketing_consent = false: they never agreed
  to marketing messages, so they must not be added to broadcasts.
- People already in the workspace (same LinkedIn link, or same name and company when there
  is no link) are marked in the preview and skipped when saving.
- After saving, the people who were not ticked are removed from the stored search.
- The Monid key and people's details are never written to logs or the audit log.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import AfterValidator, BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import jobs
from app.ai.context import Scope
from app.ai.jobs import JobInputError, RetryableTaskError, handler
from app.ai.models import AIJob
from app.core.database import get_db
from app.core.deps import TenantContext, require_permission
from app.modules.audit.service import record_event
from app.modules.crm.models import Lead, LeadActivity
from app.modules.integrations import monid

router = APIRouter(prefix="/api/lead-finder", tags=["crm"])

KIND = "find_leads"
EMPLOYEE, TASK = "crm", "find_new_leads"  # shows as Ngozi's work on the AI Team page
PERMISSION = "org.manage"  # same as importing leads


def _one_line(v: str) -> str:
    if any(ord(c) < 32 for c in v):
        raise ValueError("Use one line of plain text")
    return " ".join(v.split())


class SearchIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    description: Annotated[str, Field(max_length=500), AfterValidator(_one_line)]
    limit: int = Field(10, ge=1, le=monid.MAX_PEOPLE)


class SaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    picks: list[int] = Field(min_length=1, max_length=monid.MAX_PEOPLE)


def _monid_account(db: Session, workspace_id):
    from app.modules.integrations.router import monid_account

    return monid_account(db, workspace_id)


def _check_description(text: str) -> None:
    if len(text) < 3:
        raise ValueError("Describe the people you want in a few words")


# --- The background job ----------------------------------------------------------------------


@handler(KIND)
def find_leads(db: Session, scope: Scope, payload: dict, user_id) -> dict:
    from app.modules.integrations.tasks import secret_of

    inputs = payload.get("inputs") if isinstance(payload, dict) else None
    if not isinstance(inputs, dict):
        raise JobInputError("Unexpected input")
    try:
        body = SearchIn.model_validate(inputs)
        _check_description(body.description)
    except ValueError:
        raise JobInputError("Describe the people you want in a few words") from None
    account = _monid_account(db, scope.workspace.id)
    if account is None:
        raise JobInputError("Connect your Monid key in Integrations first.")
    try:
        people = monid.search_people(secret_of(account), body.description, body.limit)
    except monid.MonidError as exc:
        if exc.bad_key:
            account.status, account.last_error = "error", str(exc)[:300]
            db.flush()
        if exc.retry:
            raise RetryableTaskError(str(exc)) from None
        raise JobInputError(str(exc)) from None
    return {"people": people, "found": len(people), "saved": False}


# --- Routes ----------------------------------------------------------------------------------


def _search(db: Session, tenant: TenantContext, job_id: uuid.UUID) -> AIJob:
    job = db.get(AIJob, job_id)
    if job is None or job.workspace_id != tenant.workspace.id or job.kind != KIND:
        raise HTTPException(404, "Search not found")
    return job


def _key(name: str, company: str | None) -> tuple[str, str]:
    return (name.strip().lower(), (company or "").strip().lower())


def _existing(db: Session, workspace_id, people: list[dict]) -> list[uuid.UUID | None]:
    """For each person: the id of a lead in this workspace that is the same person."""
    links = [p["linkedin_url"] for p in people if p.get("linkedin_url")]
    by_link: dict[str, uuid.UUID] = {}
    if links:
        by_link = dict(
            db.execute(
                select(Lead.linkedin_url, Lead.id).where(
                    Lead.workspace_id == workspace_id, Lead.linkedin_url.in_(links)
                )
            ).all()
        )
    names = {p["name"].strip().lower() for p in people if not p.get("linkedin_url")}
    by_name: dict[tuple[str, str], uuid.UUID] = {}
    if names:
        rows = db.execute(
            select(Lead.name, Lead.company, Lead.id).where(
                Lead.workspace_id == workspace_id, func.lower(Lead.name).in_(names)
            )
        ).all()
        by_name = {_key(n, c): i for n, c, i in rows}
    out: list[uuid.UUID | None] = []
    for p in people:
        if p.get("linkedin_url"):
            out.append(by_link.get(p["linkedin_url"]))
        else:
            out.append(by_name.get(_key(p["name"], p.get("company"))))
    return out


def _search_out(db: Session, job: AIJob) -> dict:
    output = job.output or {}
    people = list(output.get("people") or [])
    saved = bool(output.get("saved"))
    existing = _existing(db, job.workspace_id, people) if people else []
    inputs = (job.input or {}).get("inputs") or {}
    return {
        "id": str(job.id),
        "status": job.status,
        "error": job.error,
        "description": inputs.get("description", ""),
        "limit": inputs.get("limit"),
        "created_at": job.created_at.isoformat(),
        "finished_at": job.finished_at.isoformat() if job.finished_at else None,
        "saved": saved,
        "people": [
            p
            | {
                "index": i,
                "lead_id": str(p.get("lead_id") or existing[i] or "") or None,
                "already_saved": bool(p.get("lead_id") or existing[i]),
            }
            for i, p in enumerate(people)
        ],
    }


@router.get("")
def finder_overview(tenant=Depends(require_permission(PERMISSION)), db: Session = Depends(get_db)):
    """Is a Monid key connected, and the last searches (newest first)."""
    account = _monid_account(db, tenant.workspace.id)
    recent = db.scalars(
        select(AIJob)
        .where(AIJob.workspace_id == tenant.workspace.id, AIJob.kind == KIND)
        .order_by(AIJob.created_at.desc())
        .limit(10)
    ).all()
    return {
        "connected": account is not None,
        "key_status": account.status if account else None,
        "key_error": account.last_error if account else None,
        "searches": [
            {
                "id": str(j.id),
                "status": j.status,
                "description": ((j.input or {}).get("inputs") or {}).get("description", ""),
                "found": (j.output or {}).get("found"),
                "saved": bool((j.output or {}).get("saved")),
                "created_at": j.created_at.isoformat(),
            }
            for j in recent
        ],
    }


@router.post("/searches", status_code=202)
def start_search(
    body: SearchIn,
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    try:
        _check_description(body.description)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    account = _monid_account(db, tenant.workspace.id)
    if account is None:
        raise HTTPException(400, "Connect your Monid key in Integrations first.")
    if account.status != "active":
        raise HTTPException(400, "Your Monid key needs checking in Integrations.")
    busy = db.scalar(
        select(AIJob.id).where(
            AIJob.workspace_id == tenant.workspace.id,
            AIJob.kind == KIND,
            AIJob.status.in_(("queued", "running")),
        )
    )
    if busy:
        raise HTTPException(409, "A search is already running. Wait for it to finish.")
    job = jobs.enqueue(
        db,
        organization_id=tenant.organization.id,
        workspace_id=tenant.workspace.id,
        user_id=tenant.user.id,
        kind=KIND,
        payload={"inputs": {"description": body.description, "limit": body.limit}},
        employee=EMPLOYEE,
        task_type=TASK,
    )
    record_event(
        db,
        action="lead_finder.searched",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="ai_job",
        target_id=str(job.id),
        details={"limit": body.limit},
    )
    db.commit()
    return _search_out(db, job)


@router.get("/searches/{job_id}")
def get_search(
    job_id: uuid.UUID,
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    return _search_out(db, _search(db, tenant, job_id))


@router.post("/searches/{job_id}/save")
def save_people(
    job_id: uuid.UUID,
    body: SaveIn,
    tenant=Depends(require_permission(PERMISSION)),
    db: Session = Depends(get_db),
):
    """Save the ticked people as new leads. Can be done once per search."""
    job = db.scalar(
        select(AIJob)
        .where(AIJob.id == job_id, AIJob.workspace_id == tenant.workspace.id, AIJob.kind == KIND)
        .with_for_update()
    )
    if job is None:
        raise HTTPException(404, "Search not found")
    if job.status != "succeeded":
        raise HTTPException(409, "This search has not finished.")
    output = dict(job.output or {})
    if output.get("saved"):
        raise HTTPException(409, "The people from this search were already saved.")
    people = list(output.get("people") or [])
    picks = sorted(set(body.picks))
    if any(i < 0 or i >= len(people) for i in picks):
        raise HTTPException(422, "Pick people from this search's list")

    chosen = [people[i] for i in picks]
    existing = _existing(db, tenant.workspace.id, chosen)
    description = ((job.input or {}).get("inputs") or {}).get("description", "")
    kept, seen = [], set()
    created = skipped = 0
    for person, dup in zip(chosen, existing, strict=True):
        same = person.get("linkedin_url") or _key(person["name"], person.get("company"))
        if dup or same in seen:
            skipped += 1
            kept.append(person | {"lead_id": str(dup) if dup else None})
            continue
        seen.add(same)
        lead = Lead(
            organization_id=tenant.organization.id,
            workspace_id=tenant.workspace.id,
            name=person["name"],
            company=person.get("company"),
            job_title=person.get("title"),
            linkedin_url=person.get("linkedin_url"),
            source="found_by_ai",
            stage="new",
            interest="",
            tags=[],
            marketing_consent=False,
            owner_user_id=tenant.user.id,
        )
        db.add(lead)
        db.flush()
        note = f"Found with Monid. Search: {description}"
        if person.get("location"):
            note += f"\nLocation: {person['location']}"
        db.add(
            LeadActivity(
                organization_id=lead.organization_id,
                workspace_id=lead.workspace_id,
                lead_id=lead.id,
                kind="note",
                body=note[:4000],
                details={"search_id": str(job.id)},
                actor_user_id=tenant.user.id,
            )
        )
        created += 1
        kept.append(person | {"lead_id": str(lead.id)})

    # Keep only the people the owner chose; the rest of the list is not stored any longer.
    output.update(people=kept, saved=True, saved_at=datetime.now(UTC).isoformat())
    job.output = output
    record_event(
        db,
        action="lead_finder.saved",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="ai_job",
        target_id=str(job.id),
        details={"created": created, "skipped": skipped},  # counts only, no people's details
    )
    db.commit()
    return {"created": created, "skipped": skipped}
