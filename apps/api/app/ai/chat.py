"""Team Chat: the owner writes one instruction; the right AI employees act on it.

- No @name: Ade, the Marketing Director, answers and hands work to the team.
- @name (e.g. @Amaka, @Content Writer, @seo): those employees answer and take the work.

The answer runs as a background job ("chat_turn") so the page never waits on the AI.
The reply turns the instruction into normal AI-employee tasks, checked exactly like the
AI Team pages. Work estimated under the owner's limit starts at once; bigger work becomes
a plan that waits for "Start". Employees only draft: nothing is posted or sent from here.
"""

from __future__ import annotations

import json
import re
import uuid
from datetime import UTC, datetime
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai import employees, gateway
from app.ai import jobs as jobs_mod
from app.ai.chat_models import ChatMessage, ChatSettings, ChatThread
from app.ai.context import BASE_RULES, Scope, brand_context, data_block
from app.ai.jobs import JobInputError, handler
from app.ai.providers import ChatRequest, Message, estimate_tokens

MAX_TASKS_PER_TURN = 5
HISTORY_MESSAGES = 12
PROMPT_TOKENS_GUESS = 3500  # business profile + knowledge + request, for cost estimates
TEAM_WORDS = {"team", "everyone", "all", "director"}


# --- Settings and access -----------------------------------------------------------------


def get_settings_row(db: Session, organization_id, workspace_id) -> ChatSettings:
    row = db.get(ChatSettings, workspace_id)
    if row is None:
        row = ChatSettings(
            workspace_id=workspace_id,
            organization_id=organization_id,
            members_can_chat=False,
            auto_start_limit_usd=Decimal("0.20"),
            blocked_employees=[],
        )
    return row


def is_manager(role_key: str) -> bool:
    return role_key in ("owner", "admin")


def can_chat(role_key: str, permissions: frozenset[str], settings: ChatSettings) -> bool:
    if is_manager(role_key):
        return True
    return bool(settings.members_can_chat) and "agents.run" in permissions


def chat_employees(db: Session, workspace_id, settings: ChatSettings) -> set[str]:
    """Employees that may take orders from the chat: switched on in AI Team, not blocked."""
    from app.ai.tasks import employee_settings

    team = employee_settings(db, workspace_id)
    blocked = set(settings.blocked_employees or [])
    return {
        e.code
        for e in employees.EMPLOYEES
        if e.code not in blocked and (e.code not in team or team[e.code].enabled)
    }


# --- @mentions ---------------------------------------------------------------------------


def _aliases(e: employees.Employee) -> list[str]:
    title = e.title.lower()
    names = {e.name.lower(), e.code, e.code.replace("_", " "), title}
    names |= {title.replace(" ", ""), title.replace(" ", "_"), title.replace(" & ", " and ")}
    return sorted(names, key=len, reverse=True)  # longest first: "content writer" before "content"


def find_mentions(text: str) -> list[str]:
    """Employee codes named with @ in `text`, in the order they appear (no duplicates)."""
    low = text.lower()
    found: list[tuple[int, str]] = []
    for e in employees.EMPLOYEES:
        for alias in _aliases(e):
            m = re.search(r"(?<![\w.])@" + re.escape(alias) + r"(?![\w])", low)
            if m:
                found.append((m.start(), e.code))
                break
    seen, out = set(), []
    for _, code in sorted(found):
        if code not in seen:
            seen.add(code)
            out.append(code)
    return out


# --- Cost estimate -----------------------------------------------------------------------


def estimate_cost(db: Session, tasks: list[tuple[employees.Employee, employees.TaskType]]):
    total = Decimal(0)
    for _, task in tasks:
        route = gateway.resolve_route(db, task.tier)
        total += gateway.cost_of(route, PROMPT_TOKENS_GUESS, task.max_output_tokens)
    return total.quantize(Decimal("0.0001"))


# --- Messages ----------------------------------------------------------------------------


def add_message(db: Session, thread: ChatThread, **values) -> ChatMessage:
    msg = ChatMessage(
        organization_id=thread.organization_id,
        workspace_id=thread.workspace_id,
        thread_id=thread.id,
        **values,
    )
    db.add(msg)
    thread.last_message_at = datetime.now(UTC)
    db.flush()
    return msg


