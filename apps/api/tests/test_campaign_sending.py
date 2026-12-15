"""Email & SMS, stage 5: the sending engine, tracking links, unsubscribe and STOP replies."""

import base64
import hashlib
import hmac
import re
import smtplib
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, unquote, urlsplit

import httpx
import pytest
from sqlalchemy import select

from app.core.tenancy import set_tenant_context
from app.modules.crm.models import Lead
from app.modules.messaging import engine, senders
from app.modules.messaging.models import MessageDelivery, Suppression
from tests.test_ai_tasks import h, org_of, register, run_queue
from tests.test_content import add_member
from tests.test_message_campaigns import act, audience, lead, new
from tests.test_sending_accounts import SMTP, FakeSMTP, world  # noqa: F401  (fixture)

SID = "AC" + "a" * 32
TOKEN = "b" * 32


class PickySMTP(FakeSMTP):
    """Refuses some addresses for good, and drops the line for others (temporary)."""

    def send_message(self, msg):
        to = msg["To"]
        if to in self.world.get("refuse", set()):
            raise smtplib.SMTPRecipientsRefused({to: (550, b"no such user")})
        if to in self.world.get("flaky", set()):
            raise smtplib.SMTPServerDisconnected("gone")
        return super().send_message(msg)


@pytest.fixture
def mail(world, monkeypatch):  # noqa: F811
    monkeypatch.setattr(senders, "_smtp_factory", lambda config, ip: PickySMTP(world, config, ip))
    monkeypatch.setattr(engine, "GAP", timedelta(0))
    return world


def ready(api, s, n=2, **campaign):
    """n leads who agreed, an audience, an SMTP account and an approved campaign."""
    names = ["Ada Obi", "Bola Ade", "Chi Eze", "Dayo Ola", "Efe Uba"][:n]
    for i, name in enumerate(names):
        lead(
            api,
            s,
            name=name,
            email=f"{name.split()[0].lower()}@x.ng",
            phone=f"0803 000 00{i:02d}",
            marketing_consent=True,
        )
    aud = audience(api, s)
    api.put("/api/messaging/sending-accounts/email/primary", headers=h(s), json=SMTP)
    c = new(api, s, audience_id=aud, **campaign)
    assert act(api, s, c["id"], "approve").json()["status"] == "approved"
    return c


def send(api, s, cid, at=None):
    return api.post(
        f"/api/messaging/campaigns/{cid}/send", headers=h(s), json={"at": at} if at else {}
    )


def get(api, cid):
    return api.get(f"/api/messaging/campaigns/{cid}").json()


# --- Sending -----------------------------------------------------------------------------------


