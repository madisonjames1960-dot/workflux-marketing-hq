"""Acceptance test A (register + create organisation) and authentication security, over HTTP."""

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.tenancy import clear_tenant_context
from app.modules.audit.models import AuditEvent
from app.modules.identity.models import User, UserSession

GOOD_PASSWORD = "Correct-Horse-42!"


def register(api: TestClient, email="ada@acme.ng", org="Acme Ltd", kind="business", **extra):
    payload = {
        "email": email,
        "password": GOOD_PASSWORD,
        "full_name": "Ada Obi",
        "organization_name": org,
        "organization_kind": kind,
    } | extra
    return api.post("/api/auth/register", json=payload)


def csrf(resp) -> dict[str, str]:
    return {"X-CSRF-Token": resp.json()["csrf_token"]}


# --- Acceptance test A -------------------------------------------------------------------


def test_business_can_register_and_create_organisation(api, db):
    resp = register(api)
    assert resp.status_code == 201, resp.text
    body = resp.json()
    assert body["user"]["email"] == "ada@acme.ng"
    assert len(body["organizations"]) == 1
    org = body["organizations"][0]
    assert (org["name"], org["kind"], org["role"]) == ("Acme Ltd", "business", "owner")
    assert body["current_organization_id"] == org["id"]

    # Session cookie is HttpOnly and SameSite=Lax.
    cookie_header = resp.headers["set-cookie"].lower()
    assert "wmhq_session=" in cookie_header
    assert "httponly" in cookie_header and "samesite=lax" in cookie_header

    # Signed in: can read their organisation and its default workspace.
    assert api.get("/api/organizations/current").json()["name"] == "Acme Ltd"
    workspaces = api.get("/api/workspaces").json()
    assert [(w["name"], w["is_default"]) for w in workspaces] == [("Main", True)]


def test_password_is_stored_hashed_never_plain(api, db):
    register(api)
    clear_tenant_context(db)
    user = db.scalar(select(User).where(User.email == "ada@acme.ng"))
    assert user.password_hash.startswith("$argon2id$")
    assert GOOD_PASSWORD not in user.password_hash


def test_session_token_is_stored_hashed(api, db):
    resp = register(api)
    token = resp.cookies.get("wmhq_session")
    stored = db.scalars(select(UserSession.token_hash)).all()
    assert token and token not in stored and len(stored[0]) == 64


def test_same_organisation_name_gets_its_own_address(api):
    first = register(api, email="one@a.ng", org="Acme Ltd").json()["organizations"][0]
    api.cookies.clear()
    second = register(api, email="two@b.ng", org="Acme Ltd").json()["organizations"][0]
    assert first["slug"] == "acme-ltd"
    assert second["slug"].startswith("acme-ltd-") and second["id"] != first["id"]


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("password", "short"),
        ("password", "aaaaaaaaaaaa"),
        ("password", "adalovelace-2026"),  # contains email name
        ("email", "not-an-email"),
        ("organization_kind", "government"),
        ("organization_name", "A"),
    ],
)
def test_register_rejects_bad_input(api, field, value):
    resp = register(api, **({"email": "adalovelace@acme.ng"} | {field: value}))
    assert resp.status_code in (400, 422), resp.text


def test_register_rejects_unknown_fields(api):
    assert register(api, is_admin=True).status_code == 422


def test_cannot_register_same_email_twice(api):
    assert register(api, email="dup@acme.ng").status_code == 201
    api.cookies.clear()
    resp = register(api, email="DUP@acme.ng", org="Other")
    assert resp.status_code == 400
    assert "sign" in resp.json()["detail"].lower()


# --- Login, logout, sessions -------------------------------------------------------------


def test_login_logout_flow(api):
    register(api)
    api.cookies.clear()
    assert api.get("/api/auth/me").status_code == 401

    resp = api.post("/api/auth/login", json={"email": "ADA@acme.ng", "password": GOOD_PASSWORD})
    assert resp.status_code == 200
    assert resp.json()["current_organization_id"] is not None  # only one org -> auto-selected
    assert api.get("/api/auth/me").status_code == 200

    out = api.post("/api/auth/logout", headers=csrf(resp))
    assert out.status_code == 204
    # The old cookie no longer works even if replayed.
    api.cookies.set("wmhq_session", resp.cookies.get("wmhq_session"))
    assert api.get("/api/auth/me").status_code == 401


