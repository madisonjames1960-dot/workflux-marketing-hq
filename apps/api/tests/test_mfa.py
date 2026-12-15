"""Two-step login by email code: setup, login, guessing limits, disabling, storage."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.core.crypto import DecryptionError, decrypt, encrypt
from app.modules.identity import mfa
from app.modules.identity.models import MfaEmailCode, User, UserMfa, UserSession
from tests.conftest import confirm_email, emailed_code

PW = "Mfa-Pass-Strong-77"
EMAIL = "ada@acme.ng"


def test_encryption_round_trip_and_tamper_protection():
    stored = encrypt("my-secret", "mfa:user-1")
    assert stored.startswith("v1:") and "my-secret" not in stored
    assert decrypt(stored, "mfa:user-1") == "my-secret"
    with pytest.raises(DecryptionError):
        decrypt(stored, "mfa:user-2")
    tampered = stored[:-4] + ("AAAA" if stored[-4:] != "AAAA" else "BBBB")
    with pytest.raises(DecryptionError):
        decrypt(tampered, "mfa:user-1")


def test_mask_email():
    assert mfa.mask_email("ilias@gmail.com") == "il•••@gmail.com"
    assert mfa.mask_email("ab@x.ng") == "a•@x.ng"


# --- Helpers -------------------------------------------------------------------------------


def register(api, outbox, email=EMAIL, confirm=True):
    api.cookies.clear()
    r = api.post(
        "/api/auth/register",
        json={"email": email, "password": PW, "full_name": "Ada Test", "organization_name": "Acme"},
    )
    assert r.status_code == 201, r.text
    if confirm:
        confirm_email(api, outbox, email)
    return r.json()


def h(s):
    return {"X-CSRF-Token": s["csrf_token"]}


def no_wait(db):
    """Tests run faster than the 30-second gap between code emails."""
    db.execute(
        MfaEmailCode.__table__.update().values(created_at=datetime.now(UTC) - timedelta(minutes=1))
    )
    db.flush()


def turn_on(api, db, outbox, session, email=EMAIL):
    r = api.post("/api/auth/mfa/send-code", json={"purpose": "setup"}, headers=h(session))
    assert r.status_code == 200, r.text
    r = api.post(
        "/api/auth/mfa/enable", json={"code": emailed_code(outbox, email)}, headers=h(session)
    )
    assert r.status_code == 200, r.text
    no_wait(db)


def verify(api, s, code):
    return api.post("/api/auth/mfa/verify", json={"code": code}, headers=h(s))


def send(api, s, purpose):
    return api.post("/api/auth/mfa/send-code", json={"purpose": purpose}, headers=h(s))


def password_step(api, email=EMAIL):
    api.cookies.clear()
    r = api.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200
    return r.json()


# --- Setup ---------------------------------------------------------------------------------


def test_turn_on_with_emailed_code(api, db, outbox):
    s = register(api, outbox)
    st = api.get("/api/auth/mfa").json()
    assert st == {
        "enabled": False,
        "method": "email",
        "email": "ad•@acme.ng",
        "remembered_devices": 0,
        "this_device_remembered": False,
    }
    r = api.post("/api/auth/mfa/send-code", json={"purpose": "setup"}, headers=h(s))
    assert r.json() == {"sent_to": "ad•@acme.ng"}
    msg = outbox[-1]
    assert msg.template == "login_code" and "turn on two-step login" in msg.text
    r = api.post("/api/auth/mfa/enable", json={"code": emailed_code(outbox, EMAIL)}, headers=h(s))
    assert r.json()["enabled"] is True
    assert api.get("/api/auth/mfa").json()["enabled"] is True
    assert outbox[-1].template == "security_alert" and "turned on" in outbox[-1].text


def test_needs_confirmed_email_to_turn_on(api, outbox):
    s = register(api, outbox, confirm=False)
    r = api.post("/api/auth/mfa/send-code", json={"purpose": "setup"}, headers=h(s))
    assert r.status_code == 400 and "Confirm your email" in r.json()["detail"]


def test_wrong_code_does_not_turn_on(api, outbox):
    s = register(api, outbox)
    api.post("/api/auth/mfa/send-code", json={"purpose": "setup"}, headers=h(s))
    good = emailed_code(outbox, EMAIL)
    bad = "000000" if good != "000000" else "111111"
    r = api.post("/api/auth/mfa/enable", json={"code": bad}, headers=h(s))
    assert r.status_code == 401 and "4 tries left" in r.json()["detail"]
    assert api.get("/api/auth/mfa").json()["enabled"] is False


def test_codes_are_not_stored_readably(api, db, outbox):
    s = register(api, outbox)
    api.post("/api/auth/mfa/send-code", json={"purpose": "setup"}, headers=h(s))
    code = emailed_code(outbox, EMAIL)
    row = db.scalar(select(MfaEmailCode))
    assert code not in row.code_hash and len(row.code_hash) == 64


def test_turning_on_signs_out_other_devices(api, db, outbox):
    s = register(api, outbox)
    user = db.scalar(select(User).where(User.email == EMAIL))
    turn_on(api, db, outbox, s)
    live = db.scalars(
        select(UserSession).where(UserSession.user_id == user.id, UserSession.revoked_at.is_(None))
    ).all()
    assert len(live) == 1


def test_cannot_set_up_twice(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    r = api.post("/api/auth/mfa/send-code", json={"purpose": "setup"}, headers=h(s))
    assert r.status_code == 400


# --- Login ---------------------------------------------------------------------------------


def test_password_alone_gives_no_access_and_code_is_emailed(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    assert first["mfa_required"] is True
    assert api.get("/api/members").status_code == 401  # half-signed-in: no data
    assert outbox[-1].template == "login_code" and "finish signing in" in outbox[-1].text


def test_emailed_code_completes_login_once(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    code = emailed_code(outbox, EMAIL)
    r = api.post("/api/auth/mfa/verify", json={"code": code}, headers=h(first))
    assert r.status_code == 200 and r.json()["mfa_required"] is False
    assert r.json()["current_organization_id"]
    # Same code again, in a new login: refused.
    no_wait(db)
    second = password_step(api)
    r = api.post("/api/auth/mfa/verify", json={"code": code}, headers=h(second))
    assert r.status_code == 401


def test_code_with_spaces_works(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    code = emailed_code(outbox, EMAIL)
    r = api.post("/api/auth/mfa/verify", json={"code": f"{code[:3]} {code[3:]}"}, headers=h(first))
    assert r.status_code == 200


def test_expired_code_is_refused(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    code = emailed_code(outbox, EMAIL)
    db.execute(MfaEmailCode.__table__.update().values(expires_at=datetime.now(UTC)))
    db.flush()
    r = api.post("/api/auth/mfa/verify", json={"code": code}, headers=h(first))
    assert r.status_code == 401 and "expired" in r.json()["detail"]


def test_five_wrong_tries_kill_the_code(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    code = emailed_code(outbox, EMAIL)
    bad = "000000" if code != "000000" else "111111"
    for _ in range(5):
        api.post("/api/auth/mfa/verify", json={"code": bad}, headers=h(first))
    r = api.post("/api/auth/mfa/verify", json={"code": code}, headers=h(first))
    assert r.status_code in (401, 429)


def test_new_code_cancels_the_old_one(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    old = emailed_code(outbox, EMAIL)
    no_wait(db)
    r = api.post("/api/auth/mfa/send-code", json={"purpose": "login"}, headers=h(first))
    assert r.status_code == 200
    new = emailed_code(outbox, EMAIL)
    if old != new:
        assert (
            api.post("/api/auth/mfa/verify", json={"code": old}, headers=h(first)).status_code
            == 401
        )
    assert api.post("/api/auth/mfa/verify", json={"code": new}, headers=h(first)).status_code == 200


def test_sending_codes_is_limited(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    # 30-second gap between emails.
    r = api.post("/api/auth/mfa/send-code", json={"purpose": "login"}, headers=h(first))
    assert r.status_code == 429
    # And at most 5 per 15 minutes.
    codes = []
    for _ in range(6):
        no_wait(db)
        codes.append(
            api.post(
                "/api/auth/mfa/send-code", json={"purpose": "login"}, headers=h(first)
            ).status_code
        )
    assert 429 in codes


def test_half_signed_in_session_can_only_ask_for_login_codes(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    for purpose in ("setup", "disable"):
        r = api.post("/api/auth/mfa/send-code", json={"purpose": purpose}, headers=h(first))
        assert r.status_code == 403
    # And a signed-in session cannot ask for login codes.
    no_wait(db)
    r = api.post(
        "/api/auth/mfa/verify", json={"code": emailed_code(outbox, EMAIL)}, headers=h(first)
    )
    full = r.json()
    r = api.post("/api/auth/mfa/send-code", json={"purpose": "login"}, headers=h(full))
    assert r.status_code == 403


def test_old_authenticator_accounts_now_get_email_codes(api, db, outbox):
    """Accounts that turned on the authenticator app keep two-step login, by email now."""
    register(api, outbox)
    user = db.scalar(select(User).where(User.email == EMAIL))
    db.add(
        UserMfa(
            user_id=user.id,
            secret_encrypted=encrypt("OLDSECRET", f"mfa:{user.id}"),
            enabled_at=datetime.now(UTC),
        )
    )
    db.flush()
    first = password_step(api)
    assert first["mfa_required"] is True
    r = api.post(
        "/api/auth/mfa/verify", json={"code": emailed_code(outbox, EMAIL)}, headers=h(first)
    )
    assert r.status_code == 200


def test_pending_session_can_log_out(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    assert api.post("/api/auth/logout", headers=h(first)).status_code == 204


def test_failed_codes_are_recorded(api, db, outbox):
    """Recorded as platform events (not visible to customers); check the row was written."""
    from sqlalchemy import text

    from app.core.tenancy import set_platform_admin_context

    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    code = emailed_code(outbox, EMAIL)
    verify(api, first, "000000" if code != "000000" else "111111")
    user = db.scalar(select(User).where(User.email == EMAIL))
    set_platform_admin_context(db, user.id)
    n = db.scalar(text("SELECT count(*) FROM audit_events WHERE action = 'mfa.failed'"))
    assert n == 1


# --- Turning off ---------------------------------------------------------------------------


def test_turning_off_needs_password_and_emailed_code(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    s = api.get("/api/auth/me").json()
    url = "/api/auth/mfa/disable"
    r = api.post("/api/auth/mfa/send-code", json={"purpose": "disable"}, headers=h(s))
    assert r.status_code == 200
    code = emailed_code(outbox, EMAIL)
    bad = api.post(url, json={"password": "wrong-one-123", "code": code}, headers=h(s))
    assert bad.status_code == 401
    ok = api.post(url, json={"password": PW, "code": code}, headers=h(s))
    assert ok.status_code == 204
    assert api.get("/api/auth/mfa").json()["enabled"] is False
    assert outbox[-1].template == "security_alert" and "turned off" in outbox[-1].text


def test_login_code_cannot_turn_it_off(api, db, outbox):
    s = register(api, outbox)
    turn_on(api, db, outbox, s)
    first = password_step(api)
    code = emailed_code(outbox, EMAIL)
    # (finish logging in with another fresh code so the session is full)
    no_wait(db)
    api.post("/api/auth/mfa/send-code", json={"purpose": "login"}, headers=h(first))
    full = api.post(
        "/api/auth/mfa/verify", json={"code": emailed_code(outbox, EMAIL)}, headers=h(first)
    ).json()
    r = api.post("/api/auth/mfa/disable", json={"password": PW, "code": code}, headers=h(full))
    assert r.status_code == 401
    assert api.get("/api/auth/mfa").json()["enabled"] is True