def test_send_now_reaches_everyone_with_their_own_message(api, db, mail):
    s = register(api, "boss@mamaput.ng", org="Mama Put Kitchen")
    c = ready(api, s)
    r = send(api, s, c["id"])
    assert r.status_code == 200 and r.json()["status"] == "scheduled"
    run_queue(db, org_of(s))

    got = get(api, c["id"])
    assert got["status"] == "sent" and got["finished_at"]
    rep = got["report"]
    assert (rep["total"], rep["sent"], rep["failed"], rep["queued"]) == (2, 2, 0, 0)
    sent = {m["To"]: m for m in mail["sent"]}
    assert set(sent) == {"ada@x.ng", "bola@x.ng"}
    ada = sent["ada@x.ng"]
    assert ada["Subject"] == "Ada, 20% off jollof"
    assert ada["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"
    assert "/api/public/u/" in ada["List-Unsubscribe"]
    text = ada.get_body(("plain",)).get_content()
    assert text.startswith("Hi Ada,") and "/u/" in text
    html = ada.get_body(("html",)).get_content()
    assert "/api/public/o/" in html  # open pixel
    assert "/api/public/c/" in html and 'href="https://mamaput.ng/menu"' not in html
    # Sent messages are saved even though the job commits as it goes.
    set_tenant_context(db, org_of(s), None)
    assert {d.status for d in db.scalars(select(MessageDelivery))} == {"sent"}


def test_only_approved_campaigns_by_approvers(api, db, mail):
    owner = register(api, "boss@mamaput.ng")
    c = ready(api, owner)
    staff = add_member(api, db, owner, "staff@mamaput.ng")
    assert send(api, staff, c["id"]).status_code == 403
    from tests.test_message_campaigns import register_again

    owner = register_again(api, "boss@mamaput.ng")
    d = new(api, owner, name="Draft one")
    assert send(api, owner, d["id"]).status_code == 409


def due_now(db):
    """Let every waiting job run now (the test database clock stands still)."""
    from app.ai.models import AIJobQueue

    for q in db.scalars(select(AIJobQueue)):
        q.run_after = datetime.now(UTC) - timedelta(days=1)
    db.flush()


def test_people_are_checked_again_right_before_sending(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s, n=3)
    api.put(
        "/api/messaging/sending-accounts/email/primary",
        headers=h(s),
        json={k: v for k, v in SMTP.items() if k != "secret"} | {"hourly_limit": 1},
    )
    send(api, s, c["id"])
    run_queue(db, org_of(s))  # starts: all 3 are fixed as recipients, 1 is sent
    # While it waits for the next hour, one person withdraws consent and one opts out.
    first = mail["sent"][0]["To"]
    withdraws, opts_out = sorted({"ada@x.ng", "bola@x.ng", "chi@x.ng"} - {first})
    api.put(
        "/api/messaging/sending-accounts/email/primary",
        headers=h(s),
        json={k: v for k, v in SMTP.items() if k != "secret"} | {"hourly_limit": 100},
    )
    leads = {x["email"]: x for x in api.get("/api/leads").json()}
    api.patch(
        f"/api/leads/{leads[withdraws]['id']}", headers=h(s), json={"marketing_consent": False}
    )
    api.post(
        "/api/messaging/do-not-contact",
        headers=h(s),
        json={"channel": "email", "values": opts_out},
    )
    due_now(db)
    run_queue(db, org_of(s))
    assert [m["To"] for m in mail["sent"]] == [first]
    rep = get(api, c["id"])["report"]
    assert rep["sent"] == 1 and rep["skipped"] == 2 and get(api, c["id"])["status"] == "sent"
    skipped = api.get(f"/api/messaging/campaigns/{c['id']}/deliveries?show=skipped").json()
    assert {x["error"] for x in skipped} == {
        "No longer agreed to messages",
        "On the do-not-contact list",
    }


def test_hourly_limit_pauses_and_carries_on(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s, n=3)
    api.put(
        "/api/messaging/sending-accounts/email/primary",
        headers=h(s),
        json={k: v for k, v in SMTP.items() if k != "secret"} | {"hourly_limit": 2},
    )
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    due_now(db)
    run_queue(db, org_of(s))
    got = get(api, c["id"])
    assert got["status"] == "sending" and len(mail["sent"]) == 2
    assert "Hourly limit reached (2 an hour)" in got["send_note"]
    assert got["report"]["queued"] == 1


def test_backup_takes_over_when_main_account_fails(api, db, mail, monkeypatch):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s)
    api.put(
        "/api/messaging/sending-accounts/email/primary",
        headers=h(s),
        json=SMTP | {"secret": "wrong-password"},
    )
    resend = []
    monkeypatch.setattr(
        senders,
        "_transport",
        httpx.MockTransport(lambda r: resend.append(r) or httpx.Response(200, json={"id": "re1"})),
    )
    api.put(
        "/api/messaging/sending-accounts/email/backup",
        headers=h(s),
        json={"provider": "resend", "from_email": "hello@mamaput.ng", "secret": "re_good"},
    )
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    got = get(api, c["id"])
    assert got["status"] == "sent" and got["report"]["via_backup"] == 2
    assert len(resend) == 2 and mail["sent"] == []
    assert "backup" in got["send_note"]


