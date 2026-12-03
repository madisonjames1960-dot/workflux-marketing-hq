"""Phase 4: the AI employees (catalog, inputs, engine, Director delegation, settings)."""

import json
import uuid

import httpx
import pytest
from sqlalchemy import select

from app.ai import employees
from app.ai.models import AIJob
from app.core.tenancy import set_tenant_context
from tests.test_ai_tasks import (  # noqa: F401  (fixtures)
    ai_test_mode,
    gemini_ok,
    gemini_setup,
    h,
    network,
    org_of,
    register,
    run_queue,
)

POSTS = {
    "posts": [
        {
            "platform": "instagram",
            "caption": "Hot amala now!",
            "hashtags": ["#amala"],
            "visual_idea": "steam",
            "best_time": "12pm",
        }
    ],
    "secret_extra": "drop me",
}


def start(api, s, emp, task, inputs=None):
    return api.post(
        f"/api/ai/employees/{emp}/tasks", headers=h(s), json={"task": task, "inputs": inputs or {}}
    )


def prompt_of(call) -> dict:
    return json.loads(call.content)


def test_catalog_has_eleven_employees_each_with_work():
    assert len(employees.EMPLOYEES) == 11
    assert len(employees.BY_CODE) == 11
    for e in employees.EMPLOYEES:
        assert e.tasks, e.code
        for t in e.tasks:
            assert t.output and t.fields is not None


def test_input_rules():
    _, task = employees.find_task("social_media", "social_posts")
    assert employees.clean_inputs(task, {"topic": " Amala Friday "}) == {
        "topic": "Amala Friday",
        "platform": "instagram",
        "count": 3,
    }
    for bad, msg in [
        ({}, "required"),
        ({"topic": "x", "count": 50}, "between"),
        ({"topic": "x", "platform": "myspace"}, "valid option"),
        ({"topic": "x" * 300}, "too long"),
        ({"topic": "x", "evil": 1}, "Unknown"),
    ]:
        with pytest.raises(ValueError, match=msg):
            employees.clean_inputs(task, bad)


def test_list_employees(api):
    register(api, "a@mamaput.ng")
    data = api.get("/api/ai/employees").json()
    assert [e["code"] for e in data][0] == "director" and len(data) == 11
    assert all(e["enabled"] for e in data)


def test_social_posts_end_to_end(api, db, gemini_setup, network):
    s = register(api, "a@mamaput.ng")
    calls = network(gemini_ok(json.dumps(POSTS)))
    r = start(api, s, "social_media", "social_posts", {"topic": "Amala Friday", "count": 1})
    assert r.status_code == 202 and r.json()["employee"] == "social_media"
    assert run_queue(db, org_of(s)) == ["succeeded"]
    job = api.get(f"/api/ai/jobs/{r.json()['id']}").json()
    assert job["output"]["posts"][0]["caption"] == "Hot amala now!"
    assert "secret_extra" not in job["output"]
    body = prompt_of(calls[0])
    assert "Social Media Manager" in body["systemInstruction"]["parts"][0]["text"]
    assert "topic: Amala Friday" in body["contents"][0]["parts"][0]["text"]


def test_bad_inputs_and_unknown_tasks(api, gemini_setup):
    s = register(api, "a@mamaput.ng")
    assert start(api, s, "social_media", "social_posts", {}).status_code == 422
    assert start(api, s, "social_media", "hack_the_planet").status_code == 404
    assert start(api, s, "nobody", "social_posts").status_code == 404


def test_switched_off_employee_cannot_work(api, db, gemini_setup):
    s = register(api, "a@mamaput.ng")
    r = api.patch("/api/ai/employees/ads", headers=h(s), json={"enabled": False})
    assert r.status_code == 200 and r.json()["enabled"] is False
    assert start(api, s, "ads", "ad_copy", {"topic": "x"}).status_code == 409
    assert (
        next(e for e in api.get("/api/ai/employees").json() if e["code"] == "ads")["enabled"]
        is False
    )


def test_owner_instructions_go_in_as_data(api, db, gemini_setup, network):
    s = register(api, "a@mamaput.ng")
    api.patch(
        "/api/ai/employees/email_whatsapp",
        headers=h(s),
        json={"instructions": "Always sign off as Mama Bisi."},
    )
    calls = network(gemini_ok(json.dumps({"messages": ["Hi!"]})))
    start(api, s, "email_whatsapp", "whatsapp_broadcast", {"topic": "New menu"})
    run_queue(db, org_of(s))
    text_ = prompt_of(calls[0])["contents"][0]["parts"][0]["text"]
    assert '<data source="owner instructions">' in text_
    assert "Mama Bisi" in text_


