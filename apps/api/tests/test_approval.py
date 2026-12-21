"""Billing switched off, and new sign-ups waiting for a platform admin's approval."""

import pytest

from app.core.config import get_settings
from tests.test_billing import end_trial, sub_of
from tests.test_platform_admin import h, login, make_admin, register

ADMIN = "staff@workfluxhq.ng"


@pytest.fixture
def approval_mode(monkeypatch):
    """The settings this change ships with: billing off, approval on."""
    monkeypatch.setattr(get_settings(), "billing_enabled", False)
    monkeypatch.setattr(get_settings(), "signup_approval_required", True)
    monkeypatch.setattr(get_settings(), "platform_admin_emails", "boss@workfluxhq.ng")


@pytest.fixture
def staff(api, db, approval_mode):
    """A superadmin whose own organisation is approved."""
    register(api, ADMIN, "Workflux Staff Org", kind="business")
    make_admin(db, ADMIN)
    session = login(api, ADMIN)
    org_id = session["current_organization_id"]
    r = api.post(
        f"/api/admin/billing/{org_id}/approval", json={"action": "approve"}, headers=h(session)
    )
    assert r.status_code == 200, r.text
    return session


def test_new_signup_waits_and_admin_is_told(api, outbox, approval_mode):
    s = register(api, "ada@waiting.ng", "Waiting Co", kind="business")
    assert s["approval"]["status"] == "pending"
    assert s["approval"]["organization_name"] == "Waiting Co"
    assert s["organizations"][0]["approval_status"] == "pending"
    assert api.get("/api/organizations/current").status_code == 403
    assert "waiting for approval" in api.get("/api/organizations/current").json()["detail"]
    sent = {(m.to, m.template) for m in outbox}
    assert ("ada@waiting.ng", "signup_waiting") in sent
    assert ("boss@workfluxhq.ng", "signup_for_admin") in sent
    # Signing out still works while waiting.
    assert api.get("/api/auth/me").json()["approval"]["status"] == "pending"
    assert api.post("/api/auth/logout", headers=h(s)).status_code == 204


def test_admin_approves_removes_and_approves_again(api, db, outbox, staff):
    s = register(api, "bola@approve.ng", "Approve Co", kind="agency")
    org_id = s["current_organization_id"]

    # Customers cannot use the approval controls.
    assert (
        api.post(f"/api/admin/billing/{org_id}/approval", json={"action": "approve"}, headers=h(s))
    ).status_code == 404

    admin = login(api, ADMIN)
    page = api.get("/api/admin/billing", params={"approval_status": "pending"}).json()
    assert page["waiting"] >= 1 and page["billing_enabled"] is False
    assert [row["name"] for row in page["items"]] == ["Approve Co"]
    assert page["items"][0]["owner_email"] == "bola@approve.ng"

    outbox.clear()
    r = api.post(
        f"/api/admin/billing/{org_id}/approval", json={"action": "approve"}, headers=h(admin)
    )
    assert r.status_code == 200 and r.json()["approval_status"] == "approved"
    assert ("bola@approve.ng", "account_approved") in {(m.to, m.template) for m in outbox}

    s = login(api, "bola@approve.ng")
    assert s["approval"] is None
    assert api.get("/api/organizations/current").status_code == 200
    made = api.post("/api/workspaces", json={"name": "Client One"}, headers=h(s))
    assert made.status_code == 201, made.text

    admin = login(api, ADMIN)
    bad = api.post(
        f"/api/admin/billing/{org_id}/approval", json={"action": "decline"}, headers=h(admin)
    )
    assert bad.status_code == 400
    r = api.post(
        f"/api/admin/billing/{org_id}/approval", json={"action": "remove"}, headers=h(admin)
    )
    assert r.json()["approval_status"] == "removed"

    s = login(api, "bola@approve.ng")
    assert s["approval"]["status"] == "removed"
    assert api.get("/api/organizations/current").status_code == 403

    admin = login(api, ADMIN)
    r = api.post(
        f"/api/admin/billing/{org_id}/approval", json={"action": "approve"}, headers=h(admin)
    )
    assert r.json()["approval_status"] == "approved"
    login(api, "bola@approve.ng")
    assert api.get("/api/organizations/current").status_code == 200


def test_decline_a_waiting_signup(api, staff):
    s = register(api, "chidi@decline.ng", "Decline Co", kind="business")
    org_id = s["current_organization_id"]
    admin = login(api, ADMIN)
    r = api.post(
        f"/api/admin/billing/{org_id}/approval", json={"action": "decline"}, headers=h(admin)
    )
    assert r.json()["approval_status"] == "declined"
    bad = api.post(
        f"/api/admin/billing/{org_id}/approval", json={"action": "delete"}, headers=h(admin)
    )
    assert bad.status_code == 422
    assert login(api, "chidi@decline.ng")["approval"]["status"] == "declined"


def test_billing_off_unlocks_ended_trials_and_hides_payment(api, db, staff):
    s = register(api, "dayo@trial.ng", "Trial Co", kind="agency")
    org_id = s["current_organization_id"]
    admin = login(api, ADMIN)
    api.post(f"/api/admin/billing/{org_id}/approval", json={"action": "approve"}, headers=h(admin))
    end_trial(db, org_id)

    s = login(api, "dayo@trial.ng")
    assert s["billing_enabled"] is False
    # The trial has ended, but nothing is locked while billing is off.
    made = api.post("/api/workspaces", json={"name": "Still Works"}, headers=h(s))
    assert made.status_code == 201, made.text
    overview = api.get("/api/billing/overview").json()
    assert overview["billing_enabled"] is False
    checkout = api.post("/api/billing/checkout", json={"plan": "starter"}, headers=h(s))
    assert checkout.status_code == 409
    assert api.post("/api/billing/card-link", headers=h(s)).status_code == 409
    # The trial date is kept, for when billing comes back.
    assert sub_of(db, org_id).trial_ends_at is not None


def test_approval_switch_off_lets_everyone_in(api, approval_mode, monkeypatch):
    monkeypatch.setattr(get_settings(), "signup_approval_required", False)
    s = register(api, "open@open.ng", "Open Co", kind="business")
    assert s["approval"] is None
    assert api.get("/api/organizations/current").status_code == 200


def test_scheduled_work_waits_while_not_approved(db, api, approval_mode):
    """AI work for an organisation that is not approved waits instead of running."""
    import uuid

    from sqlalchemy import select

    from app.ai import jobs
    from app.core.tenancy import set_tenant_context
    from app.modules.organizations.models import Workspace

    s = register(api, "eze@jobs.ng", "Jobs Co", kind="business")
    org_id = uuid.UUID(s["current_organization_id"])
    set_tenant_context(db, org_id, None)
    ws = db.scalar(select(Workspace))
    kind = next(iter(jobs.HANDLERS))
    job = jobs.enqueue(
        db, organization_id=org_id, workspace_id=ws.id, user_id=None, kind=kind, payload={}
    )
    assert jobs.run_job(db, job.id, org_id, 1) == "paused"