def test_broken_account_pauses_instead_of_failing_everyone(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s)
    api.put(
        "/api/messaging/sending-accounts/email/primary",
        headers=h(s),
        json=SMTP | {"secret": "wrong-password"},
    )
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    got = get(api, c["id"])
    assert got["status"] == "sending" and got["report"]["queued"] == 2
    assert got["report"]["failed"] == 0 and "refused the username or password" in got["send_note"]
    set_tenant_context(db, org_of(s), None)
    assert {d.attempts for d in db.scalars(select(MessageDelivery))} == {0}


def test_bad_address_fails_and_goes_on_the_list(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s)
    mail["refuse"] = {"bola@x.ng"}
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    got = get(api, c["id"])
    assert got["status"] == "sent" and got["report"]["sent"] == 1 and got["report"]["failed"] == 1
    failed = api.get(f"/api/messaging/campaigns/{c['id']}/deliveries?show=failed").json()
    assert failed[0]["address"] == "bola@x.ng" and "refused this address" in failed[0]["error"]
    dnc = api.get("/api/messaging/do-not-contact").json()["items"]
    assert dnc[0]["value"] == "bola@x.ng" and dnc[0]["reason"] == "bounced"


def test_temporary_problems_are_retried_later(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s)
    mail["flaky"] = {"bola@x.ng"}
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    got = get(api, c["id"])
    assert got["status"] == "sending" and got["report"]["retrying"] == 1
    set_tenant_context(db, org_of(s), None)
    bola = db.scalar(select(MessageDelivery).where(MessageDelivery.address == "bola@x.ng"))
    assert bola.attempts == 1 and bola.next_attempt_at > datetime.now(UTC)
    # Later the server is fine again.
    mail["flaky"] = set()
    bola.next_attempt_at = datetime.now(UTC) - timedelta(seconds=1)
    db.flush()
    due_now(db)
    run_queue(db, org_of(s))
    assert get(api, c["id"])["status"] == "sent"


def test_schedule_unschedule_and_cancel(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s, n=3)
    later = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    r = send(api, s, c["id"], at=later)
    assert r.json()["status"] == "scheduled" and r.json()["scheduled_at"]
    run_queue(db, org_of(s))
    assert mail["sent"] == []  # not due yet
    assert (
        send(api, s, c["id"], at=(datetime.now(UTC) + timedelta(days=90)).isoformat()).status_code
        == 409
    )
    # Nothing sent yet: stopping puts it back to approved.
    r = api.post(f"/api/messaging/campaigns/{c['id']}/cancel", headers=h(s))
    assert r.json()["status"] == "approved"
    assert (
        api.patch(
            f"/api/messaging/campaigns/{c['id']}", headers=h(s), json={"name": "Renamed"}
        ).status_code
        == 200
    )

    # While sending: stop for good; nobody else gets it.
    api.put(
        "/api/messaging/sending-accounts/email/primary",
        headers=h(s),
        json={k: v for k, v in SMTP.items() if k != "secret"} | {"hourly_limit": 1},
    )
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    r = api.post(f"/api/messaging/campaigns/{c['id']}/cancel", headers=h(s)).json()
    assert r["status"] == "cancelled" and r["report"]["sent"] == 1 and r["report"]["skipped"] == 2
    assert len(mail["sent"]) == 1


def test_far_future_schedule_is_refused(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s)
    r = send(api, s, c["id"], at=(datetime.now(UTC) + timedelta(days=90)).isoformat())
    assert r.status_code == 422


def test_sending_jobs_stay_off_the_tasks_page(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s)
    send(api, s, c["id"])
    assert all(j["kind"] != "campaign_send" for j in api.get("/api/ai/jobs").json())


# --- Links in the email ------------------------------------------------------------------------


