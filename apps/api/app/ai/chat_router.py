"""Team Chat endpoints.

Access:
- Owners and admins can always chat; members only when the owner allows it; viewers never.
- Each person sees their own chats. Owners and admins can also read everyone's chats.
- Only the person who started a chat can write in it.
- Settings (who can chat, which employees take chat orders, auto-start limit): owners/admins.
"""

import uuid
from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.ai import chat, employees, jobs
from app.ai import tasks as _tasks  # noqa: F401  (registers job handlers)
from app.ai.chat_models import ChatMessage, ChatSettings, ChatThread
from app.ai.models import AIJob
from app.ai.router import MAX_ACTIVE_PER_WORKSPACE, _require_ai
from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant
from app.modules.audit.service import record_event
from app.modules.identity.models import User

router = APIRouter(prefix="/api/chat", tags=["team chat"])

MAX_THREADS_LISTED = 100


# --- Schemas -----------------------------------------------------------------------------


class SettingsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    members_can_chat: bool | None = None
    auto_start_limit_usd: Decimal | None = Field(None, ge=0, le=5, decimal_places=2)
    blocked_employees: list[str] | None = Field(None, max_length=20)


class ThreadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: str = Field("", max_length=120)


class MessageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    text: str = Field(min_length=1, max_length=2000)


class ThreadOut(BaseModel):
    id: uuid.UUID
    title: str
    owner_name: str | None
    mine: bool
    last_message_at: datetime
    created_at: datetime


class JobBrief(BaseModel):
    id: uuid.UUID
    status: str
    output: dict | None
    error: str | None
    employee: str | None
    task_type: str | None
    created_at: datetime
    finished_at: datetime | None


class MessageOut(BaseModel):
    id: uuid.UUID
    role: str
    kind: str
    employee: str | None
    employee_name: str | None
    body: str
    data: dict
    status: str | None
    created_at: datetime
    job: JobBrief | None


class ThreadView(BaseModel):
    thread: ThreadOut
    messages: list[MessageOut]
    can_write: bool
    thinking: bool  # a reply is being prepared


# --- Helpers -----------------------------------------------------------------------------


def _ws(tenant: TenantContext):
    if tenant.workspace is None:
        raise HTTPException(409, "Choose a workspace first")
    return tenant.workspace


def _settings(db: Session, tenant: TenantContext) -> ChatSettings:
    return chat.get_settings_row(db, tenant.organization.id, _ws(tenant).id)


def _require_chat(db: Session, tenant: TenantContext) -> ChatSettings:
    s = _settings(db, tenant)
    if tenant.is_support or not chat.can_chat(tenant.role_key, tenant.permissions, s):
        raise HTTPException(403, "You don't have access to Team Chat. Ask the owner.")
    return s


def _thread(db: Session, tenant: TenantContext, thread_id: uuid.UUID) -> ChatThread:
    t = db.get(ChatThread, thread_id)
    if t is None or t.workspace_id != _ws(tenant).id:
        raise HTTPException(404, "Chat not found")
    if t.owner_user_id != tenant.user.id and not chat.is_manager(tenant.role_key):
        raise HTTPException(404, "Chat not found")
    return t


def _own_thread(db: Session, tenant: TenantContext, thread_id: uuid.UUID) -> ChatThread:
    t = _thread(db, tenant, thread_id)
    if t.owner_user_id != tenant.user.id:
        raise HTTPException(403, "Only the person who started this chat can write in it")
    return t


def _thread_out(db: Session, t: ChatThread, me: uuid.UUID) -> ThreadOut:
    owner = db.get(User, t.owner_user_id) if t.owner_user_id else None
    return ThreadOut(
        id=t.id,
        title=t.title,
        owner_name=owner.full_name if owner else None,
        mine=t.owner_user_id == me,
        last_message_at=t.last_message_at,
        created_at=t.created_at,
    )


def _message_out(m: ChatMessage, job: AIJob | None) -> MessageOut:
    emp = employees.BY_CODE.get(m.employee or "")
    return MessageOut(
        id=m.id,
        role=m.role,
        kind=m.kind,
        employee=m.employee,
        employee_name=f"{emp.name} · {emp.title}" if emp else None,
        body=m.body,
        data=m.data or {},
        status=m.status,
        created_at=m.created_at,
        job=JobBrief.model_validate(job, from_attributes=True)
        if job is not None and (m.kind == "task" or m.role == "user")
        else None,
    )


def _active_jobs(db: Session, workspace_id) -> int:
    return (
        db.scalar(
            select(func.count())
            .select_from(AIJob)
            .where(AIJob.workspace_id == workspace_id, AIJob.status.in_(("queued", "running")))
        )
        or 0
    )


def _thinking(db: Session, thread: ChatThread) -> bool:
    return bool(
        db.scalar(
            select(func.count())
            .select_from(ChatMessage)
            .join(AIJob, AIJob.id == ChatMessage.job_id)
            .where(
                ChatMessage.thread_id == thread.id,
                ChatMessage.role == "user",
                AIJob.status.in_(("queued", "running")),
            )
        )
    )


