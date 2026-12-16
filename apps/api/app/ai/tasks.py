"""AI tasks (job handlers). Phase 3 ships one, to prove the whole path end to end:
the Brand Manager reviews the brand and suggests improvements. Phase 4 adds the AI employees."""

from __future__ import annotations

import json

from sqlalchemy.orm import Session

from app.ai import gateway
from app.ai.context import BASE_RULES, Scope, brand_context, data_block
from app.ai.jobs import JobInputError, RetryableTaskError, handler
from app.ai.providers import ChatRequest, Message

BRAND_REVIEW_SHAPE = {
    "tagline_options": "list of 3 short taglines (max 8 words each)",
    "mission": "one or two sentences",
    "positioning": "one or two sentences on what makes them different",
    "values": "list of 3 to 5 single words or short phrases",
    "tone_do": "list of 3 to 6 short writing rules",
    "tone_dont": "list of 3 to 6 short things to avoid",
    "missing_information": "list of facts the business should add to get better marketing",
    "summary": "2 or 3 sentences of feedback on the current brand",
}
# Full-text search words ("or" = any of them) for picking relevant approved knowledge.
KNOWLEDGE_QUERY = "brand or values or mission or story or about or customers or tone"
LIST_FIELDS = ("tagline_options", "values", "tone_do", "tone_dont", "missing_information")
TEXT_FIELDS = ("mission", "positioning", "summary")


def parse_json_object(text: str) -> dict:
    """Read a JSON object from the model's answer (tolerates ``` fences and extra words)."""
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end <= start:
        raise RetryableTaskError("The AI answer was not in the expected format")
    try:
        value = json.loads(text[start : end + 1])
    except json.JSONDecodeError:
        raise RetryableTaskError("The AI answer was not in the expected format") from None
    if not isinstance(value, dict):
        raise RetryableTaskError("The AI answer was not in the expected format")
    return value


def _clean_review(raw: dict) -> dict:
    """Keep only expected fields, as plain strings with sane lengths."""
    out: dict = {}
    for f in LIST_FIELDS:
        items = raw.get(f) or []
        if isinstance(items, str):
            items = [items]
        out[f] = [str(x).strip()[:200] for x in items if str(x).strip()][:8]
    for f in TEXT_FIELDS:
        out[f] = str(raw.get(f) or "").strip()[:1500]
    return out


@handler("brand_review")
def brand_review(db: Session, scope: Scope, payload: dict, user_id) -> dict:
    focus = str(payload.get("focus") or "").strip()[:500]
    if len(payload) > 1 or (payload and "focus" not in payload):
        raise JobInputError("Unexpected input")
    system = (
        BASE_RULES
        + """

Your role: Brand Manager. Review the business's brand and suggest improvements that fit
the business profile. Reply with one JSON object only, with exactly these keys:
"""
        + json.dumps(BRAND_REVIEW_SHAPE, indent=2)
    )
    prompt = brand_context(db, scope, query=KNOWLEDGE_QUERY)
    if focus:
        prompt += "\n\n" + data_block("request from the business owner", focus)
    prompt += "\n\nReturn the JSON object now."
    result = gateway.complete(
        db,
        gateway.CallContext(
            purpose="brand_review",
            organization_id=scope.organization.id,
            workspace_id=scope.workspace.id,
            user_id=user_id,
            task_id=scope.task_id,
        ),
        ChatRequest(
            messages=[Message("user", prompt)],
            system=system,
            max_output_tokens=2048,
            temperature=0.6,
        ),
        tier="smart",
    )
    review = _clean_review(parse_json_object(result.text))
    review["model"] = result.model
    return review


# --- AI employees: one engine for every task --------------------------------------------

MAX_DELEGATED = 5
_MAX_STR, _MAX_LIST, _MAX_DEPTH = 12_000, 40, 4


def _sanitise(value, depth: int = 0):
    """Plain JSON only, with size limits, so a strange answer can never bloat or break
    the pages that show it."""
    if depth > _MAX_DEPTH:
        return None
    if isinstance(value, str):
        return value.strip()[:_MAX_STR]
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int | float):
        return value
    if isinstance(value, list):
        return [_sanitise(v, depth + 1) for v in value[:_MAX_LIST]]
    if isinstance(value, dict):
        return {str(k)[:60]: _sanitise(v, depth + 1) for k, v in list(value.items())[:30]}
    return str(value)[:_MAX_STR]


def employee_settings(db: Session, workspace_id) -> dict:
    from sqlalchemy import select

    from app.ai.models import AIEmployeeSetting

    rows = db.scalars(
        select(AIEmployeeSetting).where(AIEmployeeSetting.workspace_id == workspace_id)
    )
    return {r.employee: r for r in rows}


