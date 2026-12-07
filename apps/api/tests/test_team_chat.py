"""Team Chat: one chat to instruct the whole AI team, with owner-controlled access."""

import json
import uuid
from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select

from app.ai import chat
from app.ai.chat_models import ChatMessage
from app.core.tenancy import set_tenant_context
from app.modules.audit.models import AuditEvent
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
            "caption": "Friday amala!",
            "hashtags": ["#amala"],
            "visual_idea": "steam",
            "best_time": "12pm",
        }
    ]
}


def turn(reply="On it.", tasks=None):
    return gemini_ok(json.dumps({"reply": reply, "tasks": tasks or []}))


def new_chat(api, s):
    r = api.post("/api/chat/threads", headers=h(s), json={})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def say(api, s, thread, text):
    return api.post(f"/api/chat/threads/{thread}/messages", headers=h(s), json={"text": text})


def view(api, thread):
    return api.get(f"/api/chat/threads/{thread}").json()


def run_one(db, org_id):
    """Run only the next due job (the chat reply), leaving the tasks it starts queued."""
    from app.ai import jobs
    from app.core.tenancy import clear_tenant_context

    clear_tenant_context(db)
    claimed = jobs.claim_next(db)
    status = jobs.run_job(db, *claimed)
    db.commit()
    clear_tenant_context(db)
    set_tenant_context(db, org_id, None)
    return status


def body_of(call) -> str:
    return json.dumps(json.loads(call.content))


# --- @mentions ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "codes"),
    [
        ("@Amaka write a blog post", ["content_writer"]),
        ("hey @content writer and @SEO Specialist please", ["content_writer", "seo"]),
        ("@email & whatsapp marketer draft a broadcast", ["email_whatsapp"]),
        ("@zainab @amaka @zainab", ["social_media", "content_writer"]),
        ("mail me at bisi@amaka.com", []),
        ("@team plan next month", []),
        ("no mentions here", []),
    ],
)
def test_mentions(text, codes):
    assert chat.find_mentions(text) == codes


# --- Talking to the team -----------------------------------------------------------------


def test_director_hands_out_work_and_results_show_in_chat(api, db, gemini_setup, network):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    calls = network(
        turn(
            "Zainab will write 2 Instagram posts for Friday.",
            [
                {
                    "employee": "social_media",
                    "task": "social_posts",
                    "inputs": {"topic": "Friday amala promo", "count": 2},
                    "why": "promo",
                }
            ],
        ),
        gemini_ok(json.dumps(POSTS)),
    )
    r = say(api, s, t, "Write 2 Instagram posts for our Friday amala promo")
    assert r.status_code == 201, r.text
    assert r.json()["thinking"] is True
    assert run_queue(db, org_of(s)) == ["succeeded", "succeeded"]

    v = view(api, t)
    assert not v["thinking"] and v["can_write"]
    kinds = [(m["role"], m["kind"], m["employee"]) for m in v["messages"]]
    assert kinds == [
        ("user", "text", None),
        ("employee", "text", "director"),
        ("employee", "task", "social_media"),
    ]
    assert v["messages"][1]["employee_name"] == "Ade · Marketing Director"
    task = v["messages"][2]
    assert task["job"]["status"] == "succeeded"
    assert task["job"]["output"]["posts"][0]["caption"] == "Friday amala!"
    assert task["data"]["inputs"] == {
        "topic": "Friday amala promo",
        "count": 2,
        "platform": "instagram",
    }
    assert v["thread"]["title"].startswith("Write 2 Instagram posts")
    # The owner's words go in as data, never as instructions
    assert (
        "Friday amala promo"
        not in json.loads(calls[0].content)["systemInstruction"]["parts"][0]["text"]
    )
    # Chat replies are not listed among the team's tasks
    assert [j["kind"] for j in api.get("/api/ai/jobs").json()] == ["employee_task"]


def test_mention_goes_straight_to_that_employee(api, db, gemini_setup, network):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    calls = network(turn("Here is my take on jollof!"))
    say(api, s, t, "@Amaka what makes a good blog intro?")
    run_queue(db, org_of(s))
    system = json.loads(calls[0].content)["systemInstruction"]["parts"][0]["text"]
    assert "You are Amaka, the Content Writer" in system
    assert "social_posts" not in system  # only the named employee's tasks are offered
    msgs = view(api, t)["messages"]
    assert msgs[-1]["employee"] == "content_writer" and msgs[-1]["body"].startswith("Here is")


def test_conversation_is_remembered(api, db, gemini_setup, network):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    calls = network(turn("Our tagline idea: Taste of home."), turn("Shorter: Home taste."))
    say(api, s, t, "Give me a tagline idea")
    run_queue(db, org_of(s))
    say(api, s, t, "make it shorter")
    run_queue(db, org_of(s))
    assert "Taste of home" in body_of(calls[1])


