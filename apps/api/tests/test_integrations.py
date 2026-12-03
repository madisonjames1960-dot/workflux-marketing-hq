"""Phase 7: integrations (webhook, Facebook Page) and automatic posting."""

import hashlib
import hmac
import json
import socket
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from sqlalchemy import func, select

from app.ai import jobs
from app.ai.models import AIJobQueue
from app.core.config import get_settings
from app.core.tenancy import clear_tenant_context, set_tenant_context
from app.modules.integrations import publishers
from app.modules.integrations.models import ConnectedAccount
from tests.test_ai_tasks import ai_test_mode, h, org_of, register  # noqa: F401
from tests.test_content import act, add_member, new

PUBLIC = [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


@pytest.fixture(autouse=True)
def fake_dns_and_network(monkeypatch):
    def resolver(host, port, **kw):
        table = {
            "hooks.example.org": "93.184.216.34",
            "evil.example.org": "169.254.169.254",
            "inside.example.org": "10.0.0.5",
        }
        if host not in table:
            raise socket.gaierror("not found")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (table[host], port))]

    monkeypatch.setattr(publishers, "_resolver", resolver)
    sent: list[httpx.Request] = []
    answers: list = []

    def handler(request):
        sent.append(request)
        return answers.pop(0) if answers else httpx.Response(200, json={"ok": True})

    monkeypatch.setattr(publishers, "_transport", httpx.MockTransport(handler))
    return {"sent": sent, "answers": answers}


def webhook(api, s, url="https://hooks.example.org/in"):
    return api.post("/api/integrations/webhook", headers=h(s), json={"name": "Zapier", "url": url})


def approved_item(api, s, **kw):
    item = new(api, s, **kw)
    act(api, s, item["id"], "submit")
    act(api, s, item["id"], "approve")
    return item


def run_due(db, org_id):
    clear_tenant_context(db)
    db.execute(AIJobQueue.__table__.update().values(run_after=func.now()))
    out = []
    while (c := jobs.claim_next(db)) is not None:
        out.append(jobs.run_job(db, *c))
        db.commit()
        clear_tenant_context(db)
    set_tenant_context(db, org_id, None)
    return out


@pytest.mark.parametrize(
    "url,msg",
    [
        ("http://hooks.example.org/in", "https"),
        ("https://localhost/x", "Local"),
        ("https://evil.example.org/x", "Private"),  # cloud metadata address
        ("https://inside.example.org/x", "Private"),
        ("https://user:pw@hooks.example.org/x", "user name"),
        ("https://nowhere.example.org/x", "could not be found"),
    ],
)
def test_webhook_address_rules(api, url, msg):
    s = register(api, "a@mamaput.ng")
    r = webhook(api, s, url)
    assert r.status_code == 422 and msg in r.json()["detail"]


def test_webhook_secret_shown_once_and_stored_encrypted(api, db):
    s = register(api, "a@mamaput.ng")
    r = webhook(api, s)
    assert r.status_code == 201 and r.json()["signing_secret"].startswith("whsec_")
    assert r.json()["target"] == "hooks.example.org"
    listed = api.get("/api/integrations").json()["accounts"][0]
    assert "signing_secret" not in listed and "url" not in json.dumps(listed)
    set_tenant_context(db, org_of(s), None)
    acc = db.scalar(select(ConnectedAccount))
    assert r.json()["signing_secret"] not in (acc.secret_encrypted or "")


def test_scheduled_post_goes_out_signed_at_its_time(api, db, fake_dns_and_network):
    s = register(api, "a@mamaput.ng")
    hook = webhook(api, s).json()
    item = approved_item(api, s, publish_account_id=hook["id"])
    when = (datetime.now(UTC) + timedelta(hours=2)).isoformat()
    assert act(api, s, item["id"], "schedule", scheduled_for=when).status_code == 200
    clear_tenant_context(db)
    assert jobs.claim_next(db) is None  # not due yet
    db.rollback()

    assert run_due(db, org_of(s)) == ["succeeded"]
    req = fake_dns_and_network["sent"][-1]
    body = req.content
    good = (
        "sha256="
        + hmac.new(
            hook["signing_secret"].encode(),
            req.headers["x-workflux-timestamp"].encode() + b"." + body,
            hashlib.sha256,
        ).hexdigest()
    )
    assert req.headers["x-workflux-signature"] == good
    assert json.loads(body)["content"]["text"] == "Hot amala today!"
    got = api.get(f"/api/content/{item['id']}").json()
    assert got["item"]["status"] == "published"
    assert got["history"][-1]["comment"] == "Posted automatically to Zapier"
    log = api.get(f"/api/integrations/attempts?content={item['id']}").json()
    assert log[0]["status"] == "ok"