def test_wrong_password_and_unknown_email_get_same_answer(api, db):
    register(api)
    api.cookies.clear()
    a = api.post("/api/auth/login", json={"email": "ada@acme.ng", "password": "Wrong-pass-123"})
    b = api.post("/api/auth/login", json={"email": "nobody@acme.ng", "password": "Wrong-pass-123"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json() == {"detail": "Email or password is incorrect"}


def test_tenants_cannot_read_platform_audit_events(api, db):
    """Failed logins are platform events: written, but hidden from every customer."""
    from app.core.tenancy import set_tenant_context

    org_id = register(api).json()["current_organization_id"]
    api.cookies.clear()
    api.post("/api/auth/login", json={"email": "ada@acme.ng", "password": "Wrong-pass-123"})
    set_tenant_context(db, org_id, None)
    actions = db.scalars(select(AuditEvent.action)).all()
    assert "auth.login_failed" not in actions and "organization.created" in actions


def test_login_rate_limited_per_email(api):
    register(api)
    api.cookies.clear()
    bad = {"email": "ada@acme.ng", "password": "Wrong-pass-123"}
    codes = [api.post("/api/auth/login", json=bad).status_code for _ in range(9)]
    assert codes[:8] == [401] * 8 and codes[8] == 429
    blocked = api.post("/api/auth/login", json={"email": "ada@acme.ng", "password": GOOD_PASSWORD})
    assert blocked.status_code == 429  # even the right password waits
    assert int(blocked.headers["Retry-After"]) > 0


def test_expired_session_is_rejected(api, db):
    register(api)
    from datetime import UTC, datetime, timedelta

    for s in db.scalars(select(UserSession)):
        s.expires_at = datetime.now(UTC) - timedelta(seconds=1)
    db.flush()
    assert api.get("/api/auth/me").status_code == 401


def test_disabled_user_is_signed_out(api, db):
    register(api)
    db.scalar(select(User)).is_active = False
    db.flush()
    assert api.get("/api/auth/me").status_code == 401


# --- CSRF ---------------------------------------------------------------------------------


def test_unsafe_requests_need_csrf_token(api):
    register(api, kind="agency")
    no_token = api.post("/api/workspaces", json={"name": "Client One"})
    wrong = api.post("/api/workspaces", json={"name": "Client One"}, headers={"X-CSRF-Token": "x"})
    assert no_token.status_code == wrong.status_code == 403


# --- Organisations, switching and permissions -------------------------------------------


def test_agency_adds_client_workspaces_business_cannot(api):
    agency = register(api, email="boss@agency.ng", org="Bright Agency", kind="agency")
    resp = api.post("/api/workspaces", json={"name": "Client One"}, headers=csrf(agency))
    assert resp.status_code == 201
    names = [w["name"] for w in api.get("/api/workspaces").json()]
    assert names == ["Agency HQ", "Client One"]

    api.cookies.clear()
    biz = register(api, email="owner@shop.ng", org="Corner Shop")
    resp = api.post("/api/workspaces", json={"name": "Extra"}, headers=csrf(biz))
    assert resp.status_code == 400


def test_member_without_permission_is_blocked(api, db):
    from app.core.tenancy import set_tenant_context
    from app.modules.organizations.models import Organization
    from app.modules.organizations.service import add_member

    owner_resp = register(api, email="boss@agency.ng", org="Bright Agency", kind="agency")
    org_id = owner_resp.json()["current_organization_id"]
    api.cookies.clear()
    member_resp = register(api, email="staff@agency.ng", org="Staff Own Co")

    set_tenant_context(db, org_id, None)
    org = db.get(Organization, org_id)
    owner = db.scalar(select(User).where(User.email == "boss@agency.ng"))
    staff = db.scalar(select(User).where(User.email == "staff@agency.ng"))
    add_member(db, organization_id=org.id, actor=owner, user=staff, role_key="member")
    db.flush()

    switched = api.post(
        "/api/auth/switch-organization", json={"organization_id": org_id}, headers=csrf(member_resp)
    )
    assert switched.status_code == 200
    assert len(switched.json()["organizations"]) == 2
    resp = api.post("/api/workspaces", json={"name": "Sneaky"}, headers=csrf(member_resp))
    assert resp.status_code == 403


def test_cannot_switch_into_someone_elses_organisation(api):
    other = register(api, email="x@other.ng", org="Other Org").json()["current_organization_id"]
    api.cookies.clear()
    me = register(api, email="me@mine.ng", org="My Org")
    resp = api.post(
        "/api/auth/switch-organization", json={"organization_id": other}, headers=csrf(me)
    )
    assert resp.status_code == 404
    assert api.get("/api/organizations/current").json()["name"] == "My Org"


def test_two_orgs_over_http_see_only_their_own_workspaces(api):
    a = register(api, email="a@a.ng", org="Agency A", kind="agency")
    api.post("/api/workspaces", json={"name": "A Client"}, headers=csrf(a))
    a_cookie = api.cookies.get("wmhq_session")
    api.cookies.clear()
    b = register(api, email="b@b.ng", org="Agency B", kind="agency")
    api.post("/api/workspaces", json={"name": "B Client"}, headers=csrf(b))

    assert [w["name"] for w in api.get("/api/workspaces").json()] == ["Agency HQ", "B Client"]
    api.cookies.clear()
    api.cookies.set("wmhq_session", a_cookie)
    assert [w["name"] for w in api.get("/api/workspaces").json()] == ["Agency HQ", "A Client"]


def test_removed_member_loses_access_immediately(api, db):
    from app.modules.organizations.models import Membership

    register(api)
    assert api.get("/api/workspaces").status_code == 200
    for m in db.scalars(select(Membership)):
        m.status = "disabled"
    db.flush()
    assert api.get("/api/workspaces").status_code == 403


def test_create_second_organisation_and_switch(api):
    first = register(api)
    resp = api.post(
        "/api/organizations", json={"name": "Side Project", "kind": "agency"}, headers=csrf(first)
    )
    assert resp.status_code == 201
    assert api.get("/api/organizations/current").json()["name"] == "Side Project"
    me = api.get("/api/auth/me").json()
    assert sorted(o["name"] for o in me["organizations"]) == ["Acme Ltd", "Side Project"]