def _links(mail, to):
    msg = next(m for m in mail["sent"] if m["To"] == to)
    html = msg.get_body(("html",)).get_content()
    unsub = re.search(r"/u/([A-Za-z0-9_\-.]+)", msg.get_body(("plain",)).get_content()).group(1)
    click = next(u for u in re.findall(r'href="([^"]+)"', html) if "/api/public/c/" in u)
    pixel = re.search(r'src="[^"]*(/api/public/o/[^"]+)"', html).group(1)
    return unsub, click.replace("&amp;", "&"), pixel


def test_unsubscribe_link(api, db, mail):
    s = register(api, "boss@mamaput.ng", org="Mama Put Kitchen")
    c = ready(api, s)
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    token, _, _ = _links(mail, "ada@x.ng")
    api.cookies.clear()
    info = api.get(f"/api/public/u/{token}").json()
    assert info == {"business": "Mama Put Kitchen", "unsubscribed": False}
    assert api.post(f"/api/public/u/{token}").json()["unsubscribed"] is True
    assert api.post(f"/api/public/u/{token}").status_code == 200  # twice is fine
    assert api.get(f"/api/public/u/{token[:-2]}xx").status_code == 404  # tampered
    assert api.get("/api/public/u/nonsense").status_code == 404

    set_tenant_context(db, org_of(s), None)
    sup = db.scalar(select(Suppression).where(Suppression.value == "ada@x.ng"))
    assert sup.reason == "unsubscribed"
    ada = db.scalar(select(Lead).where(Lead.email == "ada@x.ng"))
    assert ada.marketing_consent is False
    assert get_report(api, s, c["id"])["unsubscribed"] == 1


def get_report(api, s, cid):
    from tests.test_message_campaigns import register_again

    register_again(api, "boss@mamaput.ng")
    return get(api, cid)["report"]