def _enabled(settings: dict, code: str) -> bool:
    row = settings.get(code)
    return row is None or row.enabled


@handler("employee_task")
def employee_task(db: Session, scope: Scope, payload: dict, user_id) -> dict:
    from app.ai.employees import clean_inputs, find_task, task_codes_summary

    found = find_task(str(payload.get("employee")), str(payload.get("task")))
    if not found:
        raise JobInputError("Unknown AI employee or task")
    emp, task = found
    try:
        inputs = clean_inputs(task, payload.get("inputs") or {})
    except ValueError as exc:
        raise JobInputError(str(exc)) from None
    settings = employee_settings(db, scope.workspace.id)
    if not _enabled(settings, emp.code):
        raise JobInputError(f"{emp.title} is switched off for this workspace")
    extra = settings[emp.code].instructions if emp.code in settings else ""

    system = (
        BASE_RULES
        + f"\n\nYour role: {emp.title} ({emp.name}). {emp.persona}\n"
        + f"Task: {task.label}. {task.description}\n"
        + "Reply with one JSON object only, with exactly these keys:\n"
        + json.dumps(task.output, indent=2)
    )
    if emp.code == "director":
        system += "\n\nSpecialists and the task codes they can do:\n" + task_codes_summary()
    prompt = brand_context(db, scope, query=task.knowledge_query)
    if extra:
        prompt += "\n\n" + data_block("owner instructions", extra)
    if inputs:
        prompt += "\n\n" + data_block(
            "this request", "\n".join(f"{k}: {v}" for k, v in inputs.items())
        )
    prompt += "\n\nReturn the JSON object now."

    result = gateway.complete(
        db,
        gateway.CallContext(
            purpose=f"{emp.code}.{task.code}",
            organization_id=scope.organization.id,
            workspace_id=scope.workspace.id,
            user_id=user_id,
            task_id=scope.task_id,
        ),
        ChatRequest(
            messages=[Message("user", prompt)],
            system=system,
            max_output_tokens=task.max_output_tokens,
            temperature=0.7,
        ),
        tier=task.tier,
    )
    raw = parse_json_object(result.text)
    out = {k: _sanitise(raw.get(k)) for k in task.output}
    if emp.code == "director" and payload.get("delegate", True):
        out["delegated_tasks"] = _delegate(db, scope, user_id, out.get("delegated_tasks"), settings)
    return out


def _delegate(db: Session, scope: Scope, user_id, items, settings: dict) -> list[dict]:
    """Turn the Director's suggested tasks into real queued jobs (drafts only, max 5,
    one level deep). Tasks that need information only a person has are listed as
    'needs your input' instead of being guessed."""
    from app.ai import jobs as jobs_mod
    from app.ai.employees import find_task

    out: list[dict] = []
    for item in (items or [])[:MAX_DELEGATED]:
        if not isinstance(item, dict):
            continue
        emp_code, task_code = str(item.get("employee", "")), str(item.get("task", ""))
        topic = str(item.get("topic") or "")[:200]
        entry = {
            "employee": emp_code,
            "task": task_code,
            "topic": topic,
            "reason": str(item.get("reason") or "")[:300],
        }
        found = find_task(emp_code, task_code)
        if not found or emp_code == "director":
            out.append(entry | {"status": "skipped", "note": "Unknown task"})
            continue
        _, task = found
        if not _enabled(settings, emp_code):
            out.append(entry | {"status": "skipped", "note": "Employee is switched off"})
            continue
        names = {f.name for f in task.fields}
        inputs = {}
        for name in ("topic", "goal", "notes"):
            if name in names and topic:
                inputs[name] = topic
                break
        missing = [f.label for f in task.fields if f.required and f.name not in inputs]
        if missing:
            out.append(entry | {"status": "needs_input", "note": "Needs: " + ", ".join(missing)})
            continue
        job = jobs_mod.enqueue(
            db,
            organization_id=scope.organization.id,
            workspace_id=scope.workspace.id,
            user_id=user_id,
            kind="employee_task",
            payload={"employee": emp_code, "task": task_code, "inputs": inputs},
            employee=emp_code,
            task_type=task_code,
            parent_job_id=scope.task_id,
        )
        out.append(entry | {"status": "queued", "job_id": str(job.id)})
    return out


# Other background tasks that share the queue.
from app.ai import chat as _team_chat  # noqa: E402, F401
from app.modules.crm import finder as _lead_finder  # noqa: E402, F401
from app.modules.integrations import tasks as _publish_tasks  # noqa: E402, F401
from app.modules.messaging import engine as _campaign_send  # noqa: E402, F401
from app.modules.protection import health_router as _website_health  # noqa: E402, F401
from app.modules.protection import scanner as _brand_scanner  # noqa: E402, F401