def test_edited_after_scheduling_is_not_sent(api, db, fake_dns_and_network):
    s = register(api, "a@mamaput.ng")
    hook = webhook(api, s).json()
    item = approved_item(api, s, publish_account_id=hook["id"])
    act(
        api,
        s,
        item["id"],
        "schedule",
        scheduled_for=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    )
    api.patch(f"/api/content/{item['id']}", headers=h(s), json={"body": "Sneaky change"})
    assert run_due(db, org_of(s)) == ["succeeded"]  # the task ran ...
    assert fake_dns_and_network["sent"] == []  # ... and sent nothing
    assert api.get(f"/api/content/{item['id']}").json()["item"]["status"] == "draft"


def test_changing_destination_unschedules(api, db):
    s = register(api, "a@mamaput.ng")
    a = webhook(api, s).json()
    b = api.post(
        "/api/integrations/webhook",
        headers=h(s),
        json={"name": "Make", "url": "https://hooks.example.org/b"},
    ).json()
    item = approved_item(api, s, publish_account_id=a["id"])
    act(
        api,
        s,
        item["id"],
        "schedule",
        scheduled_for=(datetime.now(UTC) + timedelta(hours=1)).isoformat(),
    )
    r = api.patch(f"/api/content/{item['id']}", headers=h(s), json={"publish_account_id": b["id"]})
    assert r.json()["status"] == "approved" and r.json()["version"] == 1


def test_publish_now_and_retry_then_fail(api, db, fake_dns_and_network):
    s = register(api, "a@mamaput.ng")
    hook = webhook(api, s).json()
    item = approved_item(api, s)
    r = act(api, s, item["id"], "publish_now")
    assert r.status_code == 400 and "Choose where" in r.json()["detail"]
    api.patch(f"/api/content/{item['id']}", headers=h(s), json={"publish_account_id": hook["id"]})
    fake_dns_and_network["answers"].extend([httpx.Response(503), httpx.Response(404)])
    assert act(api, s, item["id"], "publish_now").json()["status"] == "scheduled"
    assert run_due(db, org_of(s)) == ["queued"]  # 503: try again later
    assert run_due(db, org_of(s)) == ["failed"]  # 404: give up, mark the connection
    acc = api.get("/api/integrations").json()["accounts"][0]
    assert acc["status"] == "error" and "404" in acc["last_error"]
    statuses = [a["status"] for a in api.get("/api/integrations/attempts").json()]
    assert statuses == ["error", "error"]
    assert api.get(f"/api/content/{item['id']}").json()["item"]["status"] == "scheduled"


def test_no_double_posting(api, db, fake_dns_and_network):
    s = register(api, "a@mamaput.ng")
    hook = webhook(api, s).json()
    item = approved_item(api, s, publish_account_id=hook["id"])
    act(
        api,
        s,
        item["id"],
        "schedule",
        scheduled_for=(datetime.now(UTC) + timedelta(minutes=5)).isoformat(),
    )
    act(api, s, item["id"], "publish_now")
    assert run_due(db, org_of(s)) == ["succeeded", "succeeded"]
    assert len(fake_dns_and_network["sent"]) == 1


def test_test_button_and_disable(api, fake_dns_and_network):
    s = register(api, "a@mamaput.ng")
    hook = webhook(api, s).json()
    assert api.post(f"/api/integrations/{hook['id']}/test", headers=h(s)).json()["ok"] is True
    assert json.loads(fake_dns_and_network["sent"][-1].content)["event"] == "test"
    api.patch(f"/api/integrations/{hook['id']}", headers=h(s), json={"status": "disabled"})
    item = approved_item(api, s, publish_account_id=hook["id"])
    r = act(api, s, item["id"], "publish_now")
    assert r.status_code == 400 and "switched off" in r.json()["detail"]


