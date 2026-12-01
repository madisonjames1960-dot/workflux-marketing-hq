"""Two-step login: TOTP correctness, setup, login, recovery codes, disabling, storage."""

import pytest
from sqlalchemy import select

from app.core import totp
from app.core.crypto import DecryptionError, decrypt, encrypt
from app.modules.identity.models import MfaRecoveryCode, User, UserMfa, UserSession

PW = "Mfa-Pass-Strong-77"


# --- Building blocks ---------------------------------------------------------------------


def test_totp_matches_rfc6238_test_vector():
    # RFC 6238 Appendix B, SHA-1 secret "12345678901234567890", T=59s -> 94287082 (8 digits).
    import base64

    secret = base64.b32encode(b"12345678901234567890").decode()
    assert totp.code_for(secret, now=59) == "287082"
    assert totp.code_for(secret, now=1111111109) == "081804"


def test_totp_allows_one_step_of_clock_drift_only():
    secret = totp.new_secret()
    now = 1_700_000_000
    assert totp.match_step(secret, totp.code_for(secret, now - 30), now=now) is not None
    assert totp.match_step(secret, totp.code_for(secret, now + 30), now=now) is not None
    assert totp.match_step(secret, totp.code_for(secret, now - 90), now=now) is None
    assert totp.match_step(secret, "12345", now=now) is None
    assert totp.match_step(secret, "abcdef", now=now) is None


def test_encryption_round_trip_and_tamper_protection():
    stored = encrypt("my-secret", "mfa:user-1")
    assert stored.startswith("v1:") and "my-secret" not in stored
    assert decrypt(stored, "mfa:user-1") == "my-secret"
    with pytest.raises(DecryptionError):
        decrypt(stored, "mfa:user-2")  # copied to another user: refuses
    tampered = stored[:-4] + ("AAAA" if stored[-4:] != "AAAA" else "BBBB")
    with pytest.raises(DecryptionError):
        decrypt(tampered, "mfa:user-1")


# --- Helpers -------------------------------------------------------------------------------


def register(api, email="ada@acme.ng"):
    api.cookies.clear()
    r = api.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": PW,
            "full_name": "Ada Test",
            "organization_name": "Acme Ltd",
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def h(s):
    return {"X-CSRF-Token": s["csrf_token"]}


def reset_replay_guard(db, email):
    """Tests run faster than 30 s; let the same time step be used again."""
    user = db.scalar(select(User).where(User.email == email))
    db.get(UserMfa, user.id).last_used_step = None
    db.flush()


def turn_on(api, db, session, email="ada@acme.ng"):
    setup = api.post("/api/auth/mfa/setup", headers=h(session)).json()
    assert setup["otpauth_uri"].startswith("otpauth://totp/")
    r = api.post(
        "/api/auth/mfa/enable", json={"code": totp.code_for(setup["secret"])}, headers=h(session)
    )
    assert r.status_code == 200, r.text
    reset_replay_guard(db, email)
    return setup["secret"], r.json()["recovery_codes"]


def password_step(api, email="ada@acme.ng"):
    api.cookies.clear()
    r = api.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200
    return r.json()


# --- Setup ---------------------------------------------------------------------------------


def test_turn_on_gives_ten_single_use_recovery_codes(api, db):
    s = register(api)
    assert api.get("/api/auth/mfa").json() == {"enabled": False, "recovery_codes_left": 0}
    _, codes = turn_on(api, db, s)
    assert len(codes) == 10 and len(set(codes)) == 10
    assert api.get("/api/auth/mfa").json() == {"enabled": True, "recovery_codes_left": 10}
    assert api.get("/api/auth/me").json()["mfa_enabled"] is True


def test_wrong_code_does_not_turn_on(api):
    s = register(api)
    api.post("/api/auth/mfa/setup", headers=h(s))
    r = api.post("/api/auth/mfa/enable", json={"code": "000000"}, headers=h(s))
    assert r.status_code == 401
    assert api.get("/api/auth/mfa").json()["enabled"] is False


def test_secret_and_codes_are_not_stored_readably(api, db):
    s = register(api)
    secret, codes = turn_on(api, db, s)
    row = db.scalar(select(UserMfa))
    assert secret not in row.secret_encrypted and row.secret_encrypted.startswith("v1:")
    stored = db.scalars(select(MfaRecoveryCode.code_hash)).all()
    assert not any(c in h_ or c.replace("-", "") in h_ for c in codes for h_ in stored)


def test_turning_on_signs_out_other_devices(api, db):
    s = register(api)
    other_device = api.post("/api/auth/login", json={"email": "ada@acme.ng", "password": PW})
    other_cookie = other_device.cookies.get("wmhq_session")
    api.cookies.clear()
    s = password_step(api)  # this device
    turn_on(api, db, s)
    api.cookies.clear()
    api.cookies.set("wmhq_session", other_cookie)
    assert api.get("/api/auth/me").status_code == 401


# --- Login with two steps ----------------------------------------------------------------