def start_tasks(db: Session, thread: ChatThread, tasks: list[dict], user_id, parent_job_id):
    """Queue checked tasks and post one message per task that follows its job."""
    out = []
    for t in tasks:
        payload = {"employee": t["employee"], "task": t["task"], "inputs": t["inputs"]}
        if t["employee"] == "director":
            payload["delegate"] = False  # the chat already hands out the work
        job = jobs_mod.enqueue(
            db,
            organization_id=thread.organization_id,
            workspace_id=thread.workspace_id,
            user_id=user_id,
            kind="employee_task",
            payload=payload,
            employee=t["employee"],
            task_type=t["task"],
            parent_job_id=parent_job_id,
        )
        out.append(
            add_message(
                db,
                thread,
                role="employee",
                kind="task",
                employee=t["employee"],
                body=t["label"],
                data={"task": t["task"], "inputs": t["inputs"], "why": t.get("why", "")},
                job_id=job.id,
            )
        )
    return out


# --- The chat turn (background job) ------------------------------------------------------


def _catalog(codes: list[str]) -> str:
    lines = []
    for e in employees.EMPLOYEES:
        if e.code not in codes:
            continue
        lines.append(f"{e.code} ({e.name}, {e.title}):")
        for t in e.tasks:
            fields = []
            for f in t.fields:
                kind = f.type
                if f.options:
                    kind = "one of " + "|".join(c for c, _ in f.options)
                elif f.type == "number":
                    kind = f"number {f.minimum}-{f.maximum}"
                fields.append(f"{f.name}{'*' if f.required else ''} ({kind})")
            lines.append(f"  - {t.code}: {t.label}. Inputs: {', '.join(fields) or 'none'}")
    return "\n".join(lines)


def _history(db: Session, thread_id, before: datetime) -> str:
    rows = list(
        db.scalars(
            select(ChatMessage)
            .where(ChatMessage.thread_id == thread_id, ChatMessage.created_at < before)
            .order_by(ChatMessage.created_at.desc())
            .limit(HISTORY_MESSAGES)
        )
    )
    lines = []
    for m in reversed(rows):
        who = (
            "Owner"
            if m.role == "user"
            else (
                employees.BY_CODE[m.employee].name if m.employee in employees.BY_CODE else "System"
            )
        )
        text = m.body
        if m.kind == "task" and m.job_id is not None:
            job = db.get(jobs_mod.AIJob, m.job_id)
            if job is not None and job.output:
                text += " -> result: " + json.dumps(job.output, ensure_ascii=False)[:1500]
            elif job is not None:
                text += f" -> {job.status}"
        lines.append(f"{who}: {text}")
    return "\n".join(lines)


REPLY_SHAPE = {
    "reply": "what you say back to the owner, short and friendly, plain words",
    "tasks": f"list of up to {MAX_TASKS_PER_TURN} objects with keys: employee (code), task "
    "(that employee's task code), inputs (object with that task's input names), why (short)",
}


def _check_tasks(raw, allowed: set[str]) -> tuple[list[dict], list[str]]:
    ok: list[dict] = []
    problems: list[str] = []
    for item in (raw or [])[:MAX_TASKS_PER_TURN]:
        if not isinstance(item, dict):
            continue
        code, task_code = str(item.get("employee", "")), str(item.get("task", ""))
        found = employees.find_task(code, task_code)
        if not found:
            continue
        emp, task = found
        if code not in allowed:
            problems.append(f"{emp.name} ({emp.title}) is not allowed to take chat orders.")
            continue
        inputs = item.get("inputs") if isinstance(item.get("inputs"), dict) else {}
        inputs = {k: v for k, v in inputs.items() if k in {f.name for f in task.fields}}
        try:
            inputs = employees.clean_inputs(task, inputs)
        except ValueError as exc:
            problems.append(f"{emp.name} needs more for '{task.label}': {exc}.")
            continue
        ok.append(
            {
                "employee": code,
                "task": task_code,
                "inputs": inputs,
                "label": f"{task.label}",
                "why": str(item.get("why") or "")[:300],
            }
        )
    return ok, problems