def test_other_workspace_cannot_use_my_connection(api, db):
    s = register(api, "a@mamaput.ng")
    hook = webhook(api, s).json()
    other = register(api, "spy@rival.ng", org="Rival")
    r = api.post(
        "/api/content",
        headers=h(other),
        json={"kind": "other", "title": "x", "publish_account_id": hook["id"]},
    )
    assert r.status_code == 404
    assert api.get("/api/integrations").json()["accounts"] == []
    assert api.post(f"/api/integrations/{hook['id']}/test", headers=h(other)).status_code == 404


def test_member_cannot_manage_integrations(api, db):
    owner = register(api, "boss@mamaput.ng")
    staff = add_member(api, db, owner, "staff@mamaput.ng")
    assert webhook(api, staff).status_code == 403


# --- Facebook Page -------------------------------------------------------------------------


def test_facebook_needs_setup(api):
    s = register(api, "a@mamaput.ng")
    assert api.post("/api/integrations/facebook/start", headers=h(s)).status_code == 503
    fb = [
        x
        for x in api.get("/api/integrations").json()["available"]
        if x["provider"] == "facebook_page"
    ][0]
    assert fb["ready"] is False


def test_facebook_connect_and_post(api, db, monkeypatch, fake_dns_and_network):
    st = get_settings()
    monkeypatch.setattr(st, "meta_app_id", "123")
    monkeypatch.setattr(st, "meta_app_secret", "app-secret")
    monkeypatch.setattr(st, "api_public_url", "https://app.example.org")
    s = register(api, "a@mamaput.ng")
    url = api.post("/api/integrations/facebook/start", headers=h(s)).json()["url"]
    q = parse_qs(urlsplit(url).query)
    assert q["redirect_uri"] == ["https://app.example.org/api/integrations/facebook/callback"]
    assert "pages_manage_posts" in q["scope"][0]
    state = q["state"][0]

    fake_dns_and_network["answers"].extend(
        [
            httpx.Response(200, json={"access_token": "USER-TOKEN"}),
            httpx.Response(
                200,
                json={"data": [{"id": "555", "name": "Mama Put", "access_token": "PAGE-TOKEN"}]},
            ),
        ]
    )
    r = api.get(
        "/api/integrations/facebook/callback",
        params={"code": "abc", "state": state},
        follow_redirects=False,
    )
    assert r.status_code == 303 and "facebook=connected" in r.headers["location"]
    acc = api.get("/api/integrations").json()["accounts"][0]
    assert acc["provider"] == "facebook_page" and acc["target"] == "555"
    set_tenant_context(db, org_of(s), None)
    assert "PAGE-TOKEN" not in db.scalar(select(ConnectedAccount)).secret_encrypted

    item = approved_item(api, s, publish_account_id=acc["id"])
    fake_dns_and_network["answers"].append(httpx.Response(200, json={"id": "555_99"}))
    act(api, s, item["id"], "publish_now")
    assert run_due(db, org_of(s)) == ["succeeded"]
    post = fake_dns_and_network["sent"][-1]
    assert (
        str(post.url).endswith("/555/feed") and post.headers["authorization"] == "Bearer PAGE-TOKEN"
    )
    assert "PAGE-TOKEN" not in str(post.url)
    log = api.get("/api/integrations/attempts").json()[0]
    assert log["external_id"] == "555_99"


def test_facebook_state_is_checked(api, monkeypatch):
    st = get_settings()
    monkeypatch.setattr(st, "meta_app_id", "123")
    monkeypatch.setattr(st, "meta_app_secret", "x")
    monkeypatch.setattr(st, "api_public_url", "https://app.example.org")
    s = register(api, "a@mamaput.ng")
    state = parse_qs(
        urlsplit(api.post("/api/integrations/facebook/start", headers=h(s)).json()["url"]).query
    )["state"][0]
    forged = state[:-2] + ("aa" if not state.endswith("aa") else "bb")
    assert (
        api.get(
            "/api/integrations/facebook/callback", params={"code": "x", "state": forged}
        ).status_code
        == 400
    )
    register(api, "other@x.ng", org="Other Org")  # someone else finishing the flow
    assert (
        api.get(
            "/api/integrations/facebook/callback", params={"code": "x", "state": state}
        ).status_code
        == 400
    )
    assert uuid
