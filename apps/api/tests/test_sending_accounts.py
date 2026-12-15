"""Email & SMS, stage 2: the business's own sending accounts (SMTP, Resend, any HTTP API)."""

import json
import smtplib
import socket

import httpx
import pytest
from sqlalchemy import select

from app.core.tenancy import set_tenant_context
from app.modules.audit.models import AuditEvent
from app.modules.integrations import publishers
from app.modules.messaging import dnscheck, senders
from app.modules.messaging.models import SendingAccount
from tests.test_ai_tasks import h, org_of, register
from tests.test_content import add_member

PUBLIC = "93.184.216.34"
PRIVATE = "10.0.0.5"


class FakeSMTP:
    """Stands in for a real mail server and remembers what happened."""

    def __init__(self, world, config, ip):
        self.world, self.config, self.ip = world, config, ip
        world["connections"].append((config["host"], ip, config["security"]))

    def login(self, user, password):
        if password != self.world["password"]:
            raise smtplib.SMTPAuthenticationError(535, b"bad credentials")
        self.world["logins"].append(user)

    def noop(self):
        return (250, b"ok")

    def send_message(self, msg):
        self.world["sent"].append(msg)
        return {}

    def quit(self):
        pass


@pytest.fixture
def world(monkeypatch):
    w = {
        "dns": {"smtp.mamaput.ng": PUBLIC, "api.mailer.ng": PUBLIC, "evil.ng": PRIVATE},
        "connections": [],
        "logins": [],
        "sent": [],
        "http": [],
        "password": "right-password",
        "resend_domains": [{"name": "mamaput.ng", "status": "verified"}],
        "http_status": 200,
    }

    def resolver(host, port, *a, **kw):
        ip = w["dns"].get(host)
        if ip is None:
            raise socket.gaierror("not found")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))]

    def handler(request: httpx.Request) -> httpx.Response:
        w["http"].append(request)
        if request.url.host == "api.resend.com" and request.url.path == "/domains":
            if request.headers["authorization"] != "Bearer re_good":
                return httpx.Response(401, json={"message": "API key is invalid"})
            return httpx.Response(200, json={"data": w["resend_domains"]})
        if request.url.host == "api.resend.com" and request.url.path == "/emails":
            return httpx.Response(200, json={"id": "resend-123"})
        return httpx.Response(w["http_status"], json={"id": "http-456"})

    monkeypatch.setattr(senders, "_resolver", resolver)
    monkeypatch.setattr(publishers, "_resolver", resolver)
    monkeypatch.setattr(senders, "_transport", httpx.MockTransport(handler))
    monkeypatch.setattr(senders, "_smtp_factory", lambda config, ip: FakeSMTP(w, config, ip))
    return w


SMTP = {
    "provider": "smtp",
    "from_email": "hello@mamaput.ng",
    "from_name": "Mama Put Kitchen",
    "host": "smtp.mamaput.ng",
    "port": 587,
    "username": "hello@mamaput.ng",
    "secret": "right-password",
}


def save(api, s, body, role="primary"):
    return api.put(f"/api/messaging/sending-accounts/email/{role}", headers=h(s), json=body)


# --- Saving ------------------------------------------------------------------------------------


def test_smtp_account_is_saved_without_showing_the_password(api, db, world):
    s = register(api, "a@mamaput.ng")
    r = save(api, s, SMTP)
    assert r.status_code == 200, r.text
    a = r.json()
    assert a["status"] == "untested" and a["secret_set"] is True
    assert a["config"]["security"] == "starttls"  # chosen from the port
    assert "right-password" not in r.text
    listed = api.get("/api/messaging/sending-accounts").json()
    assert listed["email"]["primary"]["id"] == a["id"] and listed["email"]["backup"] is None
    assert "right-password" not in json.dumps(listed)

    set_tenant_context(db, org_of(s), None)
    row = db.scalar(select(SendingAccount))
    assert row.secret_encrypted.startswith("v1:") and "right-password" not in row.secret_encrypted
    events = db.scalars(select(AuditEvent).where(AuditEvent.target_type == "sending_account"))
    assert all("right-password" not in json.dumps(e.details) for e in events)


def test_port_465_uses_ssl(api, world):
    s = register(api, "a@mamaput.ng")
    assert save(api, s, SMTP | {"port": 465}).json()["config"]["security"] == "ssl"


@pytest.mark.parametrize(
    "change, message",
    [
        ({"port": 22}, "Port"),
        ({"host": "localhost"}, "Server"),
        ({"host": "smtp mamaput"}, "Server"),
        ({"username": None}, "Username"),
        ({"from_name": "Mama\r\nBcc: x@y.z"}, None),
        ({"from_email": "not-an-email"}, None),
    ],
)
def test_bad_smtp_settings_are_refused(api, world, change, message):
    s = register(api, "a@mamaput.ng")
    r = save(api, s, SMTP | change)
    assert r.status_code == 422
    if message:
        assert message in r.json()["detail"]


