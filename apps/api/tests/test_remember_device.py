"""Remember this device: a browser that passed the emailed code can skip it next time.

Also: how long a sign-in lasts without a visit.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.core.config import get_settings
from app.core.security import token_digest
from app.modules.audit.models import AuditEvent
from app.modules.identity.models import TrustedDevice, User, UserSession
from tests.conftest import emailed_code, last_link
from tests.test_mfa import EMAIL, PW, h, no_wait, register, turn_on

DEVICE = "wmhq_device"
SESSION = "wmhq_session"


def keep_only_device_cookie(api):
    """Like closing the browser after signing out: the session cookie is gone, the remembered
    device cookie stays."""
    device = [(c.name, c.value, c.domain, c.path) for c in api.cookies.jar if c.name == DEVICE]
    api.cookies.clear()
    for name, value, domain, path in device:
        api.cookies.set(name, value, domain=domain, path=path)


def device_token(api) -> str | None:
    return next((c.value for c in api.cookies.jar if c.name == DEVICE), None)


def login(api, email=EMAIL, password=PW):
    r = api.post("/api/auth/login", json={"email": email, "password": password})
    return r


def sign_in_with_code(api, db, outbox, *, remember: bool, email=EMAIL):
    keep_only_device_cookie(api)
    r = login(api, email)
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["mfa_required"] is True
    r = api.post(
        "/api/auth/mfa/verify",
        json={"code": emailed_code(outbox, email), "remember_device": remember},
        headers=h(s),
    )
    assert r.status_code == 200, r.text
    no_wait(db)
    return r


def mfa_user(api, db, outbox, email=EMAIL):
    s = register(api, outbox, email=email)
    turn_on(api, db, outbox, s, email=email)


def user_id(db, email=EMAIL):
    return db.scalar(select(User.id).where(User.email == email))


def platform_actions(db) -> set[str]:
    """Account-level audit events (no organisation) are readable in platform-admin mode only."""
    from app.core.tenancy import set_platform_admin_context

    set_platform_admin_context(db, user_id(db))
    return set(db.scalars(select(AuditEvent.action).where(AuditEvent.organization_id.is_(None))))


# --- Remembering ----------------------------------------------------------------------------


def test_remembered_device_skips_the_code_next_time(api, db, outbox):
    mfa_user(api, db, outbox)
    sign_in_with_code(api, db, outbox, remember=True)
    assert device_token(api)

    keep_only_device_cookie(api)
    codes_before = sum(1 for m in outbox if m.template == "login_code")
    r = login(api)
    assert r.status_code == 200
    s = r.json()
    assert s["mfa_required"] is False
    assert s["current_organization_id"] is not None
    assert api.get("/api/auth/me").status_code == 200
    # No code email was sent for this sign-in.
    assert sum(1 for m in outbox if m.template == "login_code") == codes_before
    actions = platform_actions(db)
    assert {"mfa.device_remembered", "mfa.skipped_remembered_device"} <= actions


def test_without_the_tick_the_code_is_still_asked(api, db, outbox):
    mfa_user(api, db, outbox)
    sign_in_with_code(api, db, outbox, remember=False)
    assert device_token(api) is None
    keep_only_device_cookie(api)
    assert login(api).json()["mfa_required"] is True


def test_password_is_still_needed(api, db, outbox):
    mfa_user(api, db, outbox)
    sign_in_with_code(api, db, outbox, remember=True)
    keep_only_device_cookie(api)
    r = login(api, password="Wrong-Pass-Strong-77")
    assert r.status_code == 401
    assert SESSION not in {c.name for c in api.cookies.jar}


def test_a_remembered_device_only_counts_for_its_own_user(api, db, outbox):
    mfa_user(api, db, outbox, email="bola@acme.ng")
    mfa_user(api, db, outbox)
    sign_in_with_code(api, db, outbox, remember=True)  # Ada remembers this browser
    keep_only_device_cookie(api)
    r = login(api, email="bola@acme.ng")
    assert r.json()["mfa_required"] is True


def test_expired_or_made_up_device_asks_for_the_code(api, db, outbox):
    mfa_user(api, db, outbox)
    sign_in_with_code(api, db, outbox, remember=True)
    db.execute(
        TrustedDevice.__table__.update().values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    db.flush()
    keep_only_device_cookie(api)
    assert login(api).json()["mfa_required"] is True

    api.cookies.clear()
    api.cookies.set(DEVICE, "made-up-token")
    assert login(api).json()["mfa_required"] is True


def test_device_cookie_is_safe_and_only_a_hash_is_stored(api, db, outbox):
    mfa_user(api, db, outbox)
    r = sign_in_with_code(api, db, outbox, remember=True)
    header = next(v for v in r.headers.get_list("set-cookie") if v.startswith(f"{DEVICE}="))
    lowered = header.lower()
    assert "httponly" in lowered and "samesite=lax" in lowered and "path=/api/auth" in lowered
    assert f"max-age={get_settings().trusted_device_days * 24 * 3600}" in lowered
    token = device_token(api)
    rows = db.scalars(select(TrustedDevice).where(TrustedDevice.user_id == user_id(db))).all()
    assert len(rows) == 1
    assert rows[0].token_hash == token_digest(token) and token not in rows[0].token_hash
    # The remembered period does not grow with use.
    expires = rows[0].expires_at
    keep_only_device_cookie(api)
    login(api)
    db.refresh(rows[0])
    assert rows[0].expires_at == expires and rows[0].last_used_at is not None


def test_one_remembered_device_per_browser(api, db, outbox):
    mfa_user(api, db, outbox, email="bola@acme.ng")
    sign_in_with_code(api, db, outbox, remember=True, email="bola@acme.ng")
    bola_device = device_token(api)
    saved = [(c.name, c.value, c.domain, c.path) for c in api.cookies.jar if c.name == DEVICE]
    mfa_user(api, db, outbox)  # (signing up clears this test browser's cookies)
    for name, value, domain, path in saved:
        api.cookies.set(name, value, domain=domain, path=path)
    # Ada signs in on Bola's remembered browser: she still needs her code, and ticking the box
    # replaces Bola's remembered device on this browser.
    sign_in_with_code(api, db, outbox, remember=True)
    assert device_token(api) != bola_device
    keep_only_device_cookie(api)
    assert login(api, email="bola@acme.ng").json()["mfa_required"] is True
    assert login(api).json()["mfa_required"] is False


def test_sign_out_keeps_the_device_remembered(api, db, outbox):
    mfa_user(api, db, outbox)
    s = sign_in_with_code(api, db, outbox, remember=True).json()
    assert api.post("/api/auth/logout", headers=h(s)).status_code == 204
    assert login(api).json()["mfa_required"] is False


# --- Forgetting -----------------------------------------------------------------------------


def test_security_status_counts_remembered_devices(api, db, outbox):
    mfa_user(api, db, outbox)
    st = api.get("/api/auth/mfa").json()
    assert st["remembered_devices"] == 0 and st["this_device_remembered"] is False
    sign_in_with_code(api, db, outbox, remember=True)
    st = api.get("/api/auth/mfa").json()
    assert st["remembered_devices"] == 1 and st["this_device_remembered"] is True


def test_forget_all_devices(api, db, outbox):
    mfa_user(api, db, outbox)
    s = sign_in_with_code(api, db, outbox, remember=True).json()
    r = api.post("/api/auth/devices/forget-all", headers=h(s))
    assert r.status_code == 204
    assert device_token(api) is None  # cookie removed from this browser
    st = api.get("/api/auth/mfa").json()  # still signed in
    assert st["remembered_devices"] == 0
    assert "mfa.devices_forgotten" in platform_actions(db)


def test_forget_all_needs_sign_in_and_csrf(api, db, outbox):
    mfa_user(api, db, outbox)
    sign_in_with_code(api, db, outbox, remember=True)
    assert api.post("/api/auth/devices/forget-all").status_code == 403  # no CSRF header
    api.cookies.clear()
    assert api.post("/api/auth/devices/forget-all").status_code == 401


def test_stolen_device_cookie_stops_working_after_forget_all(api, db, outbox):
    mfa_user(api, db, outbox)
    s = sign_in_with_code(api, db, outbox, remember=True).json()
    copied = device_token(api)
    api.post("/api/auth/devices/forget-all", headers=h(s))
    api.cookies.clear()
    api.cookies.set(DEVICE, copied)
    assert login(api).json()["mfa_required"] is True


def test_password_reset_forgets_devices(api, db, outbox):
    mfa_user(api, db, outbox)
    sign_in_with_code(api, db, outbox, remember=True)
    copied = device_token(api)
    api.cookies.clear()
    api.post("/api/auth/forgot-password", json={"email": EMAIL})
    token = last_link(outbox, EMAIL, "reset")
    new_pw = "Brand-New-Pass-88"
    assert (
        api.post("/api/auth/reset-password", json={"token": token, "password": new_pw}).status_code
        == 204
    )
    api.cookies.set(DEVICE, copied)
    assert login(api, password=new_pw).json()["mfa_required"] is True


def test_turning_two_step_login_off_forgets_devices(api, db, outbox):
    mfa_user(api, db, outbox)
    s = sign_in_with_code(api, db, outbox, remember=True).json()
    copied = device_token(api)
    api.post("/api/auth/mfa/send-code", json={"purpose": "disable"}, headers=h(s))
    r = api.post(
        "/api/auth/mfa/disable",
        json={"code": emailed_code(outbox, EMAIL), "password": PW},
        headers=h(s),
    )
    assert r.status_code == 204
    no_wait(db)
    # Turn it back on: the old device must not skip the code.
    turn_on(api, db, outbox, s)
    api.cookies.clear()
    api.cookies.set(DEVICE, copied)
    assert login(api).json()["mfa_required"] is True
    rows = db.scalars(select(TrustedDevice).where(TrustedDevice.user_id == user_id(db))).all()
    assert rows and all(r.revoked_at is not None for r in rows)


# --- How long a sign-in lasts ---------------------------------------------------------------


def _age_session(db, *, idle: timedelta):
    db.execute(UserSession.__table__.update().values(last_seen_at=datetime.now(UTC) - idle))
    db.flush()


def test_a_week_away_keeps_you_signed_in(api, db, outbox):
    register(api, outbox)
    _age_session(db, idle=timedelta(days=8))
    assert api.get("/api/auth/me").status_code == 200


def test_signed_out_after_30_days_without_a_visit(api, db, outbox):
    register(api, outbox)
    _age_session(db, idle=timedelta(days=30, minutes=1))
    assert api.get("/api/auth/me").status_code == 401


def test_sign_in_never_lasts_past_30_days(api, db, outbox):
    register(api, outbox)
    db.execute(
        UserSession.__table__.update().values(expires_at=datetime.now(UTC) - timedelta(seconds=1))
    )
    db.flush()
    assert api.get("/api/auth/me").status_code == 401