def _view(db: Session, tenant: TenantContext, t: ChatThread, after: datetime | None):
    q = select(ChatMessage).where(ChatMessage.thread_id == t.id)
    if after is not None:
        q = q.where(ChatMessage.created_at > after)
    msgs = list(db.scalars(q.order_by(ChatMessage.created_at, ChatMessage.id).limit(300)))
    # Task messages carry live job status, so always return those even if older than `after`.
    if after is not None:
        live = db.scalars(
            select(ChatMessage)
            .join(AIJob, AIJob.id == ChatMessage.job_id)
            .where(
                ChatMessage.thread_id == t.id,
                ChatMessage.created_at <= after,
                (ChatMessage.kind == "task") | (ChatMessage.role == "user"),
                (AIJob.status.in_(("queued", "running"))) | (AIJob.finished_at > after),
            )
        )
        msgs = list(live) + msgs
    ids = [m.job_id for m in msgs if m.job_id]
    jobs_by_id = (
        {j.id: j for j in db.scalars(select(AIJob).where(AIJob.id.in_(ids)))} if ids else {}
    )
    settings = _settings(db, tenant)
    return ThreadView(
        thread=_thread_out(db, t, tenant.user.id),
        messages=[_message_out(m, jobs_by_id.get(m.job_id)) for m in msgs],
        can_write=t.owner_user_id == tenant.user.id
        and not tenant.is_support
        and chat.can_chat(tenant.role_key, tenant.permissions, settings),
        thinking=_thinking(db, t),
    )


# --- Settings ----------------------------------------------------------------------------