def test_password_alone_gives_no_access(api, db):
    s = register(api)
    turn_on(api, db, s)
    first = password_step(api)
    assert first["mfa_required"] is True
    assert first["organizations"] == [] and first["current_organization_id"] is None
    for path in ("/api/auth/me", "/api/workspaces", "/api/members", "/api/organizations/current"):
        assert api.get(path).status_code == 401, path


def test_app_code_completes_login(api, db):
    s = register(api)
    secret, _ = turn_on(api, db, s)
    first = password_step(api)
    r = api.post("/api/auth/mfa/verify", json={"code": totp.code_for(secret)}, headers=h(first))
    assert r.status_code == 200
    body = r.json()
    assert body["mfa_required"] is False and body["current_organization_id"] is not None
    assert api.get("/api/workspaces").status_code == 200


def test_same_code_cannot_be_used_twice(api, db):
    s = register(api)
    secret, _ = turn_on(api, db, s)
    code = totp.code_for(secret)
    first = password_step(api)
    assert (
        api.post("/api/auth/mfa/verify", json={"code": code}, headers=h(first)).status_code == 200
    )
    second = password_step(api)
    r = api.post("/api/auth/mfa/verify", json={"code": code}, headers=h(second))
    assert r.status_code == 401


def test_recovery_code_works_once(api, db):
    s = register(api)
    _, codes = turn_on(api, db, s)
    first = password_step(api)
    r = api.post("/api/auth/mfa/verify", json={"code": codes[0].upper()}, headers=h(first))
    assert r.status_code == 200
    assert api.get("/api/auth/mfa").json()["recovery_codes_left"] == 9
    second = password_step(api)
    assert (
        api.post("/api/auth/mfa/verify", json={"code": codes[0]}, headers=h(second)).status_code
        == 401
    )


def test_code_guessing_is_rate_limited(api, db):
    s = register(api)
    secret, _ = turn_on(api, db, s)
    first = password_step(api)
    codes = [
        api.post("/api/auth/mfa/verify", json={"code": "111111"}, headers=h(first)).status_code
        for _ in range(6)
    ]
    assert codes == [401] * 5 + [429]
    r = api.post("/api/auth/mfa/verify", json={"code": totp.code_for(secret)}, headers=h(first))
    assert r.status_code == 429  # even the right code waits


def test_pending_session_can_log_out(api, db):
    s = register(api)
    turn_on(api, db, s)
    first = password_step(api)
    assert api.post("/api/auth/logout", headers=h(first)).status_code == 204
    pending_open = select(UserSession).where(
        UserSession.mfa_pending.is_(True), UserSession.revoked_at.is_(None)
    )
    assert db.scalars(pending_open).all() == []


def test_failed_codes_are_recorded(api, db):
    """Recorded as platform events (not visible to customers); check the row was written."""
    from sqlalchemy import text

    s = register(api)
    turn_on(api, db, s)
    first = password_step(api)
    api.post("/api/auth/mfa/verify", json={"code": "222222"}, headers=h(first))
    from app.core.tenancy import set_platform_admin_context

    user = db.scalar(select(User).where(User.email == "ada@acme.ng"))
    set_platform_admin_context(db, user.id)
    n = db.scalar(text("SELECT count(*) FROM audit_events WHERE action = 'mfa.failed'"))
    assert n == 1


# --- Turning off and new recovery codes --------------------------------------------------


def test_turning_off_needs_password_and_code(api, db):
    s = register(api)
    secret, _ = turn_on(api, db, s)
    url = "/api/auth/mfa/disable"
    bad_pw = api.post(
        url, json={"password": "wrong-one-123", "code": totp.code_for(secret)}, headers=h(s)
    )
    assert bad_pw.status_code == 401
    bad_code = api.post(url, json={"password": PW, "code": "333333"}, headers=h(s))
    assert bad_code.status_code == 401
    reset_replay_guard(db, "ada@acme.ng")
    ok = api.post(url, json={"password": PW, "code": totp.code_for(secret)}, headers=h(s))
    assert ok.status_code == 204
    assert api.get("/api/auth/mfa").json() == {"enabled": False, "recovery_codes_left": 0}
    assert password_step(api)["mfa_required"] is False


def test_new_recovery_codes_replace_old_ones(api, db):
    s = register(api)
    secret, old = turn_on(api, db, s)
    r = api.post("/api/auth/mfa/recovery-codes", json={"code": totp.code_for(secret)}, headers=h(s))
    new = r.json()["recovery_codes"]
    assert len(new) == 10 and not set(new) & set(old)
    first = password_step(api)
    assert (
        api.post("/api/auth/mfa/verify", json={"code": old[0]}, headers=h(first)).status_code == 401
    )
    assert (
        api.post("/api/auth/mfa/verify", json={"code": new[0]}, headers=h(first)).status_code == 200
    )


def test_cannot_set_up_twice(api, db):
    s = register(api)
    turn_on(api, db, s)
    assert api.post("/api/auth/mfa/setup", headers=h(s)).status_code == 400
