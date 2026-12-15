"""Email & SMS, stage 4: the campaign builder (auto-fill, preview, approval, test send)."""

import httpx
import pytest

from app.ai import employees
from app.modules.messaging import merge, senders
from tests.test_ai_tasks import h, register
from tests.test_content import add_member
from tests.test_sending_accounts import SMTP, world  # noqa: F401  (fixture)


def lead(api, s, **kw):
    body = {"name": "Ada Obi", "email": "ada@x.ng", "phone": "0803 123 4567"} | kw
    r = api.post("/api/leads", headers=h(s), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def audience(api, s, name="Everyone", **filters):
    r = api.post("/api/messaging/audiences", headers=h(s), json={"name": name, "filters": filters})
    assert r.status_code == 201, r.text
    return r.json()["id"]


def setup(api, email="boss@mamaput.ng", account=True):
    s = register(api, email, org="Mama Put Kitchen")
    lead(api, s, marketing_consent=True, company="Ada Foods")
    lead(api, s, name="Bola", email="bola@x.ng", phone="0805 000 1111", marketing_consent=True)
    aud = audience(api, s)
    if account:
        api.put("/api/messaging/sending-accounts/email/primary", headers=h(s), json=SMTP)
    return s, aud


def new(api, s, **kw):
    body = {
        "name": "December offer",
        "channel": "email",
        "subject": "{{first_name|Friend}}, 20% off jollof",
        "body": "Hi {{first_name|there}},\n\nOrder at https://mamaput.ng/menu",
    } | kw
    r = api.post("/api/messaging/campaigns", headers=h(s), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def act(api, s, cid, action, note=""):
    return api.post(
        f"/api/messaging/campaigns/{cid}/action",
        headers=h(s),
        json={"action": action, "note": note},
    )


# --- Auto-fill ---------------------------------------------------------------------------------


def test_fields_fill_in_with_fallbacks():
    v = {"first_name": "Ada", "name": "Ada Obi", "company": ""}
    assert merge.render("Hi {{first_name}}!", v) == "Hi Ada!"
    assert merge.render("Hi {{ FIRST_NAME | there }}!", {"first_name": ""}) == "Hi there!"
    assert merge.render("Hi {{first_name}}, welcome", {"first_name": ""}) == "Hi, welcome"
    assert merge.render("From {{company|your team}}", v) == "From your team"


def test_field_mistakes_are_caught():
    assert merge.problems("Hi {{first_name|there}}") == []
    assert "not a known field" in merge.problems("Hi {{frist_name}}")[0]
    assert "not a complete field" in merge.problems("Hi {{first_name")[0]
    assert "not a complete field" in merge.problems("Hi first_name}}")[0]


def test_email_html_is_safe():
    out = merge.email_html(
        "Hi <script>alert(1)</script>\nsee https://mamaput.ng/menu.\n\njavascript:alert(1)",
        "Unsubscribe: https://u.example/x",
    )
    assert "<script>" not in out and "&lt;script&gt;" in out
    assert '<a href="https://mamaput.ng/menu" ' in out and "</a>." in out
    assert 'href="javascript' not in out
    assert out.count("<p ") == 3  # two paragraphs + the footer


# --- Preview -----------------------------------------------------------------------------------


def test_preview_shows_real_people(api, world):
    s, aud = setup(api)
    r = api.post(
        "/api/messaging/campaigns/preview",
        headers=h(s),
        json={
            "channel": "email",
            "audience_id": aud,
            "subject": "{{first_name}}, a treat from {{business_name}}",
            "body": "Hi {{first_name|there}},\nThanks, {{company|friend}}!",
        },
    ).json()
    assert r["issues"] == [] and r["reach"]["eligible"] == 2
    ada = next(x for x in r["samples"] if x["name"] == "Ada Obi")
    assert ada["subject"] == "Ada, a treat from Mama Put Kitchen"
    assert ada["text"].startswith("Hi Ada,\nThanks, Ada Foods!")
    assert "agreed to hear from Mama Put Kitchen" in ada["text"] and "Unsubscribe" in ada["text"]
    bola = next(x for x in r["samples"] if x["name"] == "Bola")
    assert "Thanks, friend!" in bola["text"]
    assert any("add a link" in n for n in r["notes"])


def test_preview_lists_mistakes(api, world):
    s, aud = setup(api, account=False)
    r = api.post(
        "/api/messaging/campaigns/preview",
        headers=h(s),
        json={"channel": "email", "body": "Hi {{frist_name}}"},
    ).json()
    text = " ".join(r["issues"])
    assert "subject" in text and "not a known field" in text and "audience" in text
    assert any("sending account" in n for n in r["notes"])
    assert r["samples"][0]["name"] == "Ada Obi (example)"


def test_sms_preview(api, world):
    s, aud = setup(api)
    r = api.post(
        "/api/messaging/campaigns/preview",
        headers=h(s),
        json={"channel": "sms", "audience_id": aud, "body": "Hi {{first_name}}, rice now ₦2,500"},
    ).json()
    ada = next(x for x in r["samples"] if x["name"] == "Ada Obi")
    assert ada["text"] == "Hi Ada, rice now ₦2,500 Reply STOP to opt out."
    assert ada["segments"]["encoding"] == "Unicode" and ada["segments"]["segments"] == 1
    assert any("₦" in n for n in r["notes"])

    long = api.post(
        "/api/messaging/campaigns/preview",
        headers=h(s),
        json={"channel": "sms", "audience_id": aud, "body": "x" * 600, "sms_opt_out": False},
    ).json()
    assert any("4 parts" in n for n in long["notes"])
    assert any("how to stop" in n for n in long["notes"])


# --- Approval ----------------------------------------------------------------------------------


def test_review_and_approval(api, db, world):
    owner, aud = setup(api)
    staff = add_member(api, db, owner, "staff@mamaput.ng")
    c = new(api, staff, subject="")
    r = act(api, staff, c["id"], "submit")
    assert (
        r.status_code == 422
        and "subject" in r.json()["detail"]
        and "audience" in r.json()["detail"]
    )

    api.patch(
        f"/api/messaging/campaigns/{c['id']}",
        headers=h(staff),
        json={"subject": "20% off", "audience_id": aud},
    )
    assert act(api, staff, c["id"], "submit").json()["status"] == "in_review"
    assert act(api, staff, c["id"], "approve").status_code == 403

    waiting = api.get("/api/messaging/campaigns?status=in_review").json()
    assert [x["id"] for x in waiting] == [c["id"]] and waiting[0]["audience_name"] == "Everyone"

    api.post(
        "/api/auth/switch-organization",
        headers=h(owner),
        json={"organization_id": owner["current_organization_id"]},
    )
    owner = register_again(api, "boss@mamaput.ng")
    assert act(api, owner, c["id"], "request_changes").status_code == 422  # needs a reason
    r = act(api, owner, c["id"], "request_changes", "Say the offer ends Friday")
    assert r.json()["status"] == "changes_requested" and r.json()["review_note"]
    assert act(api, owner, c["id"], "submit").json()["status"] == "in_review"
    r = act(api, owner, c["id"], "approve").json()
    assert r["status"] == "approved" and r["approved_at"] and r["review_note"] == ""
    assert [e["action"] for e in r["history"]] == [
        "approve",
        "submit",
        "request_changes",
        "submit",
        "created",
    ]


def register_again(api, email):
    from tests.test_ai_tasks import PW

    api.cookies.clear()
    r = api.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    return r.json()


def test_owner_can_approve_a_draft_and_edits_start_review_again(api, world):
    s, aud = setup(api)
    c = new(api, s, audience_id=aud)
    assert act(api, s, c["id"], "approve").json()["status"] == "approved"
    # Renaming is fine...
    r = api.patch(f"/api/messaging/campaigns/{c['id']}", headers=h(s), json={"name": "Dec offer"})
    assert r.json()["status"] == "approved"
    # ...but changing what people receive needs approval again.
    r = api.patch(f"/api/messaging/campaigns/{c['id']}", headers=h(s), json={"body": "New text"})
    assert r.json()["status"] == "draft" and r.json()["approved_at"] is None
    assert r.json()["history"][0]["action"] == "edited_after_review"
    # Saving the same text again changes nothing.
    r = api.patch(f"/api/messaging/campaigns/{c['id']}", headers=h(s), json={"body": "New text"})
    assert r.json()["history"][0]["action"] == "edited_after_review"


def test_nobody_reachable_blocks_submit(api, world):
    s, _ = setup(api)
    lonely = audience(api, s, "Lost customers", stages=["lost"])
    c = new(api, s, audience_id=lonely)
    r = act(api, s, c["id"], "submit")
    assert r.status_code == 422 and "Nobody in this audience" in r.json()["detail"]


def test_campaign_page_includes_the_check(api, world):
    s, aud = setup(api)
    c = new(api, s, audience_id=aud)
    got = api.get(f"/api/messaging/campaigns/{c['id']}").json()
    assert got["check"]["issues"] == [] and len(got["check"]["samples"]) == 2


def test_sms_body_limit(api, world):
    s, _ = setup(api)
    r = api.post(
        "/api/messaging/campaigns",
        headers=h(s),
        json={"name": "x", "channel": "sms", "body": "x" * 1001},
    )
    assert r.status_code == 422


# --- Test send ---------------------------------------------------------------------------------


def test_test_email_is_filled_in_like_the_first_person(api, world):
    s, aud = setup(api)
    c = new(api, s, audience_id=aud)
    r = api.post(f"/api/messaging/campaigns/{c['id']}/test-send", headers=h(s), json={}).json()
    assert r["ok"] is True and "boss@mamaput.ng" in r["message"]
    (msg,) = world["sent"]
    assert msg["To"] == "boss@mamaput.ng" and msg["Subject"].startswith("[Test] ")
    assert "Unsubscribe" in msg.get_body(("plain",)).get_content()
    html = msg.get_body(("html",)).get_content()
    assert '<a href="https://mamaput.ng/menu"' in html


def test_test_sms(api, world, monkeypatch):
    s, aud = setup(api)
    sent = []

    def handler(request):
        sent.append(request)
        return httpx.Response(200, json={"message_id": "1"})

    world["dns"]["sms.provider.ng"] = "93.184.216.34"
    monkeypatch.setattr(senders, "_transport", httpx.MockTransport(handler))
    api.put(
        "/api/messaging/sending-accounts/sms/primary",
        headers=h(s),
        json={"provider": "http_sms", "url": "https://sms.provider.ng/send", "secret": "k"},
    )
    c = new(api, s, channel="sms", audience_id=aud, body="Hi {{first_name}}, jollof is ready")
    r = api.post(f"/api/messaging/campaigns/{c['id']}/test-send", headers=h(s), json={})
    assert r.status_code == 422  # a test SMS needs your number
    r = api.post(
        f"/api/messaging/campaigns/{c['id']}/test-send", headers=h(s), json={"to": "0809 111 2222"}
    ).json()
    assert r["ok"] is True
    import json as _json

    body = _json.loads(sent[-1].content)
    assert body["to"] == "+2348091112222"
    assert body["message"].startswith("Hi ") and body["message"].endswith("Reply STOP to opt out.")


def test_test_send_needs_an_account(api, world):
    s, aud = setup(api, account=False)
    c = new(api, s, audience_id=aud)
    r = api.post(f"/api/messaging/campaigns/{c['id']}/test-send", headers=h(s), json={})
    assert r.status_code == 409


# --- Housekeeping ------------------------------------------------------------------------------


def test_viewer_cannot_create_and_other_businesses_cannot_see(api, db, world):
    owner, aud = setup(api)
    c = new(api, owner, audience_id=aud)
    viewer = add_member(api, db, owner, "look@mamaput.ng", role="viewer")
    r = api.post("/api/messaging/campaigns", headers=h(viewer), json={"name": "x"})
    assert r.status_code == 403
    assert api.get("/api/messaging/campaigns").status_code == 200

    other = register(api, "b@lagosbakes.ng", org="Lagos Bakes")
    assert api.get(f"/api/messaging/campaigns/{c['id']}").status_code == 404
    assert api.get("/api/messaging/campaigns").json() == []
    r = api.post(
        "/api/messaging/campaigns",
        headers=h(other),
        json={"name": "x", "audience_id": aud},
    )
    assert r.status_code == 404  # cannot use another business's audience


def test_delete(api, world):
    s, aud = setup(api)
    c = new(api, s, audience_id=aud)
    assert api.delete(f"/api/messaging/campaigns/{c['id']}", headers=h(s)).status_code == 204
    assert api.get(f"/api/messaging/campaigns/{c['id']}").status_code == 404


@pytest.mark.parametrize("task", ["email_campaign", "sms_campaign"])
def test_ai_marketer_writes_with_fields(task):
    _, t = employees.find_task("email_whatsapp", task)
    assert "{{first_name|there}}" in " ".join(t.output.values())