@handler("chat_turn")
def chat_turn(db: Session, scope: Scope, payload: dict, user_id) -> dict:
    from app.ai.tasks import parse_json_object

    try:
        thread_id = uuid.UUID(str(payload["thread_id"]))
        message_id = uuid.UUID(str(payload["message_id"]))
    except (KeyError, ValueError):
        raise JobInputError("Unexpected input") from None
    thread = db.get(ChatThread, thread_id)
    msg = db.get(ChatMessage, message_id)
    if thread is None or msg is None or msg.thread_id != thread.id:
        raise JobInputError("The conversation no longer exists")

    settings = get_settings_row(db, thread.organization_id, thread.workspace_id)
    allowed = chat_employees(db, thread.workspace_id, settings)
    mentions = [c for c in payload.get("mentions") or [] if c in employees.BY_CODE]
    if mentions:
        targets = [c for c in mentions if c in allowed]
        if not targets:
            names = ", ".join(employees.BY_CODE[c].name for c in mentions)
            add_message(
                db,
                thread,
                role="system",
                kind="note",
                body=f"{names} can't take orders from the chat. "
                "An owner can change this in Team Chat settings or AI Employees.",
            )
            return {"reply": "", "tasks": 0}
        speaker = employees.BY_CODE[targets[0]]
        team_codes = targets
        partners = ", ".join(employees.BY_CODE[c].title for c in targets[1:])
        role_text = (
            f"You are {speaker.name}, the {speaker.title}. {speaker.persona}\n"
            + (f"You are working together with: {partners}.\n" if partners else "")
            + "Only give tasks to the employees listed below."
        )
    else:
        speaker = employees.BY_CODE["director"]
        team_codes = [c for c in (e.code for e in employees.EMPLOYEES) if c in allowed]
        role_text = (
            f"You are {speaker.name}, the Marketing Director. You lead the AI marketing team. "
            "Decide which specialists should do the work and give them clear tasks."
        )

    system = (
        BASE_RULES
        + "\n\nYou are talking with the business owner in Team Chat.\n"
        + role_text
        + "\n\nHow to answer:\n"
        "- If the owner asks a question or just talks, answer in 'reply' and give no tasks.\n"
        "- If the owner asks for work, give tasks to the right employees and say in 'reply' "
        "who will do what.\n"
        "- Use only the task codes and input names listed below. If a required input "
        "(marked *) is missing and you cannot take it from the conversation or the "
        "business profile, ask for it in 'reply' instead of guessing.\n"
        "- Use earlier messages to understand words like 'it' or 'the second post'. "
        "Put any earlier text the employee needs into the task's notes or text input.\n"
        f"\nEmployees and their tasks:\n{_catalog(team_codes)}\n\n"
        "Reply with one JSON object only, with exactly these keys:\n"
        + json.dumps(REPLY_SHAPE, indent=2)
    )
    prompt = brand_context(db, scope, query=re.sub(r"[^\w\s]", " ", msg.body)[:200] or None)
    history = _history(db, thread.id, msg.created_at)
    if history:
        prompt += "\n\n" + data_block("conversation so far", history, max_chars=12_000)
    prompt += "\n\n" + data_block("the owner's new message", msg.body)
    prompt += "\n\nReturn the JSON object now."

    result = gateway.complete(
        db,
        gateway.CallContext(
            purpose="chat.turn",
            organization_id=thread.organization_id,
            workspace_id=thread.workspace_id,
            user_id=user_id,
            task_id=scope.task_id,
        ),
        ChatRequest(
            messages=[Message("user", prompt)],
            system=system,
            max_output_tokens=2000,
            temperature=0.5,
        ),
        tier="smart",
    )
    raw = parse_json_object(result.text)
    reply = str(raw.get("reply") or "").strip()[:4000]
    tasks, problems = _check_tasks(raw.get("tasks"), set(team_codes))

    add_message(
        db,
        thread,
        role="employee",
        kind="text",
        employee=speaker.code,
        body=reply
        or (
            "On it."
            if tasks
            else "Sorry, I could not work out what to do. " "Could you say it another way?"
        ),
    )
    if problems:
        add_message(db, thread, role="system", kind="note", body=" ".join(problems)[:2000])
    if tasks:
        pairs = [employees.find_task(t["employee"], t["task"]) for t in tasks]
        estimate = estimate_cost(db, pairs)
        if estimate <= settings.auto_start_limit_usd:
            start_tasks(db, thread, tasks, user_id, scope.task_id)
        else:
            add_message(
                db,
                thread,
                role="employee",
                kind="plan",
                employee=speaker.code,
                status="waiting",
                body=f"This needs {len(tasks)} task(s), about ${estimate} of AI. "
                "Press Start to go ahead.",
                data={"tasks": tasks, "estimate_usd": str(estimate)},
            )
    return {
        "reply": reply[:500],
        "tasks": len(tasks),
        "speaker": speaker.code,
        "tokens": estimate_tokens(reply),
    }
