"""Acceptance test L: platform admins manage the SaaS without unrestricted access to
customer information. Content needs customer-approved, time-limited, read-only access."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from app.core.tenancy import set_platform_admin_context, set_tenant_context
from app.modules.audit.models import AuditEvent
from app.modules.identity.models import User, UserMfa
from app.modules.organizations.models import Workspace
from app.modules.platform.models import PlatformAdmin, SupportAccessGrant

PW = "Admin-Pass-Strong-9"


def register(api, email, org, kind="agency"):
    api.cookies.clear()
    r = api.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": PW,
            "full_name": "Person Test",
            "organization_name": org,
            "organization_kind": kind,
        },
    )
    assert r.status_code == 201, r.text
    return r.json()


def login(api, email):
    """Signs in; for MFA accounts (admins) also completes the second step."""
    api.cookies.clear()
    r = api.post("/api/auth/login", json={"email": email, "password": PW})
    assert r.status_code == 200, r.text
    body = r.json()
    if body["mfa_required"]:
        from app.modules.email.service import MEMORY_OUTBOX
        from app.modules.identity.models import MfaEmailCode
        from tests.conftest import emailed_code

        _db = ADMIN_SECRETS["_db"]
        code = emailed_code(MEMORY_OUTBOX, email)
        # tests log in many times within the 30-second gap between code emails
        _db.execute(
            MfaEmailCode.__table__.update().values(
                created_at=datetime.now(UTC) - timedelta(minutes=1)
            )
        )
        _db.flush()
        r = api.post("/api/auth/mfa/verify", json={"code": code}, headers=h(body))
        assert r.status_code == 200, r.text
        body = r.json()
    return body


def h(s):
    return {"X-CSRF-Token": s["csrf_token"]}


ADMIN_SECRETS: dict = {}


def give_mfa(db, email):
    user = db.scalar(select(User).where(User.email == email))
    db.add(UserMfa(user_id=user.id, secret_encrypted="", enabled_at=datetime.now(UTC)))
    ADMIN_SECRETS["_db"] = db
    db.flush()


def make_admin(db, email, role="superadmin", with_mfa=True):
    """Platform admins must have two-step login, so test admins get it turned on."""
    user = db.scalar(select(User).where(User.email == email))
    db.add(PlatformAdmin(user_id=user.id, role=role))
    db.flush()
    if with_mfa:
        give_mfa(db, email)


@pytest.fixture
def world(api, db):
    """Two customers, plus a Workflux staff member who is a superadmin."""
    acme = register(api, "owner@acme.ng", "Acme Agency")
    api.post("/api/workspaces", json={"name": "Secret Client"}, headers=h(acme))
    kemi = register(api, "kemi@kemico.ng", "Kemi Co", kind="business")
    register(api, "staff@workfluxhq.ng", "Workflux Staff Org", kind="business")
    make_admin(db, "staff@workfluxhq.ng")
    staff = login(api, "staff@workfluxhq.ng")
    return {
        "acme": acme,
        "acme_id": acme["current_organization_id"],
        "kemi_id": kemi["current_organization_id"],
        "staff": staff,
    }


# --- Access to the admin area -----------------------------------------------------------


def test_admin_area_is_invisible_to_customers(api, world):
    login(api, "owner@acme.ng")
    for path in ("/api/admin/me", "/api/admin/organizations", "/api/admin/audit-events"):
        assert api.get(path).status_code == 404
    api.cookies.clear()
    assert api.get("/api/admin/me").status_code == 401


def test_admin_sees_all_customers_account_details(api, world):
    me = api.get("/api/admin/me").json()
    assert me["role"] == "superadmin"
    page = api.get("/api/admin/organizations").json()
    names = {o["name"] for o in page["items"]}
    assert {"Acme Agency", "Kemi Co"} <= names and page["total"] >= 3
    found = api.get("/api/admin/organizations", params={"search": "acme"}).json()
    assert [o["name"] for o in found["items"]] == ["Acme Agency"]
    detail = api.get(f"/api/admin/organizations/{world['acme_id']}").json()
    assert detail["members"] == [
        {"full_name": "Person Test", "email": "owner@acme.ng", "role": "owner", "status": "active"}
    ]


# --- No automatic access to customer content -------------------------------------------


def test_admin_mode_cannot_read_customer_content(db, world):
    staff = db.scalar(select(User).where(User.email == "staff@workfluxhq.ng"))
    set_platform_admin_context(db, staff.id)
    assert db.scalars(select(Workspace)).all() == []
    org_events = db.scalars(select(AuditEvent).where(AuditEvent.organization_id.is_not(None)))
    assert org_events.all() == []


def test_admin_cannot_open_customer_pages_without_grant(api, world):
    assert api.get("/api/workspaces").status_code == 200  # their own staff org only
    names = [w["name"] for w in api.get("/api/workspaces").json()]
    assert "Secret Client" not in names
    r = api.post(
        "/api/auth/switch-organization",
        json={"organization_id": world["acme_id"]},
        headers=h(world["staff"]),
    )
    assert r.status_code == 404


def test_admin_flag_never_carries_into_tenant_work(db, world):
    staff = db.scalar(select(User).where(User.email == "staff@workfluxhq.ng"))
    set_platform_admin_context(db, staff.id)
    assert db.scalar(text("SELECT app_is_platform_admin()")) is True
    set_tenant_context(db, uuid.UUID(world["acme_id"]), staff.id)
    assert db.scalar(text("SELECT app_is_platform_admin()")) is False


def test_platform_audit_log_shows_platform_events_only(api, world):
    events = api.get("/api/admin/audit-events").json()
    actions = {e["action"] for e in events}
    assert "user.registered" in actions
    assert "organization.created" not in actions and "workspace.created" not in actions


# --- Suspend and reactivate -------------------------------------------------------------


def test_superadmin_suspends_and_reactivates_customer(api, world):
    url = f"/api/admin/organizations/{world['acme_id']}"
    r = api.post(f"{url}/suspend", json={"reason": "Unpaid for 60 days"}, headers=h(world["staff"]))
    assert r.status_code == 200 and r.json()["status"] == "suspended"
    assert (
        api.post(
            f"{url}/suspend", json={"reason": "again again"}, headers=h(world["staff"])
        ).status_code
        == 409
    )

    login(api, "owner@acme.ng")
    assert api.get("/api/workspaces").status_code == 403

    staff = login(api, "staff@workfluxhq.ng")
    r = api.post(f"{url}/reactivate", json={"reason": "Payment received"}, headers=h(staff))
    assert r.json()["status"] == "active"

    login(api, "owner@acme.ng")
    assert api.get("/api/workspaces").status_code == 200


def test_customer_log_records_platform_suspension(api, db, world):
    url = f"/api/admin/organizations/{world['acme_id']}"
    api.post(f"{url}/suspend", json={"reason": "Abuse report"}, headers=h(world["staff"]))
    set_tenant_context(db, uuid.UUID(world["acme_id"]), None)
    actions = db.scalars(select(AuditEvent.action)).all()
    assert "platform.organization_suspended" in actions


def test_support_admin_cannot_suspend(api, db, world):
    register(api, "helper@workfluxhq.ng", "Helper Org", kind="business")
    make_admin(db, "helper@workfluxhq.ng", role="support")
    helper = login(api, "helper@workfluxhq.ng")
    url = f"/api/admin/organizations/{world['acme_id']}/suspend"
    assert api.post(url, json={"reason": "Just testing"}, headers=h(helper)).status_code == 403


# --- Support access ---------------------------------------------------------------------


def request_access(api, world):
    r = api.post(
        "/api/admin/support-access",
        json={"organization_id": world["acme_id"], "reason": "Customer ticket #42: broken page"},
        headers=h(world["staff"]),
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_full_support_access_flow(api, db, world):
    grant = request_access(api, world)
    assert grant["status"] == "requested"
    # Cannot enter before the customer approves.
    enter = f"/api/admin/support-access/{grant['id']}/enter"
    assert api.post(enter, headers=h(world["staff"])).status_code == 409

    # Customer owner sees the request with its reason and approves for 2 hours.
    acme = login(api, "owner@acme.ng")
    requests = api.get("/api/support-access").json()
    assert [(g["status"], g["reason"]) for g in requests] == [
        ("requested", "Customer ticket #42: broken page")
    ]
    r = api.post(f"/api/support-access/{grant['id']}/approve", json={"hours": 2}, headers=h(acme))
    assert r.status_code == 200 and r.json()["status"] == "approved"

    # Admin enters and can READ the customer's pages.
    staff = login(api, "staff@workfluxhq.ng")
    assert api.post(enter, headers=h(staff)).status_code == 200
    names = [w["name"] for w in api.get("/api/workspaces").json()]
    assert names == ["Agency HQ", "Secret Client"]
    # ...but cannot change anything.
    r = api.post("/api/workspaces", json={"name": "Admin Was Here"}, headers=h(staff))
    assert r.status_code == 403 and "read-only" in r.json()["detail"]

    # Every page viewed is in the customer's own audit log.
    set_tenant_context(db, uuid.UUID(world["acme_id"]), None)
    viewed = db.scalars(select(AuditEvent).where(AuditEvent.action == "support.viewed")).all()
    assert [e.details["path"] for e in viewed] == ["/api/workspaces"]


def test_revoked_access_ends_immediately(api, db, world):
    grant = request_access(api, world)
    acme = login(api, "owner@acme.ng")
    api.post(f"/api/support-access/{grant['id']}/approve", json={"hours": 2}, headers=h(acme))
    staff = login(api, "staff@workfluxhq.ng")
    staff_cookie = api.cookies.get("wmhq_session")
    api.post(f"/api/admin/support-access/{grant['id']}/enter", headers=h(staff))
    assert api.get("/api/workspaces").status_code == 200

    acme = login(api, "owner@acme.ng")
    api.post(f"/api/support-access/{grant['id']}/revoke", json={}, headers=h(acme))

    api.cookies.clear()
    api.cookies.set("wmhq_session", staff_cookie)
    r = api.get("/api/workspaces")
    assert r.status_code == 403 and r.json()["detail"] == "Support access has ended"
    # Session is back to normal (no org), not stuck in support mode.
    assert api.get("/api/auth/me").json()["current_organization_id"] is None


def test_expired_access_ends(api, db, world):
    grant = request_access(api, world)
    acme = login(api, "owner@acme.ng")
    api.post(f"/api/support-access/{grant['id']}/approve", json={"hours": 1}, headers=h(acme))
    staff = login(api, "staff@workfluxhq.ng")
    api.post(f"/api/admin/support-access/{grant['id']}/enter", headers=h(staff))
    set_tenant_context(db, uuid.UUID(world["acme_id"]), None)
    db.get(SupportAccessGrant, uuid.UUID(grant["id"])).expires_at = datetime.now(UTC) - timedelta(
        seconds=1
    )
    db.flush()
    assert api.get("/api/workspaces").status_code == 403


def test_customer_can_deny_and_limits_apply(api, world):
    grant = request_access(api, world)
    acme = login(api, "owner@acme.ng")
    url = f"/api/support-access/{grant['id']}"
    assert api.post(f"{url}/approve", json={"hours": 500}, headers=h(acme)).status_code == 422
    assert api.post(f"{url}/approve", json={}, headers=h(acme)).status_code == 400
    assert api.post(f"{url}/deny", headers=h(acme)).json()["status"] == "denied"
    assert api.post(f"{url}/approve", json={"hours": 1}, headers=h(acme)).status_code == 409
    staff = login(api, "staff@workfluxhq.ng")
    assert (
        api.post(f"/api/admin/support-access/{grant['id']}/enter", headers=h(staff)).status_code
        == 409
    )


def test_only_org_managers_decide_and_other_orgs_cannot_see(api, db, world):
    grant = request_access(api, world)
    # Another customer sees nothing and cannot approve.
    kemi = login(api, "kemi@kemico.ng")
    assert api.get("/api/support-access").json() == []
    r = api.post(f"/api/support-access/{grant['id']}/approve", json={"hours": 1}, headers=h(kemi))
    assert r.status_code == 404


def test_grant_is_tied_to_the_admin_who_asked(api, db, world):
    grant = request_access(api, world)
    acme = login(api, "owner@acme.ng")
    api.post(f"/api/support-access/{grant['id']}/approve", json={"hours": 1}, headers=h(acme))
    register(api, "other@workfluxhq.ng", "Other Staff Org", kind="business")
    make_admin(db, "other@workfluxhq.ng", role="support")
    other = login(api, "other@workfluxhq.ng")
    r = api.post(f"/api/admin/support-access/{grant['id']}/enter", headers=h(other))
    assert r.status_code == 404


def test_removed_admin_loses_support_access(api, db, world):
    grant = request_access(api, world)
    acme = login(api, "owner@acme.ng")
    api.post(f"/api/support-access/{grant['id']}/approve", json={"hours": 1}, headers=h(acme))
    staff = login(api, "staff@workfluxhq.ng")
    api.post(f"/api/admin/support-access/{grant['id']}/enter", headers=h(staff))
    staff_user = db.scalar(select(User).where(User.email == "staff@workfluxhq.ng"))
    db.delete(db.get(PlatformAdmin, staff_user.id))
    db.flush()
    assert api.get("/api/workspaces").status_code == 403


# --- Managing platform admins -----------------------------------------------------------


def test_superadmin_manages_admins_with_safety_rules(api, db, world):
    register(api, "helper@workfluxhq.ng", "Helper Org", kind="business")
    staff = login(api, "staff@workfluxhq.ng")
    r = api.post(
        "/api/admin/admins",
        json={"email": "helper@workfluxhq.ng", "role": "support"},
        headers=h(staff),
    )
    assert r.status_code == 201 and r.json()["role"] == "support"
    assert {a["email"] for a in api.get("/api/admin/admins").json()} == {
        "staff@workfluxhq.ng",
        "helper@workfluxhq.ng",
    }
    staff_id = next(
        a["user_id"] for a in api.get("/api/admin/admins").json() if a["role"] == "superadmin"
    )
    assert api.delete(f"/api/admin/admins/{staff_id}", headers=h(staff)).status_code == 400

    login(api, "helper@workfluxhq.ng")
    r = api.get("/api/admin/organizations")
    assert r.status_code == 403 and "two-step" in r.json()["detail"]  # new admin: no MFA yet
    give_mfa(db, "helper@workfluxhq.ng")
    login(api, "helper@workfluxhq.ng")
    assert api.get("/api/admin/admins").status_code == 403  # support role: no admin management
    assert api.get("/api/admin/organizations").status_code == 200


def test_unknown_email_cannot_become_admin(api, world):
    r = api.post(
        "/api/admin/admins",
        json={"email": "nobody@nowhere.ng", "role": "support"},
        headers=h(world["staff"]),
    )
    assert r.status_code == 404


def test_cli_creates_first_admin(migrated_engine):
    """The server command works against a real database (committed, then cleaned up)."""
    from sqlalchemy.orm import Session

    from app.cli import main

    email = f"founder-{uuid.uuid4().hex[:8]}@workfluxhq.ng"
    with Session(migrated_engine) as s:
        s.add(User(email=email, full_name="Founder Test"))
        s.commit()
    try:
        assert main(["grant-platform-admin", "--email", email, "--role", "superadmin"]) == 0
        assert main(["grant-platform-admin", "--email", "missing@nowhere.ng"]) == 1
        with Session(migrated_engine) as s:
            user = s.scalar(select(User).where(User.email == email))
            assert s.get(PlatformAdmin, user.id).role == "superadmin"
    finally:
        with Session(migrated_engine) as s:
            user = s.scalar(select(User).where(User.email == email))
            s.execute(text("DELETE FROM platform_admins WHERE user_id = :u"), {"u": user.id})
            s.delete(user)
            s.commit()


def test_admin_without_two_step_login_is_refused(api, db, world):
    register(api, "nomfa@workfluxhq.ng", "No MFA Org", kind="business")
    make_admin(db, "nomfa@workfluxhq.ng", role="support", with_mfa=False)
    login(api, "nomfa@workfluxhq.ng")
    r = api.get("/api/admin/organizations")
    assert r.status_code == 403 and "two-step" in r.json()["detail"]


def test_admin_emails_setting_makes_superadmins_once(api, db, monkeypatch):
    """For hosts with no server shell: PLATFORM_ADMIN_EMAILS grants admin on start."""
    from app.cli import grant_admins_from_settings
    from app.core.config import get_settings

    register(api, "boss@workfluxhq.ng", "Boss Org", kind="business")
    monkeypatch.setattr(
        get_settings(), "platform_admin_emails", " Boss@WorkfluxHQ.ng , nobody@nowhere.ng"
    )
    notes = grant_admins_from_settings(db)
    assert "boss@workfluxhq.ng: now a platform superadmin" in notes
    assert "nobody@nowhere.ng: no account yet, sign up first" in notes
    user = db.scalar(select(User).where(User.email == "boss@workfluxhq.ng"))
    admin = db.get(PlatformAdmin, user.id)
    assert admin is not None and admin.role == "superadmin"
    # Running again (every restart) changes nothing, and never downgrades an admin.
    assert grant_admins_from_settings(db) == ["nobody@nowhere.ng: no account yet, sign up first"]