@router.get("/settings")
def get_settings(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    s = _settings(db, tenant)
    allowed = chat.chat_employees(db, _ws(tenant).id, s)
    from app.ai.tasks import employee_settings

    team = employee_settings(db, _ws(tenant).id)
    return {
        "can_chat": not tenant.is_support and chat.can_chat(tenant.role_key, tenant.permissions, s),
        "can_manage": chat.is_manager(tenant.role_key) and not tenant.is_support,
        "members_can_chat": s.members_can_chat,
        "auto_start_limit_usd": str(s.auto_start_limit_usd),
        "blocked_employees": list(s.blocked_employees or []),
        "employees": [
            {
                "code": e.code,
                "name": e.name,
                "title": e.title,
                "team_enabled": e.code not in team or team[e.code].enabled,
                "chat_allowed": e.code in allowed,
            }
            for e in employees.EMPLOYEES
        ],
    }


@router.put("/settings")
def update_settings(
    body: SettingsIn, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    if not chat.is_manager(tenant.role_key) or tenant.is_support:
        raise HTTPException(403, "Only the owner or an admin can change Team Chat settings")
    s = _settings(db, tenant)
    if body.members_can_chat is not None:
        s.members_can_chat = body.members_can_chat
    if body.auto_start_limit_usd is not None:
        s.auto_start_limit_usd = body.auto_start_limit_usd
    if body.blocked_employees is not None:
        unknown = [c for c in body.blocked_employees if c not in employees.BY_CODE]
        if unknown:
            raise HTTPException(422, f"Unknown AI employee: {unknown[0]}")
        s.blocked_employees = sorted(set(body.blocked_employees))
    db.add(s)
    db.flush()
    record_event(
        db,
        action="chat.settings_updated",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="workspace",
        target_id=str(s.workspace_id),
        details={
            "members_can_chat": s.members_can_chat,
            "auto_start_limit_usd": str(s.auto_start_limit_usd),
            "blocked_employees": s.blocked_employees,
        },
    )
    db.commit()
    return get_settings(tenant, db)


# --- Threads -----------------------------------------------------------------------------


@router.get("/threads", response_model=list[ThreadOut])
def list_threads(
    everyone: bool = Query(False, description="Owners/admins: include other people's chats"),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    q = select(ChatThread).where(ChatThread.workspace_id == _ws(tenant).id)
    if not (everyone and chat.is_manager(tenant.role_key)):
        q = q.where(ChatThread.owner_user_id == tenant.user.id)
    rows = db.scalars(q.order_by(ChatThread.last_message_at.desc()).limit(MAX_THREADS_LISTED))
    return [_thread_out(db, t, tenant.user.id) for t in rows]


@router.post("/threads", response_model=ThreadOut, status_code=201)
def create_thread(
    body: ThreadIn, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    _require_chat(db, tenant)
    t = ChatThread(
        organization_id=tenant.organization.id,
        workspace_id=_ws(tenant).id,
        owner_user_id=tenant.user.id,
        title=body.title.strip() or "New chat",
    )
    db.add(t)
    db.flush()
    out = _thread_out(db, t, tenant.user.id)
    db.commit()
    return out


@router.patch("/threads/{thread_id}", response_model=ThreadOut)
def rename_thread(
    thread_id: uuid.UUID,
    body: ThreadIn,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    t = _own_thread(db, tenant, thread_id)
    if not body.title.strip():
        raise HTTPException(422, "Give the chat a name")
    t.title = body.title.strip()
    db.flush()
    out = _thread_out(db, t, tenant.user.id)
    db.commit()
    return out


@router.delete("/threads/{thread_id}", status_code=204)
def delete_thread(
    thread_id: uuid.UUID, tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
):
    t = _thread(db, tenant, thread_id)
    if t.owner_user_id != tenant.user.id and not chat.is_manager(tenant.role_key):
        raise HTTPException(403, "You can't delete this chat")
    # Work already handed out keeps running; it stays on the Tasks page.
    record_event(
        db,
        action="chat.thread_deleted",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="chat_thread",
        target_id=str(t.id),
        details={"title": t.title},
    )
    db.delete(t)
    db.commit()


@router.get("/threads/{thread_id}", response_model=ThreadView)
def read_thread(
    thread_id: uuid.UUID,
    after: datetime | None = Query(None, description="Only messages after this time (polling)"),
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    return _view(db, tenant, _thread(db, tenant, thread_id), after)


# --- Messages ----------------------------------------------------------------------------


@router.post("/threads/{thread_id}/messages", response_model=ThreadView, status_code=201)
def send_message(
    thread_id: uuid.UUID,
    body: MessageIn,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    _require_chat(db, tenant)
    t = _own_thread(db, tenant, thread_id)
    text = body.text.strip()
    if not text:
        raise HTTPException(422, "Write a message first")
    _require_ai(db)
    if _thinking(db, t):
        raise HTTPException(409, "Wait for the reply to your last message first.")
    if _active_jobs(db, t.workspace_id) >= MAX_ACTIVE_PER_WORKSPACE:
        raise HTTPException(429, "Your AI team is busy. Wait for some tasks to finish.")
    mentions = chat.find_mentions(text)
    first = (
        db.scalar(
            select(func.count()).select_from(ChatMessage).where(ChatMessage.thread_id == t.id)
        )
        == 0
    )
    msg = chat.add_message(
        db,
        t,
        role="user",
        kind="text",
        author_user_id=tenant.user.id,
        body=text,
        data={"mentions": mentions},
    )
    if first and t.title == "New chat":
        t.title = text[:60] + ("…" if len(text) > 60 else "")
    job = jobs.enqueue(
        db,
        organization_id=t.organization_id,
        workspace_id=t.workspace_id,
        user_id=tenant.user.id,
        kind="chat_turn",
        payload={"thread_id": str(t.id), "message_id": str(msg.id), "mentions": mentions},
    )
    msg.job_id = job.id
    db.flush()
    record_event(
        db,
        action="chat.message_sent",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="chat_thread",
        target_id=str(t.id),
        details={"length": len(text), "mentions": mentions},
    )
    out = _view(db, tenant, t, None)
    db.commit()
    return out


def _message(db: Session, tenant: TenantContext, message_id: uuid.UUID):
    m = db.get(ChatMessage, message_id)
    if m is None:
        raise HTTPException(404, "Message not found")
    t = _own_thread(db, tenant, m.thread_id)
    return m, t


@router.post("/messages/{message_id}/start", response_model=ThreadView)
def start_plan(
    message_id: uuid.UUID,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    s = _require_chat(db, tenant)
    m, t = _message(db, tenant, message_id)
    if m.kind != "plan" or m.status != "waiting":
        raise HTTPException(409, "This plan has already been started or cancelled")
    _require_ai(db)
    allowed = chat.chat_employees(db, t.workspace_id, s)
    tasks = [x for x in (m.data or {}).get("tasks", []) if x.get("employee") in allowed]
    if not tasks:
        raise HTTPException(409, "None of these employees can take chat orders now")
    if _active_jobs(db, t.workspace_id) + len(tasks) > MAX_ACTIVE_PER_WORKSPACE:
        raise HTTPException(429, "Your AI team is busy. Wait for some tasks to finish.")
    m.status = "started"
    chat.start_tasks(db, t, tasks, tenant.user.id, None)
    record_event(
        db,
        action="chat.plan_started",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="chat_message",
        target_id=str(m.id),
        details={"tasks": len(tasks), "estimate_usd": (m.data or {}).get("estimate_usd")},
    )
    out = _view(db, tenant, t, None)
    db.commit()
    return out


@router.post("/messages/{message_id}/cancel", response_model=ThreadView)
def cancel_message(
    message_id: uuid.UUID,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
):
    m, t = _message(db, tenant, message_id)
    if m.kind == "plan":
        if m.status != "waiting":
            raise HTTPException(409, "This plan has already been started or cancelled")
        m.status = "cancelled"
    elif m.job_id is not None:
        job = db.get(AIJob, m.job_id)
        if job is None or job.status not in ("queued", "running"):
            raise HTTPException(409, "This work has already finished")
        jobs.cancel(db, job)
    else:
        raise HTTPException(409, "Nothing to cancel here")
    db.flush()
    record_event(
        db,
        action="chat.cancelled",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="chat_message",
        target_id=str(m.id),
        details={"kind": m.kind},
    )
    out = _view(db, tenant, t, None)
    db.commit()
    return out