def test_open_and_click(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s)
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    _, click, pixel = _links(mail, "ada@x.ng")
    api.cookies.clear()
    r = api.get(pixel)
    assert r.status_code == 200 and r.headers["content-type"] == "image/gif"

    path = urlsplit(click)
    r = api.get(f"{path.path}?{path.query}", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "https://mamaput.ng/menu"
    q = parse_qs(path.query)
    token = path.path.rsplit("/", 1)[-1]
    bad = api.get(
        f"/api/public/c/{token}",
        params={"u": "https://evil.example", "s": q["s"][0]},
        follow_redirects=False,
    )
    assert bad.status_code == 404  # cannot be turned into a redirect to anywhere else
    assert unquote(q["u"][0]) == "https://mamaput.ng/menu"
    rep = get_report(api, s, c["id"])
    assert rep["opened"] == 1 and rep["clicked"] == 1


# --- SMS ---------------------------------------------------------------------------------------


def twilio_sig(url, params):
    data = url + "".join(f"{k}{params[k]}" for k in sorted(params))
    return base64.b64encode(hmac.new(TOKEN.encode(), data.encode(), hashlib.sha1).digest()).decode()


@pytest.fixture
def twilio(mail, monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        if request.method == "GET":
            return httpx.Response(200, json={"status": "active"})
        return httpx.Response(201, json={"sid": f"SM{len(calls)}"})

    monkeypatch.setattr(senders, "_transport", httpx.MockTransport(handler))
    return calls


def sms_ready(api, s):
    for name, phone in (("Ada Obi", "0803 000 0001"), ("Bola Ade", "0803 000 0002")):
        lead(api, s, name=name, email=None, phone=phone, marketing_consent=True)
    aud = audience(api, s)
    r = api.put(
        "/api/messaging/sending-accounts/sms/primary",
        headers=h(s),
        json={"provider": "twilio", "account_sid": SID, "sender": "MamaPut", "secret": TOKEN},
    )
    c = new(api, s, channel="sms", audience_id=aud, body="Hi {{first_name}}, jollof is ready")
    act(api, s, c["id"], "approve")
    return c, r.json()["inbound_url"]


def test_sms_campaign_with_delivery_reports(api, db, twilio):
    s = register(api, "boss@mamaput.ng")
    c, _ = sms_ready(api, s)
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    posts = [parse_qs(r.content.decode()) for r in twilio if r.method == "POST"]
    assert {p["To"][0] for p in posts} == {"+2348030000001", "+2348030000002"}
    assert all(p["Body"][0].endswith("Reply STOP to opt out.") for p in posts)
    callback = posts[0]["StatusCallback"][0]
    assert "/api/public/sms/status/" in callback

    api.cookies.clear()
    params = {"MessageStatus": "delivered", "MessageSid": "SM1"}
    path = urlsplit(callback).path
    r = api.post(path, data=params, headers={"X-Twilio-Signature": twilio_sig(callback, params)})
    assert r.status_code == 204
    r = api.post(path, data=params, headers={"X-Twilio-Signature": "forged"})
    assert r.status_code == 403
    assert get_report(api, s, c["id"])["delivered"] == 1


def test_stop_reply_from_twilio(api, db, twilio):
    s = register(api, "boss@mamaput.ng")
    _, inbound = sms_ready(api, s)
    assert "/api/public/sms/twilio/" in inbound
    api.cookies.clear()
    params = {"From": "+2348030000001", "Body": "STOP please", "To": "MamaPut"}
    path = urlsplit(inbound).path
    assert api.post(path, data=params, headers={"X-Twilio-Signature": "forged"}).status_code == 403
    r = api.post(path, data=params, headers={"X-Twilio-Signature": twilio_sig(inbound, params)})
    assert r.status_code == 200 and "<Response/>" in r.text
    set_tenant_context(db, org_of(s), None)
    sup = db.scalar(select(Suppression).where(Suppression.value == "+2348030000001"))
    assert sup.reason == "stop_reply"
    ada = db.scalar(select(Lead).where(Lead.name == "Ada Obi"))
    assert ada.marketing_consent is False
    # A normal reply changes nothing.
    params = {"From": "+2348030000002", "Body": "Thanks, I will order"}
    api.post(path, data=params, headers={"X-Twilio-Signature": twilio_sig(inbound, params)})
    assert db.scalar(select(Suppression).where(Suppression.value == "+2348030000002")) is None


def test_stop_reply_from_another_sms_company(api, db, world):  # noqa: F811
    s = register(api, "boss@mamaput.ng")
    world["dns"]["sms.provider.ng"] = "93.184.216.34"
    r = api.put(
        "/api/messaging/sending-accounts/sms/primary",
        headers=h(s),
        json={"provider": "http_sms", "url": "https://sms.provider.ng/send", "secret": "k"},
    )
    inbound = r.json()["inbound_url"]
    assert "/api/public/sms/inbound/" in inbound
    api.cookies.clear()
    path = urlsplit(inbound).path
    r = api.get(path, params={"msisdn": "2348031112222", "text": "Stop"})
    assert r.json() == {"ok": True, "opted_out": True}
    r = api.post(path, json={"sender": "08031113333", "message": "hello"})
    assert r.json()["opted_out"] is False
    assert api.get("/api/public/sms/inbound/" + "x" * 30 + ".y").status_code == 404
    set_tenant_context(db, org_of(s), None)
    assert db.scalar(select(Suppression).where(Suppression.value == "+2348031112222")).reason == (
        "stop_reply"
    )


def test_tokens_from_one_business_cannot_touch_another(api, db, mail):
    s = register(api, "boss@mamaput.ng")
    c = ready(api, s)
    send(api, s, c["id"])
    run_queue(db, org_of(s))
    token, _, _ = _links(mail, "ada@x.ng")
    from app.modules.messaging import tracking

    org, delivery = tracking.read("delivery", token)
    forged = (
        tracking.make("delivery", uuid.uuid4(), delivery).split(".")[0] + "." + token.split(".")[1]
    )
    api.cookies.clear()
    assert api.post(f"/api/public/u/{forged}").status_code == 404
    assert tracking.read("sms-inbound", token) is None  # a token only works for its purpose