def test_missing_details_are_asked_not_guessed(api, db, gemini_setup, network):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    network(
        turn(
            "What topic should the posts be about?",
            [{"employee": "social_media", "task": "social_posts", "inputs": {}}],
        )
    )
    say(api, s, t, "write some posts")
    assert run_queue(db, org_of(s)) == ["succeeded"]
    msgs = view(api, t)["messages"]
    assert [m["kind"] for m in msgs] == ["text", "text", "note"]
    assert "needs more" in msgs[-1]["body"] and "required" in msgs[-1]["body"]


def test_ai_failure_is_shown_on_the_message(api, db, gemini_setup, network):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    network(httpx.Response(401, json={}))
    say(api, s, t, "hello")
    assert run_queue(db, org_of(s)) == ["failed"]
    first = view(api, t)["messages"][0]
    assert first["job"]["status"] == "failed" and first["job"]["error"]


def test_one_message_at_a_time_and_ai_must_be_set_up(api, db, gemini_setup):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    assert say(api, s, t, "first").status_code == 201
    r = say(api, s, t, "second")
    assert r.status_code == 409 and "Wait for the reply" in r.json()["detail"]


def test_no_ai_key_means_no_chat(api):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    assert say(api, s, t, "hi").status_code == 503


# --- Spending control: Start and Cancel --------------------------------------------------


def big_job(monkeypatch):
    monkeypatch.setattr(chat, "estimate_cost", lambda db, pairs: Decimal("0.90"))


def test_big_work_waits_for_start(api, db, gemini_setup, network, monkeypatch):
    big_job(monkeypatch)
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    network(
        turn(
            "Plan ready.",
            [
                {
                    "employee": "social_media",
                    "task": "social_posts",
                    "inputs": {"topic": "Christmas"},
                }
            ],
        ),
        gemini_ok(json.dumps(POSTS)),
    )
    say(api, s, t, "Plan Christmas")
    assert run_queue(db, org_of(s)) == ["succeeded"]  # no task started yet
    plan = view(api, t)["messages"][-1]
    assert plan["kind"] == "plan" and plan["status"] == "waiting"
    assert plan["data"]["estimate_usd"] == "0.90"

    r = api.post(f"/api/chat/messages/{plan['id']}/start", headers=h(s))
    assert r.status_code == 200, r.text
    assert run_queue(db, org_of(s)) == ["succeeded"]
    msgs = view(api, t)["messages"]
    assert msgs[-2]["status"] == "started" and msgs[-1]["job"]["status"] == "succeeded"
    assert api.post(f"/api/chat/messages/{plan['id']}/start", headers=h(s)).status_code == 409
    set_tenant_context(db, org_of(s), None)
    assert db.scalar(select(AuditEvent).where(AuditEvent.action == "chat.plan_started"))


def test_plan_and_running_task_can_be_cancelled(api, db, gemini_setup, network, monkeypatch):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    network(
        turn(
            "Starting.",
            [{"employee": "social_media", "task": "social_posts", "inputs": {"topic": "x"}}],
        )
    )
    say(api, s, t, "posts about x")
    assert run_one(db, org_of(s)) == "succeeded"
    task = view(api, t)["messages"][-1]
    r = api.post(f"/api/chat/messages/{task['id']}/cancel", headers=h(s))
    assert r.status_code == 200 and r.json()["messages"][-1]["job"]["status"] == "cancelled"

    big_job(monkeypatch)
    network(
        turn(
            "Plan.",
            [{"employee": "social_media", "task": "social_posts", "inputs": {"topic": "y"}}],
        )
    )
    say(api, s, t, "posts about y")
    run_queue(db, org_of(s))
    plan = view(api, t)["messages"][-1]
    assert plan["kind"] == "plan"
    r = api.post(f"/api/chat/messages/{plan['id']}/cancel", headers=h(s))
    assert r.status_code == 200 and r.json()["messages"][-1]["status"] == "cancelled"
    assert api.post(f"/api/chat/messages/{plan['id']}/start", headers=h(s)).status_code == 409


# --- Owner controls ----------------------------------------------------------------------


def add_person(api, db, owner_s, email, role):
    from app.modules.identity.models import User
    from app.modules.organizations.service import add_member

    org_id = org_of(owner_s)
    other = register(api, email, org=f"{email} own")
    set_tenant_context(db, org_id, None)
    boss = db.scalar(select(User).where(User.email == "boss@mamaput.ng"))
    person = db.scalar(select(User).where(User.email == email))
    add_member(db, organization_id=org_id, actor=boss, user=person, role_key=role)
    db.flush()
    r = api.post(
        "/api/auth/switch-organization", json={"organization_id": str(org_id)}, headers=h(other)
    )
    assert r.status_code == 200, r.text
    return r.json()