def test_director_hands_out_work(api, db, gemini_setup, network):
    s = register(api, "a@mamaput.ng")
    api.patch("/api/ai/employees/ads", headers=h(s), json={"enabled": False})
    plan = {
        "summary": "Grow lunch orders.",
        "priorities": ["Instagram"],
        "weekly_plan": [],
        "kpis": [],
        "risks": [],
        "delegated_tasks": [
            {"employee": "social_media", "task": "social_posts", "topic": "Lunch combo"},
            {"employee": "ads", "task": "ad_copy", "topic": "Lunch combo"},
            {"employee": "brand_manager", "task": "brand_check", "topic": "x"},
            {"employee": "director", "task": "marketing_plan", "topic": "loop"},
            {"employee": "seo", "task": "keyword_ideas", "topic": "amala near me"},
            {"employee": "crm", "task": "follow_up_messages", "topic": "x"},
        ],
    }
    calls = network(
        gemini_ok(json.dumps(plan)),
        gemini_ok(json.dumps(POSTS)),
        gemini_ok(json.dumps({"keywords": [], "page_ideas": []})),
    )
    r = start(api, s, "director", "marketing_plan", {"goal": "more lunch orders"})
    statuses = run_queue(db, org_of(s))
    assert statuses == ["succeeded", "succeeded", "succeeded"]
    out = api.get(f"/api/ai/jobs/{r.json()['id']}").json()["output"]["delegated_tasks"]
    by = {d["employee"]: d["status"] for d in out}
    assert by["social_media"] == "queued" and by["seo"] == "queued"
    assert by["ads"] == "skipped" and by["director"] == "skipped"
    assert by["brand_manager"] == "needs_input"
    assert len(out) == 5  # never more than 5
    children = api.get(f"/api/ai/jobs?parent={r.json()['id']}").json()
    assert {c["employee"] for c in children} == {"social_media", "seo"}
    assert "seo: keyword_ideas" in prompt_of(calls[0])["systemInstruction"]["parts"][0]["text"]


def test_member_can_run_but_not_change_settings(api, db, gemini_setup):
    from app.modules.identity.models import User
    from app.modules.organizations.service import add_member

    owner = register(api, "boss@mamaput.ng")
    staff = register(api, "staff@mamaput.ng", org="Staff Own")
    set_tenant_context(db, org_of(owner), None)
    boss = db.scalar(select(User).where(User.email == "boss@mamaput.ng"))
    member = db.scalar(select(User).where(User.email == "staff@mamaput.ng"))
    add_member(db, organization_id=org_of(owner), actor=boss, user=member, role_key="member")
    db.flush()
    api.post(
        "/api/auth/switch-organization",
        json={"organization_id": str(org_of(owner))},
        headers=h(staff),
    )
    assert start(api, staff, "content_writer", "content_ideas").status_code == 202
    assert (
        api.patch("/api/ai/employees/ads", headers=h(staff), json={"enabled": False}).status_code
        == 403
    )


def test_busy_limit(api, db, gemini_setup):
    s = register(api, "a@mamaput.ng")
    for _ in range(8):
        assert start(api, s, "content_writer", "content_ideas").status_code == 202
    assert start(api, s, "content_writer", "content_ideas").status_code == 429


def test_settings_and_work_are_per_workspace(api, db, gemini_setup):
    s = register(api, "boss@bright.ng", org="Bright")
    api.patch("/api/ai/employees/seo", headers=h(s), json={"enabled": False})
    job = start(api, s, "content_writer", "content_ideas").json()
    other = register(api, "x@other.ng", org="Other")
    assert all(e["enabled"] for e in api.get("/api/ai/employees").json())
    assert api.get(f"/api/ai/jobs/{job['id']}").status_code == 404
    assert other
    set_tenant_context(db, uuid.UUID(other["current_organization_id"]), None)
    assert db.scalar(select(AIJob)) is None


def test_odd_answers_are_trimmed(api, db, gemini_setup, network):
    s = register(api, "a@mamaput.ng")
    huge = {
        "ideas": [{"title": "x" * 50_000, "nested": {"a": {"b": {"c": {"d": {"e": 1}}}}}}] * 100
    }
    network(gemini_ok(json.dumps(huge)))
    r = start(api, s, "content_writer", "content_ideas")
    run_queue(db, org_of(s))
    ideas = api.get(f"/api/ai/jobs/{r.json()['id']}").json()["output"]["ideas"]
    assert len(ideas) == 40 and len(ideas[0]["title"]) == 12_000
    assert ideas[0]["nested"]["a"]["b"]["c"] is None


def test_safety_answer_from_provider_fails_cleanly(api, db, gemini_setup, network):
    s = register(api, "a@mamaput.ng")
    network(httpx.Response(200, json={"promptFeedback": {"blockReason": "SAFETY"}}))
    r = start(api, s, "ads", "ad_copy", {"topic": "x"})
    assert run_queue(db, org_of(s)) == ["failed"]
    assert "safety" in api.get(f"/api/ai/jobs/{r.json()['id']}").json()["error"]