def test_password_is_needed_once_then_kept(api, world):
    s = register(api, "a@mamaput.ng")
    no_pw = {k: v for k, v in SMTP.items() if k != "secret"}
    assert save(api, s, no_pw).status_code == 422
    assert save(api, s, SMTP).status_code == 200
    # Editing the sender name without retyping the password keeps it.
    r = save(api, s, no_pw | {"from_name": "Mama Put"})
    assert r.status_code == 200 and r.json()["secret_set"] is True
    assert api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()["ok"]
    # Switching to another service never reuses the old password as its key.
    r = save(api, s, {"provider": "resend", "from_email": "hello@mamaput.ng"})
    assert r.status_code == 422 and "Resend API key" in r.json()["detail"]


def test_backup_needs_a_main_account_and_takes_over(api, world):
    s = register(api, "a@mamaput.ng")
    assert save(api, s, SMTP, role="backup").status_code == 409
    save(api, s, SMTP)
    backup = save(
        api,
        s,
        {"provider": "resend", "from_email": "hello@mamaput.ng", "secret": "re_good"},
        role="backup",
    )
    assert backup.status_code == 200
    assert (
        api.delete("/api/messaging/sending-accounts/email/primary", headers=h(s)).status_code == 204
    )
    listed = api.get("/api/messaging/sending-accounts").json()["email"]
    assert listed["primary"]["id"] == backup.json()["id"] and listed["backup"] is None
    # The promoted account still decrypts its key.
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s))
    assert r.json()["ok"] is True


def test_warnings_for_risky_settings(api, world):
    s = register(api, "a@mamaput.ng")
    r = save(
        api, s, SMTP | {"from_email": "mamaput@gmail.com", "hourly_limit": 300, "daily_limit": 100}
    )
    w = " ".join(r.json()["warnings"])
    assert "different domain" in w and "Free mailboxes" in w and "daily limit" in w


# --- Testing an account ------------------------------------------------------------------------


def test_smtp_test_logs_in_without_sending(api, world):
    s = register(api, "a@mamaput.ng")
    save(api, s, SMTP)
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()
    assert r["ok"] is True and r["account"]["status"] == "ok"
    assert world["connections"] == [("smtp.mamaput.ng", PUBLIC, "starttls")]
    assert world["logins"] == ["hello@mamaput.ng"] and world["sent"] == []


def test_wrong_password_is_explained(api, world):
    s = register(api, "a@mamaput.ng")
    save(api, s, SMTP | {"secret": "wrong"})
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()
    assert r["ok"] is False and "refused the username or password" in r["message"]
    assert r["account"]["status"] == "error" and r["account"]["last_error"]


def test_private_addresses_are_never_contacted(api, world):
    s = register(api, "a@mamaput.ng")
    save(api, s, SMTP | {"host": "evil.ng"})
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()
    assert r["ok"] is False and "Private or local" in r["message"]
    assert world["connections"] == []


def test_unknown_server_is_explained(api, world):
    s = register(api, "a@mamaput.ng")
    save(api, s, SMTP | {"host": "smtp.nowhere.ng"})
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()
    assert r["ok"] is False and "could not be found" in r["message"]


def test_test_email_goes_only_to_the_signed_in_person(api, world):
    s = register(api, "boss@mamaput.ng")
    save(api, s, SMTP | {"reply_to": "orders@mamaput.ng"})
    r = api.post("/api/messaging/sending-accounts/email/primary/test-send", headers=h(s)).json()
    assert r["ok"] is True and "boss@mamaput.ng" in r["message"]
    (msg,) = world["sent"]
    assert msg["To"] == "boss@mamaput.ng"
    assert msg["From"] == "Mama Put Kitchen <hello@mamaput.ng>"
    assert msg["Reply-To"] == "orders@mamaput.ng"
    assert msg["Message-ID"].endswith("@mamaput.ng>")
    assert msg.get_body(("html",)) is not None and msg.get_body(("plain",)) is not None


def test_resend_checks_the_domain_is_verified(api, world):
    s = register(api, "a@mamaput.ng")
    save(api, s, {"provider": "resend", "from_email": "hello@mamaput.ng", "secret": "re_good"})
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()
    assert r["ok"] is True and "verified" in r["message"]

    world["resend_domains"] = [{"name": "mamaput.ng", "status": "pending"}]
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()
    assert r["ok"] is False and "not verified" in r["message"]

    world["resend_domains"] = []
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()
    assert r["ok"] is False and "not added" in r["message"]

    save(api, s, {"provider": "resend", "from_email": "hello@mamaput.ng", "secret": "re_bad"})
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()
    assert r["ok"] is False and "refused the key" in r["message"]


def test_resend_send(api, world):
    s = register(api, "boss@mamaput.ng")
    save(
        api,
        s,
        {
            "provider": "resend",
            "from_email": "hello@mamaput.ng",
            "from_name": "Mama Put",
            "secret": "re_good",
        },
    )
    r = api.post("/api/messaging/sending-accounts/email/primary/test-send", headers=h(s)).json()
    assert r["ok"] is True
    req = world["http"][-1]
    assert req.headers["authorization"] == "Bearer re_good"
    body = json.loads(req.content)
    assert body["to"] == ["boss@mamaput.ng"] and body["from"] == "Mama Put <hello@mamaput.ng>"