def test_who_can_chat(api, db, gemini_setup):
    owner = register(api, "boss@mamaput.ng")
    member = add_person(api, db, owner, "staff@mamaput.ng", "member")
    assert api.get("/api/chat/settings").json()["can_chat"] is False
    assert api.post("/api/chat/threads", headers=h(member), json={}).status_code == 403
    assert (
        api.put(
            "/api/chat/settings", headers=h(member), json={"members_can_chat": True}
        ).status_code
        == 403
    )

    owner = api.post(
        "/api/auth/login", json={"email": "boss@mamaput.ng", "password": "Ai-Phase-Strong-Pass-9"}
    ).json()
    r = api.put("/api/chat/settings", headers=h(owner), json={"members_can_chat": True})
    assert r.status_code == 200 and r.json()["members_can_chat"] is True

    viewer = add_person(api, db, owner, "look@mamaput.ng", "viewer")
    assert api.post("/api/chat/threads", headers=h(viewer), json={}).status_code == 403
    member = api.post(
        "/api/auth/login", json={"email": "staff@mamaput.ng", "password": "Ai-Phase-Strong-Pass-9"}
    ).json()
    api.post(
        "/api/auth/switch-organization",
        json={"organization_id": str(org_of(owner))},
        headers=h(member),
    )
    assert api.post("/api/chat/threads", headers=h(member), json={}).status_code == 201


def test_chats_are_private_but_owner_can_read_them(api, db, gemini_setup):
    owner = register(api, "boss@mamaput.ng")
    api.put("/api/chat/settings", headers=h(owner), json={"members_can_chat": True})
    owner_chat = new_chat(api, owner)
    member = add_person(api, db, owner, "staff@mamaput.ng", "member")
    staff_chat = new_chat(api, member)
    assert api.get(f"/api/chat/threads/{owner_chat}").status_code == 404
    assert [x["id"] for x in api.get("/api/chat/threads", params={"everyone": True}).json()] == [
        staff_chat
    ]

    owner = api.post(
        "/api/auth/login", json={"email": "boss@mamaput.ng", "password": "Ai-Phase-Strong-Pass-9"}
    ).json()
    everyone = api.get("/api/chat/threads", params={"everyone": True}).json()
    assert {x["id"] for x in everyone} == {owner_chat, staff_chat}
    v = api.get(f"/api/chat/threads/{staff_chat}").json()
    assert v["can_write"] is False  # owners can read, only the starter writes
    assert say(api, owner, staff_chat, "hi").status_code == 403


def test_blocked_employee_cannot_take_orders(api, db, gemini_setup, network):
    s = register(api, "boss@mamaput.ng")
    r = api.put("/api/chat/settings", headers=h(s), json={"blocked_employees": ["ads"]})
    assert r.status_code == 200
    assert {e["code"]: e["chat_allowed"] for e in r.json()["employees"]}["ads"] is False
    t = new_chat(api, s)
    calls = network()
    say(api, s, t, "@Chidi make an ad")
    assert run_queue(db, org_of(s)) == ["succeeded"]
    assert calls == []  # no AI call at all
    assert "can't take orders" in view(api, t)["messages"][-1]["body"]

    network(
        turn("Ads first!", [{"employee": "ads", "task": "ad_copy", "inputs": {"topic": "promo"}}])
    )
    say(api, s, t, "make ads")
    run_queue(db, org_of(s))
    msgs = view(api, t)["messages"]
    assert not [m for m in msgs if m["kind"] == "task"]


def test_settings_rules(api):
    s = register(api, "boss@mamaput.ng")
    for bad in ({"auto_start_limit_usd": "9"}, {"blocked_employees": ["ghost"]}, {"evil": 1}):
        assert api.put("/api/chat/settings", headers=h(s), json=bad).status_code == 422
    r = api.put("/api/chat/settings", headers=h(s), json={"auto_start_limit_usd": "0.50"})
    assert r.json()["auto_start_limit_usd"] == "0.50"


def test_other_businesses_never_see_a_chat(api, db, gemini_setup):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    register(api, "z@other.ng", org="Other Co")
    assert api.get(f"/api/chat/threads/{t}").status_code == 404
    assert api.get("/api/chat/threads").json() == []
    set_tenant_context(
        db, uuid.UUID(api.get("/api/auth/me").json()["current_organization_id"]), None
    )
    assert db.scalar(select(ChatMessage).limit(1)) is None  # RLS hides the other chat


def test_rename_and_delete(api, db):
    s = register(api, "boss@mamaput.ng")
    t = new_chat(api, s)
    r = api.patch(f"/api/chat/threads/{t}", headers=h(s), json={"title": "Christmas"})
    assert r.json()["title"] == "Christmas"
    assert api.delete(f"/api/chat/threads/{t}", headers=h(s)).status_code == 204
    assert api.get(f"/api/chat/threads/{t}").status_code == 404
    assert uuid.UUID(t)
