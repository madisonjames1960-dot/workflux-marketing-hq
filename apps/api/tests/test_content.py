"""Phase 5: plans, campaigns, Content Studio and the approval engine."""

import json
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError, IntegrityError

from app.core.tenancy import set_tenant_context
from app.modules.content import from_ai
from app.modules.content.models import Campaign, ContentItem, ContentReview
from app.modules.organizations.models import Workspace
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

FUTURE = (datetime.now(UTC) + timedelta(days=2)).isoformat()


def new(api, s, **kw):
    body = {"kind": "social_post", "title": "Amala Friday", "body": "Hot amala today!"} | kw
    r = api.post("/api/content", headers=h(s), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def act(api, s, item_id, action, **kw):
    return api.post(f"/api/content/{item_id}/action", headers=h(s), json={"action": action} | kw)


def add_member(api, db, owner, email, role="member"):
    from app.modules.identity.models import User
    from app.modules.organizations.service import add_member as add

    other = register(api, email, org=f"Own {email}")
    set_tenant_context(db, org_of(owner), None)
    boss = db.scalar(select(User).where(User.email == owner["user"]["email"]))
    user = db.scalar(select(User).where(User.email == email))
    add(db, organization_id=org_of(owner), actor=boss, user=user, role_key=role)
    db.flush()
    api.post(
        "/api/auth/switch-organization",
        json={"organization_id": str(org_of(owner))},
        headers=h(other),
    )
    return other


# --- The approval engine -------------------------------------------------------------------


def test_full_life_cycle_with_history(api):
    s = register(api, "a@mamaput.ng")
    item = new(api, s)
    assert item["status"] == "draft"
    assert act(api, s, item["id"], "submit").json()["status"] == "in_review"
    r = act(api, s, item["id"], "request_changes")
    assert r.status_code == 400 and "what needs to change" in r.json()["detail"]
    assert (
        act(api, s, item["id"], "request_changes", comment="Add the price").json()["status"]
        == "changes_requested"
    )
    api.patch(f"/api/content/{item['id']}", headers=h(s), json={"body": "Hot amala, ₦3,500!"})
    act(api, s, item["id"], "submit")
    assert act(api, s, item["id"], "approve").json()["status"] == "approved"
    r = act(api, s, item["id"], "schedule", scheduled_for=FUTURE)
    assert r.json()["status"] == "scheduled" and r.json()["scheduled_for"]
    assert act(api, s, item["id"], "publish").json()["status"] == "published"
    got = api.get(f"/api/content/{item['id']}").json()
    assert [x["action"] for x in got["history"]] == [
        "submitted",
        "changes_requested",
        "submitted",
        "approved",
        "scheduled",
        "published",
    ]
    assert got["history"][1]["comment"] == "Add the price"
    assert got["item"]["version"] == 2


@pytest.mark.parametrize(
    "start,action",
    [
        ("draft", "approve"),
        ("draft", "publish"),
        ("draft", "schedule"),
        ("in_review", "submit"),
    ],
)
def test_steps_out_of_order_are_refused(api, start, action):
    s = register(api, "a@mamaput.ng")
    item = new(api, s)
    if start == "in_review":
        act(api, s, item["id"], "submit")
    assert act(api, s, item["id"], action, scheduled_for=FUTURE).status_code == 409


def test_editing_approved_content_needs_approval_again(api):
    s = register(api, "a@mamaput.ng")
    item = new(api, s)
    act(api, s, item["id"], "submit")
    act(api, s, item["id"], "approve")
    act(api, s, item["id"], "schedule", scheduled_for=FUTURE)
    # Notes do not change what goes out: status stays.
    assert (
        api.patch(
            f"/api/content/{item['id']}", headers=h(s), json={"notes": "use the red photo"}
        ).json()["status"]
        == "scheduled"
    )
    r = api.patch(f"/api/content/{item['id']}", headers=h(s), json={"body": "Changed words"})
    assert r.json()["status"] == "draft" and r.json()["scheduled_for"] is None
    assert api.get(f"/api/content/{item['id']}").json()["history"][-1]["action"] == "reopened"


def test_schedule_rules(api):
    s = register(api, "a@mamaput.ng")
    item = new(api, s)
    act(api, s, item["id"], "submit")
    act(api, s, item["id"], "approve")
    past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    assert act(api, s, item["id"], "schedule", scheduled_for=past).status_code == 400
    assert act(api, s, item["id"], "schedule").status_code == 400
    assert (
        act(api, s, item["id"], "schedule", scheduled_for="2030-01-01T10:00:00").status_code == 400
    )  # no time zone


def test_empty_content_cannot_be_submitted(api):
    s = register(api, "a@mamaput.ng")
    item = new(api, s, body="")
    assert act(api, s, item["id"], "submit").status_code == 400


def test_published_content_is_locked_until_reopened(api):
    s = register(api, "a@mamaput.ng")
    item = new(api, s)
    for a in ("submit", "approve", "publish"):
        act(api, s, item["id"], a)
    assert (
        api.patch(f"/api/content/{item['id']}", headers=h(s), json={"body": "x"}).status_code == 409
    )
    assert act(api, s, item["id"], "reopen").json()["status"] == "draft"


def test_member_drafts_but_cannot_approve(api, db):
    owner = register(api, "boss@mamaput.ng")
    staff = add_member(api, db, owner, "staff@mamaput.ng")
    item = new(api, staff)
    assert act(api, staff, item["id"], "submit").json()["status"] == "in_review"
    assert act(api, staff, item["id"], "approve").status_code == 403
    assert (
        api.patch(
            "/api/plans/" + str(uuid.uuid4()), headers=h(staff), json={"status": "active"}
        ).status_code
        == 403
    )


def test_viewer_cannot_draft(api, db):
    owner = register(api, "boss@mamaput.ng")
    viewer = add_member(api, db, owner, "look@mamaput.ng", role="viewer")
    assert (
        api.post(
            "/api/content", headers=h(viewer), json={"kind": "other", "title": "x"}
        ).status_code
        == 403
    )
    assert api.get("/api/content").status_code == 200


def test_history_is_append_only(api, db):
    s = register(api, "a@mamaput.ng")
    item = new(api, s)
    act(api, s, item["id"], "submit")
    set_tenant_context(db, org_of(s), None)
    assert db.execute(text("UPDATE content_reviews SET comment = 'forged'")).rowcount == 0
    assert db.execute(text("DELETE FROM content_reviews")).rowcount == 0
    assert db.scalar(select(ContentReview.action)) == "submitted"


# --- Campaigns -------------------------------------------------------------------------------


def test_campaign_crud_and_content_link(api):
    s = register(api, "a@mamaput.ng")
    r = api.post(
        "/api/campaigns",
        headers=h(s),
        json={
            "name": "December Feast",
            "objective": "sales",
            "start_date": "2026-12-10",
            "end_date": "2026-12-31",
            "channels": ["instagram", "whatsapp", "instagram"],
            "budget": "50000",
            "currency": "NGN",
        },
    )
    assert r.status_code == 201 and r.json()["channels"] == ["instagram", "whatsapp"]
    cid = r.json()["id"]
    new(api, s, campaign_id=cid)
    camps = api.get("/api/campaigns").json()
    assert camps[0]["content_count"] == 1
    assert len(api.get(f"/api/content?campaign={cid}").json()) == 1
    assert (
        api.patch(f"/api/campaigns/{cid}", headers=h(s), json={"status": "active"}).json()["status"]
        == "active"
    )


@pytest.mark.parametrize(
    "body",
    [
        {"name": "x", "start_date": "2026-12-31", "end_date": "2026-12-01"},
        {"name": "x", "budget": "100"},
        {"name": "x", "objective": "world_domination"},
        {"name": "x", "channels": ["fax"]},
        {"name": "x", "currency": "BTC", "budget": "1"},
        {"name": ""},
    ],
)
def test_bad_campaigns_are_refused(api, body):
    s = register(api, "a@mamaput.ng")
    assert api.post("/api/campaigns", headers=h(s), json=body).status_code in (400, 422)


def test_content_cannot_join_another_workspaces_campaign(api, db):
    api.cookies.clear()
    s = api.post(
        "/api/auth/register",
        json={
            "email": "boss@bright.ng",
            "password": "Ai-Phase-Strong-Pass-9",
            "full_name": "Boss",
            "organization_name": "Bright",
            "organization_kind": "agency",
        },
    ).json()
    cid = api.post("/api/campaigns", headers=h(s), json={"name": "HQ campaign"}).json()["id"]
    client = api.post("/api/workspaces", json={"name": "Client"}, headers=h(s)).json()
    api.post(f"/api/workspaces/{client['id']}/select", headers=h(s))
    r = api.post(
        "/api/content", headers=h(s), json={"kind": "other", "title": "x", "campaign_id": cid}
    )
    assert r.status_code == 404
    # The database refuses it too, even if the app forgot to check.
    set_tenant_context(db, org_of(s), None)
    db.add(
        ContentItem(
            organization_id=org_of(s),
            workspace_id=uuid.UUID(client["id"]),
            campaign_id=uuid.UUID(cid),
            kind="other",
            title="x",
            body="",
            notes="",
            status="draft",
            version=1,
        )
    )
    with pytest.raises(IntegrityError, match="campaign belongs to another workspace"):
        db.flush()


def test_other_business_sees_nothing(api, db):
    s = register(api, "a@mamaput.ng")
    item = new(api, s)
    api.post("/api/campaigns", headers=h(s), json={"name": "Secret"})
    register(api, "spy@rival.ng", org="Rival")
    assert api.get("/api/content").json() == []
    assert api.get("/api/campaigns").json() == []
    assert api.get(f"/api/content/{item['id']}").status_code == 404
    other_ws = db.scalar(select(Workspace.id))  # whichever is visible to the test session
    assert other_ws is None or isinstance(other_ws, uuid.UUID)


def test_rls_blocks_cross_org_rows(api, db):
    a = register(api, "a@a.ng", org="Alpha")
    b = register(api, "b@b.ng", org="Beta")
    set_tenant_context(db, org_of(b), None)
    ws_b = db.scalar(select(Workspace.id))
    set_tenant_context(db, org_of(a), None)
    db.add(
        Campaign(
            organization_id=org_of(b),
            workspace_id=ws_b,
            name="x",
            description="",
            channels=[],
            status="planning",
        )
    )
    with pytest.raises(DBAPIError):
        db.flush()


# --- Search, calendar, summary ---------------------------------------------------------------


def test_search_calendar_and_summary(api):
    s = register(api, "a@mamaput.ng")
    a = new(api, s, title="Ewedu special", body="green soup")
    new(api, s, title="Jollof", body="party rice 100%_off")
    for x in ("submit", "approve"):
        act(api, s, a["id"], x)
    act(api, s, a["id"], "schedule", scheduled_for=FUTURE)
    assert [i["title"] for i in api.get("/api/content?q=ewedu").json()] == ["Ewedu special"]
    assert len(api.get("/api/content?q=100%25_").json()) == 1  # % and _ are literal
    start = datetime.now(UTC).isoformat()
    end = (datetime.now(UTC) + timedelta(days=7)).isoformat()
    cal = api.get("/api/content", params={"start": start, "end": end}).json()
    assert [i["title"] for i in cal] == ["Ewedu special"]
    summary = api.get("/api/content/summary").json()
    assert summary["scheduled"] == 1 and summary["draft"] == 1


# --- Saving AI work ---------------------------------------------------------------------------

POSTS = {
    "posts": [
        {
            "platform": "instagram",
            "caption": "Hot amala now!",
            "hashtags": ["#amala", "#ibadan"],
            "visual_idea": "steam rising",
            "best_time": "12pm",
        },
        {
            "platform": "instagram",
            "caption": "Weekend jollof",
            "hashtags": [],
            "visual_idea": "",
            "best_time": "",
        },
    ]
}


def test_save_ai_posts_as_drafts(api, db, gemini_setup, network):
    s = register(api, "a@mamaput.ng")
    network(gemini_ok(json.dumps(POSTS)))
    job = api.post(
        "/api/ai/employees/social_media/tasks",
        headers=h(s),
        json={"task": "social_posts", "inputs": {"topic": "Amala"}},
    ).json()
    run_queue(db, org_of(s))
    r = api.post(f"/api/content/from-ai/{job['id']}", headers=h(s), json={"pick": [0]})
    assert r.status_code == 201 and len(r.json()) == 1
    item = r.json()[0]
    assert item["status"] == "draft" and item["channel"] == "instagram"
    assert "#amala #ibadan" in item["body"] and "steam rising" in item["notes"]
    assert item["source_job_id"] == job["id"]
    again = api.post(f"/api/content/from-ai/{job['id']}", headers=h(s), json={})
    assert again.status_code == 409


def test_save_director_plan(api, db, gemini_setup, network):
    s = register(api, "a@mamaput.ng")
    plan = {
        "summary": "Grow lunch orders.",
        "priorities": ["Instagram"],
        "weekly_plan": [{"week": 1, "focus": "x", "actions": ["y"]}],
        "kpis": [],
        "risks": [],
        "delegated_tasks": [],
    }
    network(gemini_ok(json.dumps(plan)))
    job = api.post(
        "/api/ai/employees/director/tasks",
        headers=h(s),
        json={"task": "marketing_plan", "inputs": {}},
    ).json()
    run_queue(db, org_of(s))
    r = api.post(
        f"/api/plans/from-ai/{job['id']}",
        headers=h(s),
        json={"title": "December plan", "period_start": "2026-12-01"},
    )
    assert r.status_code == 201 and r.json()["summary"] == "Grow lunch orders."
    assert r.json()["data"]["priorities"] == ["Instagram"]
    assert (
        api.post(f"/api/content/from-ai/{job['id']}", headers=h(s), json={}).status_code == 400
    )  # a plan is not content
    pid = r.json()["id"]
    assert (
        api.patch(f"/api/plans/{pid}", headers=h(s), json={"status": "active"}).json()["status"]
        == "active"
    )
    second = api.post("/api/plans", headers=h(s), json={"title": "Plan B"}).json()
    api.patch(f"/api/plans/{second['id']}", headers=h(s), json={"status": "active"})
    statuses = {p["title"]: p["status"] for p in api.get("/api/plans").json()}
    assert statuses == {"December plan": "archived", "Plan B": "active"}


def test_unfinished_or_foreign_ai_work_cannot_be_saved(api, db, gemini_setup):
    s = register(api, "a@mamaput.ng")
    job = api.post(
        "/api/ai/employees/social_media/tasks",
        headers=h(s),
        json={"task": "social_posts", "inputs": {"topic": "x"}},
    ).json()
    assert api.post(f"/api/content/from-ai/{job['id']}", headers=h(s), json={}).status_code == 409
    other = register(api, "spy@rival.ng", org="Rival")
    assert (
        api.post(f"/api/content/from-ai/{job['id']}", headers=h(other), json={}).status_code == 404
    )


@pytest.mark.parametrize(
    "emp,task,out,kind,count",
    [
        (
            "ads",
            "ad_copy",
            {
                "variants": [{"headline": "H", "primary_text": "P", "call_to_action": "Order"}] * 3,
                "targeting": {"locations": "Ibadan"},
                "budget_tip": "tip",
            },
            "ad",
            3,
        ),
        (
            "email_whatsapp",
            "email_campaign",
            {
                "subject_lines": ["S1", "S2"],
                "preview_text": "pv",
                "body": "Hello",
                "call_to_action": "Buy",
            },
            "email",
            1,
        ),
        ("email_whatsapp", "whatsapp_broadcast", {"messages": ["a", "b"]}, "whatsapp", 2),
        (
            "content_writer",
            "blog_post",
            {
                "title": "T",
                "meta_description": "m",
                "body_markdown": "## Hi",
                "call_to_action": "c",
            },
            "blog_post",
            1,
        ),
        (
            "designer",
            "creative_brief",
            {
                "concept": "C",
                "layout": "L",
                "text_on_design": "x",
                "colours": ["#fff"],
                "image_prompt": "p",
                "video_scenes": [],
            },
            "design_brief",
            1,
        ),
    ],
)
def test_conversion_shapes(emp, task, out, kind, count):
    items = from_ai.items_from_job(emp, task, out, {"platform": "meta"})
    assert len(items) == count and items[0]["kind"] == kind and items[0]["body"]


def test_non_content_work_is_refused():
    with pytest.raises(from_ai.NotContent):
        from_ai.items_from_job("analyst", "performance_review", {"headline": "x"})
