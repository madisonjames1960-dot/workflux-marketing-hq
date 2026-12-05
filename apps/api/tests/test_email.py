"""Email: verify address, reset password, alerts, Resend connection, safety."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.modules.email import service as email_service
from app.modules.email import templates
from app.modules.email.models import EmailLog
from app.modules.identity.models import EmailToken, User
from tests.conftest import last_link

PW = "Email-Pass-Strong-5"
NEW_PW = "Brand-New-Pass-88"


def register(api, email="ada@acme.ng", name="Ada Obi"):
    api.cookies.clear()
    r = api.post(
        "/api/auth/register",
        json={"email": email, "password": PW, "full_name": name, "organization_name": "Acme Ltd"},
    )
    assert r.status_code == 201, r.text
    return r.json()


def h(s):
    return {"X-CSRF-Token": s["csrf_token"]}


def login(api, email="ada@acme.ng", password=PW):
    api.cookies.clear()
    return api.post("/api/auth/login", json={"email": email, "password": password})


# --- Verify email -----------------------------------------------------------------------


def test_signup_sends_verification_and_link_confirms(api, outbox):
    s = register(api)
    assert s["user"]["email_verified"] is False
    mail = outbox[-1]
    assert mail.template == "verify_email" and mail.to == "ada@acme.ng"
    assert mail.links["verify"].startswith("http://testserver-web/verify-email?token=")

    r = api.post("/api/auth/verify-email", json={"token": last_link(outbox, mail.to, "verify")})
    assert r.status_code == 200 and r.json()["email_verified"] is True
    assert api.get("/api/auth/me").json()["user"]["email_verified"] is True


def test_verify_link_works_once_and_old_links_stop(api, outbox):
    s = register(api)
    first = last_link(outbox, "ada@acme.ng", "verify")
    assert api.post("/api/auth/resend-verification", headers=h(s)).status_code == 202
    second = last_link(outbox, "ada@acme.ng", "verify")
    assert first != second
    assert api.post("/api/auth/verify-email", json={"token": first}).status_code == 400
    assert api.post("/api/auth/verify-email", json={"token": second}).status_code == 200
    assert api.post("/api/auth/verify-email", json={"token": second}).status_code == 400


def test_expired_verify_link_refused(api, db, outbox):
    register(api)
    for t in db.scalars(select(EmailToken)):
        t.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.flush()
    r = api.post(
        "/api/auth/verify-email", json={"token": last_link(outbox, "ada@acme.ng", "verify")}
    )
    assert r.status_code == 400 and "expired" in r.json()["detail"]


def test_resend_verification_is_limited(api):
    s = register(api)
    codes = [api.post("/api/auth/resend-verification", headers=h(s)).status_code for _ in range(4)]
    assert codes == [202, 202, 202, 429]


def test_resend_when_already_confirmed(api, outbox):
    s = register(api)
    api.post("/api/auth/verify-email", json={"token": last_link(outbox, "ada@acme.ng", "verify")})
    assert api.post("/api/auth/resend-verification", headers=h(s)).status_code == 400


# --- Forgot / reset password ------------------------------------------------------------


def test_forgot_password_same_answer_for_unknown_email(api, outbox):
    register(api)
    api.cookies.clear()
    outbox.clear()
    known = api.post("/api/auth/forgot-password", json={"email": "ADA@acme.ng"})
    unknown = api.post("/api/auth/forgot-password", json={"email": "nobody@acme.ng"})
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert [m.to for m in outbox] == ["ada@acme.ng"]  # only real accounts get an email


def test_reset_password_full_flow(api, db, outbox):
    register(api)
    other_device = login(api).cookies.get("wmhq_session")
    api.cookies.clear()
    api.post("/api/auth/forgot-password", json={"email": "ada@acme.ng"})
    token = last_link(outbox, "ada@acme.ng", "reset")

    r = api.post("/api/auth/reset-password", json={"token": token, "password": NEW_PW})
    assert r.status_code == 204

    assert login(api, password=PW).status_code == 401
    assert login(api, password=NEW_PW).status_code == 200
    # Every earlier sign-in has ended.
    api.cookies.clear()
    api.cookies.set("wmhq_session", other_device)
    assert api.get("/api/auth/me").status_code == 401
    # The link works only once.
    again = api.post(
        "/api/auth/reset-password", json={"token": token, "password": "Another-Pass-99"}
    )
    assert again.status_code == 400
    # The user is told about the change.
    assert outbox[-1].template == "security_alert" and "password was changed" in outbox[-1].text
    # Opening the link proved the inbox, so the email counts as confirmed.
    user = db.scalar(select(User).where(User.email == "ada@acme.ng"))
    assert user.email_verified_at is not None


def test_weak_new_password_keeps_link_usable(api, outbox):
    register(api)
    api.post("/api/auth/forgot-password", json={"email": "ada@acme.ng"})
    token = last_link(outbox, "ada@acme.ng", "reset")
    weak = api.post("/api/auth/reset-password", json={"token": token, "password": "short"})
    assert weak.status_code == 400
    ok = api.post("/api/auth/reset-password", json={"token": token, "password": NEW_PW})
    assert ok.status_code == 204


def test_reset_link_expires_after_an_hour(api, db, outbox):
    register(api)
    api.post("/api/auth/forgot-password", json={"email": "ada@acme.ng"})
    for t in db.scalars(select(EmailToken).where(EmailToken.purpose == "reset_password")):
        t.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.flush()
    token = last_link(outbox, "ada@acme.ng", "reset")
    r = api.post("/api/auth/reset-password", json={"token": token, "password": NEW_PW})
    assert r.status_code == 400


def test_verify_link_cannot_reset_password(api, outbox):
    register(api)
    token = last_link(outbox, "ada@acme.ng", "verify")
    r = api.post("/api/auth/reset-password", json={"token": token, "password": NEW_PW})
    assert r.status_code == 400


def test_forgot_password_rate_limited(api):
    register(api)
    codes = [
        api.post("/api/auth/forgot-password", json={"email": "ada@acme.ng"}).status_code
        for _ in range(6)
    ]
    assert codes == [202] * 5 + [429]


def test_two_step_login_still_needed_after_reset(api, db, outbox):
    from tests.conftest import confirm_email, emailed_code

    s = register(api)
    confirm_email(api, outbox, "ada@acme.ng")
    api.post("/api/auth/mfa/send-code", json={"purpose": "setup"}, headers=h(s))
    code = emailed_code(outbox, "ada@acme.ng")
    api.post("/api/auth/mfa/enable", json={"code": code}, headers=h(s))
    assert outbox[-1].template == "security_alert" and "turned on" in outbox[-1].text
    api.cookies.clear()
    api.post("/api/auth/forgot-password", json={"email": "ada@acme.ng"})
    api.post(
        "/api/auth/reset-password",
        json={"token": last_link(outbox, "ada@acme.ng", "reset"), "password": NEW_PW},
    )
    assert login(api, password=NEW_PW).json()["mfa_required"] is True


# --- Email log and failures -------------------------------------------------------------


def test_email_log_records_result_but_never_links(api, db, outbox):
    register(api)
    token = last_link(outbox, "ada@acme.ng", "verify")
    rows = db.scalars(select(EmailLog)).all()
    assert [(r.template, r.status, r.attempts) for r in rows] == [("verify_email", "sent", 1)]
    stored = " ".join(str(v) for r in rows for v in r.__dict__.values())
    assert token not in stored
    token_rows = db.scalars(select(EmailToken.token_hash)).all()
    assert token not in token_rows  # only the hash is kept


def test_email_failure_does_not_break_signup(api, db, monkeypatch):
    def broken(msg):
        raise email_service.EmailSendError("Resend refused the email (403): domain not verified")

    monkeypatch.setattr(email_service, "send_now", broken)
    r = api.post(
        "/api/auth/register",
        json={
            "email": "bo@acme.ng",
            "password": PW,
            "full_name": "Bo Test",
            "organization_name": "Bo Co",
        },
    )
    assert r.status_code == 201
    row = db.scalar(select(EmailLog))
    assert row.status == "failed" and "domain not verified" in row.error


# --- Templates ---------------------------------------------------------------------------


def test_names_cannot_inject_html_into_emails():
    evil = '<a href="https://phish.example">Click</a><script>x()</script>'
    msg = templates.invitation(
        "x@y.ng", evil, evil, "member", "https://app.example/invite?token=abc"
    )
    assert "<script>" not in msg.html and 'href="https://phish.example"' not in msg.html
    assert "&lt;script&gt;" in msg.html
    alert = templates.security_alert("x@y.ng", evil, "your password was changed")
    assert "<script>" not in alert.html


def test_every_email_has_text_version_and_link():
    msg = templates.reset_password("x@y.ng", "Ada", "https://app.example/reset-password?token=t")
    assert "https://app.example/reset-password?token=t" in msg.text
    assert "1 hour" in msg.text and "1 hour" in msg.html


# --- Resend connection (no real network) ------------------------------------------------


def _resend_settings(monkeypatch):
    from app.core import config

    monkeypatch.setenv("RESEND_API_KEY", "re_test_key_123")
    monkeypatch.setenv("EMAIL_FROM", "Workflux Marketing HQ <no-reply@workfluxhq.site>")
    config.get_settings.cache_clear()


def test_resend_request_is_correct(monkeypatch):
    from app.core import config

    _resend_settings(monkeypatch)
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["auth"] = request.headers["Authorization"]
        seen["idem"] = request.headers["Idempotency-Key"]
        seen["body"] = request.read().decode()
        return httpx.Response(200, json={"id": "email_123"})

    msg = templates.verify_email("ada@acme.ng", "Ada", "https://app/verify-email?token=t")
    msg.log_id = None
    try:
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            assert email_service._send_resend(msg, client) == "email_123"
    finally:
        config.get_settings.cache_clear()
    assert seen["url"] == "https://api.resend.com/emails"
    assert seen["auth"] == "Bearer re_test_key_123"
    assert seen["idem"]
    import json

    body = json.loads(seen["body"])
    assert body["to"] == ["ada@acme.ng"]
    assert body["from"] == "Workflux Marketing HQ <no-reply@workfluxhq.site>"
    assert body["html"] and body["text"] and body["subject"].startswith("Confirm your email")


@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (
            httpx.Response(403, json={"message": "The domain is not verified"}),
            "domain is not verified",
        ),
        (httpx.Response(429, json={"message": "Too many requests"}), "429"),
    ],
)
def test_resend_errors_are_clear(monkeypatch, response, expected):
    from app.core import config

    _resend_settings(monkeypatch)
    msg = templates.security_alert("ada@acme.ng", "Ada", "test")
    try:
        with httpx.Client(transport=httpx.MockTransport(lambda r: response)) as client:
            with pytest.raises(email_service.EmailSendError, match=expected):
                email_service._send_resend(msg, client)
    finally:
        config.get_settings.cache_clear()


def test_resend_network_failure_is_clear(monkeypatch):
    from app.core import config

    _resend_settings(monkeypatch)

    def down(request):
        raise httpx.ConnectError("no route")

    msg = templates.security_alert("ada@acme.ng", "Ada", "test")
    try:
        with httpx.Client(transport=httpx.MockTransport(down)) as client:
            with pytest.raises(email_service.EmailSendError, match="Could not reach Resend"):
                email_service._send_resend(msg, client)
    finally:
        config.get_settings.cache_clear()