HTTP = {
    "provider": "http_email",
    "from_email": "hello@mamaput.ng",
    "url": "https://api.mailer.ng/send",
    "auth_header": "X-Api-Key",
    "to_field": "recipient",
    "secret": "key-789",
}


def test_any_http_api_with_its_own_field_names(api, world):
    s = register(api, "boss@mamaput.ng")
    assert save(api, s, HTTP).status_code == 200
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s)).json()
    assert r["ok"] is None and "Send a test email" in r["message"]
    r = api.post("/api/messaging/sending-accounts/email/primary/test-send", headers=h(s)).json()
    assert r["ok"] is True
    req = world["http"][-1]
    assert req.headers["x-api-key"] == "key-789"
    body = json.loads(req.content)
    assert body["recipient"] == "boss@mamaput.ng" and body["subject"] and body["text"]

    world["http_status"] = 401
    r = api.post("/api/messaging/sending-accounts/email/primary/test-send", headers=h(s)).json()
    assert r["ok"] is False and "refused the key" in r["message"]


@pytest.mark.parametrize(
    "change",
    [
        {"url": "http://api.mailer.ng/send"},
        {"url": "https://evil.ng/send"},
        {"auth_header": "Bad Header"},
        {"to_field": "to field"},
    ],
)
def test_bad_http_settings_are_refused(api, world, change):
    s = register(api, "a@mamaput.ng")
    assert save(api, s, HTTP | change).status_code == 422


def test_tests_are_rate_limited(api, world):
    s = register(api, "a@mamaput.ng")
    save(api, s, SMTP)
    for _ in range(20):
        api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s))
    r = api.post("/api/messaging/sending-accounts/email/primary/test", headers=h(s))
    assert r.status_code == 429


# --- Who may change it -------------------------------------------------------------------------


def test_only_owners_and_admins_manage_accounts(api, db, world):
    owner = register(api, "boss@mamaput.ng")
    save(api, owner, SMTP)
    staff = add_member(api, db, owner, "staff@mamaput.ng")
    assert save(api, staff, SMTP).status_code == 403
    assert (
        api.post(
            "/api/messaging/sending-accounts/email/primary/test-send", headers=h(staff)
        ).status_code
        == 403
    )
    assert (
        api.delete("/api/messaging/sending-accounts/email/primary", headers=h(staff)).status_code
        == 403
    )
    seen = api.get("/api/messaging/sending-accounts").json()
    assert seen["email"]["primary"]["config"]["host"] == "smtp.mamaput.ng"
    assert "right-password" not in json.dumps(seen)


def test_other_businesses_cannot_see_accounts(api, db, world):
    a = register(api, "a@mamaput.ng")
    save(api, a, SMTP)
    register(api, "b@lagosbakes.ng", org="Lagos Bakes")
    assert api.get("/api/messaging/sending-accounts").json()["email"]["primary"] is None
    set_tenant_context(db, org_of(api.get("/api/auth/me").json()), None)
    assert db.scalars(select(SendingAccount)).all() == []


# --- Domain check ------------------------------------------------------------------------------


def test_domain_check(api, world, monkeypatch):
    records = {
        "mamaput.ng": ["v=spf1 include:_spf.zoho.com ~all", "google-site-verification=x"],
        "zoho._domainkey.mamaput.ng": ["v=DKIM1; k=rsa; p=MIGf"],
        "_dmarc.mamaput.ng": ["v=DMARC1; p=none; rua=mailto:a@mamaput.ng"],
    }
    monkeypatch.setattr(dnscheck, "_txt", lambda n: records.get(n, []))
    monkeypatch.setattr(dnscheck, "_mx", lambda n: ["mx.zoho.com"] if n == "mamaput.ng" else [])
    s = register(api, "a@mamaput.ng")
    assert api.get("/api/messaging/domain-check").status_code == 422  # nothing to check yet
    save(api, s, SMTP)
    r = api.get("/api/messaging/domain-check").json()
    assert r["domain"] == "mamaput.ng" and r["passed"] == 4
    items = {i["key"]: i for i in r["items"]}
    assert "zoho" in items["dkim"]["found"] and "quarantine" in items["dmarc"]["fix"]

    r = api.get("/api/messaging/domain-check?domain=empty.ng").json()
    items = {i["key"]: i for i in r["items"]}
    assert (
        r["passed"] == 0
        and items["dkim"]["ok"] is None
        and "_dmarc.empty.ng" in items["dmarc"]["fix"]
    )
    assert api.get("/api/messaging/domain-check?domain=not a domain").status_code == 422


def test_two_spf_records_is_a_problem():
    dnscheck._txt = lambda n: ["v=spf1 a ~all", "v=spf1 mx ~all"] if n == "x.ng" else []
    dnscheck._mx = lambda n: []
    try:
        spf = next(i for i in dnscheck.check("x.ng")["items"] if i["key"] == "spf")
        assert spf["ok"] is False and "merge" in spf["fix"]
    finally:
        dnscheck._txt = dnscheck._mx = None
