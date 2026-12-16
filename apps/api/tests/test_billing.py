"""Billing (Phase 6): 14-day free trial, Paystack plans, view-only when the plan ends,
user limits, Paystack webhooks, and the platform admin's trial controls.

Paystack is never called: every request goes to a fake Paystack (httpx.MockTransport)."""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import select

from app.core.config import get_settings
from app.core.tenancy import set_tenant_context
from app.modules.billing import paystack
from app.modules.billing.models import Payment, PaystackPlan, Subscription
from tests.test_platform_admin import h, login, make_admin, register

KEY = "sk_test_fake_key_for_tests_only"
NOW = datetime.now(UTC)


class FakePaystack:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []
        self.verify: dict[str, dict] = {}
        self.subscriptions: list[dict] = []
        # One fake Paystack business per secret key: plan codes belong to one of them.
        self.key = KEY
        self.plans: dict[str, dict[str, dict]] = {}
        self.plan_lookup_status = 200

    def __call__(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content) if request.content else {}
        path = request.url.path
        self.calls.append((request.method, path, body))
        assert request.headers["authorization"] == f"Bearer {self.key}"
        plans = self.plans.setdefault(self.key, {})
        if path == "/plan" and request.method == "POST":
            code = f"PLN_{body['amount']}_{body['currency']}"
            if self.key != KEY:
                code += f"_{len(self.plans)}"
            plans[code] = {"plan_code": code, **body}
            data = {"plan_code": code}
        elif path.startswith("/plan/") and request.method == "GET":
            if self.plan_lookup_status != 200:
                return httpx.Response(self.plan_lookup_status, json={"status": False})
            found = plans.get(path.rsplit("/", 1)[1])
            if found is None:
                return httpx.Response(404, json={"status": False, "message": "Plan not found"})
            data = found
        elif path == "/transaction/initialize":
            data = {
                "authorization_url": "https://checkout.paystack.com/fake",
                "reference": body["reference"],
            }
        elif path.startswith("/transaction/verify/"):
            data = self.verify.get(path.rsplit("/", 1)[1], {"status": "abandoned"})
        elif path == "/subscription/disable":
            data = {}
        elif path.startswith("/customer/"):
            data = {"id": 42, "customer_code": path.rsplit("/", 1)[1]}
        elif path == "/subscription" and request.method == "GET":
            assert request.url.params["customer"] == "42"
            data = self.subscriptions
        elif path.endswith("/manage/link"):
            data = {"link": "https://paystack.com/manage/fake"}
        else:
            return httpx.Response(404, json={"status": False, "message": "Not found"})
        return httpx.Response(200, json={"status": True, "data": data})

    def paths(self, method: str | None = None) -> list[str]:
        return [p for m, p, _ in self.calls if method is None or m == method]


@pytest.fixture
def fake(monkeypatch):
    fake = FakePaystack()
    monkeypatch.setattr(get_settings(), "paystack_secret_key", KEY)
    monkeypatch.setattr(paystack, "TRANSPORT", httpx.MockTransport(fake))
    return fake


def sub_of(db, org_id) -> Subscription:
    set_tenant_context(db, uuid.UUID(str(org_id)), None)
    return db.scalar(
        select(Subscription).where(Subscription.organization_id == uuid.UUID(str(org_id)))
    )


def end_trial(db, org_id) -> None:
    sub = sub_of(db, org_id)
    sub.trial_ends_at = NOW - timedelta(hours=1)
    db.flush()


def signed(body: dict, key: str = KEY) -> tuple[bytes, dict]:
    raw = json.dumps(body).encode()
    sig = hmac.new(key.encode(), raw, hashlib.sha512).hexdigest()
    return raw, {"x-paystack-signature": sig, "content-type": "application/json"}


def webhook(api, body: dict, key: str = KEY):
    raw, headers = signed(body, key)
    return api.post("/api/billing/paystack/webhook", content=raw, headers=headers)


def paid_checkout(api, db, fake, owner, plan="growth", interval="monthly", currency="NGN"):
    """Checkout and come back from Paystack with a successful payment."""
    r = api.post(
        "/api/billing/checkout",
        json={"plan": plan, "interval": interval, "currency": currency},
        headers=h(owner),
    )
    assert r.status_code == 200, r.text
    ref = r.json()["reference"]
    amount = {"starter": 1_500_000, "growth": 2_500_000, "business": 3_500_000}[plan]
    if interval == "yearly":
        amount *= 11
    fake.verify[ref] = {
        "status": "success",
        "amount": amount,
        "currency": currency,
        "paid_at": NOW.isoformat(),
        "customer": {"customer_code": "CUS_acme", "email": "owner@acme.ng"},
    }
    r = api.post("/api/billing/confirm", json={"reference": ref}, headers=h(owner))
    assert r.status_code == 200, r.text
    return ref, r.json()


@pytest.fixture
def acme(api):
    return register(api, "owner@acme.ng", "Acme Agency")


# --- Free trial ----------------------------------------------------------------------------


def test_new_organisation_starts_a_14_day_free_trial(api, acme):
    r = api.get("/api/billing/overview")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["access"]["state"] == "full"
    assert body["access"]["status"] == "trialing"
    assert body["access"]["plan_name"] == "Free trial"
    assert body["access"]["days_left"] == 14
    assert body["can_manage"] is True
    assert body["payments_ready"] is False  # no Paystack key in tests by default
    assert body["currencies"] == ["NGN"]
    prices = {p["key"]: p["prices"]["NGN"]["monthly"] for p in body["plans"]}
    assert prices == {"starter": 1_500_000, "growth": 2_500_000, "business": 3_500_000}
    yearly = {p["key"]: p["prices"]["NGN"]["yearly"] for p in body["plans"]}
    assert yearly["growth"] == 27_500_000  # 11 months


def test_after_the_trial_the_account_is_view_only(api, db, acme):
    end_trial(db, acme["current_organization_id"])
    overview = api.get("/api/billing/overview").json()
    assert overview["access"]["state"] == "read_only"
    assert overview["access"]["status"] == "expired"
    # Reading still works.
    assert api.get("/api/workspaces").status_code == 200
    # Making changes does not.
    r = api.post("/api/workspaces", json={"name": "New Client"}, headers=h(acme))
    assert r.status_code == 402
    assert "view-only" in r.json()["detail"]
    # Signing out and the Billing page still work.
    assert (
        api.post("/api/billing/checkout", json={"plan": "starter"}, headers=h(acme)).status_code
        == 409
    )
    assert api.post("/api/auth/logout", headers=h(acme)).status_code in (200, 204)


def test_scheduled_work_waits_while_view_only(api, db, acme):
    from app.ai import jobs
    from app.ai.models import AIJobQueue
    from app.modules.organizations.models import Workspace

    org_id = uuid.UUID(acme["current_organization_id"])
    set_tenant_context(db, org_id, None)

    ws = db.scalar(select(Workspace))
    kind = next(iter(jobs.HANDLERS))
    job = jobs.enqueue(
        db, organization_id=org_id, workspace_id=ws.id, user_id=None, kind=kind, payload={}
    )
    end_trial(db, org_id)
    assert jobs.run_job(db, job.id, org_id, 1) == "paused"
    queued = db.scalar(select(AIJobQueue).where(AIJobQueue.job_id == job.id))
    assert queued is not None and queued.run_after > NOW + timedelta(minutes=30)
    db.refresh(job)
    assert job.status == "queued"


# --- Paying ----------------------------------------------------------------------------------


def test_paying_is_not_set_up_without_a_key(api, acme):
    r = api.post("/api/billing/checkout", json={"plan": "starter"}, headers=h(acme))
    assert r.status_code == 409
    assert "not set up" in r.json()["detail"]


def test_checkout_and_confirm_unlocks_the_plan(api, db, fake, acme, outbox):
    end_trial(db, acme["current_organization_id"])
    ref, body = paid_checkout(api, db, fake, acme, plan="growth")
    assert body["status"] == "success"
    assert body["access"]["state"] == "full"
    assert body["access"]["plan_name"] == "Growth"
    assert body["access"]["max_users"] == 5
    end = datetime.fromisoformat(body["access"]["current_period_end"])
    assert timedelta(days=27) < end - NOW < timedelta(days=32)
    # Paystack got the plan and a checkout for the right amount, with our organisation.
    init = next(b for m, p, b in fake.calls if p == "/transaction/initialize")
    assert init["amount"] == 2_500_000 and init["currency"] == "NGN"
    assert init["plan"] == "PLN_2500000_NGN"
    assert init["callback_url"] == "http://testserver-web/billing"
    assert init["metadata"]["organization_id"] == acme["current_organization_id"]
    # Changes work again, and a receipt was sent.
    assert api.post("/api/workspaces", json={"name": "Client"}, headers=h(acme)).status_code == 201
    assert any(m.template == "payment_receipt" and m.to == "owner@acme.ng" for m in outbox)
    # Confirming twice does not add another month.
    again = api.post("/api/billing/confirm", json={"reference": ref}, headers=h(acme)).json()
    assert again["access"]["current_period_end"] == body["access"]["current_period_end"]
    history = api.get("/api/billing/payments").json()
    assert [(p["reference"], p["status"]) for p in history] == [(ref, "success")]


def test_paystack_plan_is_created_once_per_price(api, db, fake, acme):
    for _ in range(2):
        r = api.post("/api/billing/checkout", json={"plan": "starter"}, headers=h(acme))
        assert r.status_code == 200
    assert fake.paths("POST").count("/plan") == 1
    row = db.scalar(
        select(PaystackPlan).where(PaystackPlan.key == f"starter:monthly:NGN:1500000@{tag(KEY)}")
    )
    assert row is not None and row.plan_code == "PLN_1500000_NGN"


def tag(key: str) -> str:
    mode = "live" if key.startswith("sk_live_") else "test"
    return f"{mode}-{hashlib.sha256(key.encode()).hexdigest()[:12]}"


def checkout_plan(api, acme) -> str:
    r = api.post("/api/billing/checkout", json={"plan": "starter"}, headers=h(acme))
    assert r.status_code == 200, r.text
    return r.json()["reference"]


def test_plans_saved_before_key_tagging_are_reused(api, db, fake, acme):
    # A plan saved by the earlier version (no key tag) that Paystack still knows.
    old = {"plan_code": "PLN_old", "amount": 1500000, "currency": "NGN", "interval": "monthly"}
    fake.plans[KEY] = {"PLN_old": old}
    set_tenant_context(db, uuid.UUID(acme["current_organization_id"]), None)
    db.add(PaystackPlan(key="starter:monthly:NGN:1500000", plan_code="PLN_old", amount=1500000))
    db.commit()
    checkout_plan(api, acme)
    assert fake.paths("POST").count("/plan") == 0
    init = [b for m, p, b in fake.calls if p == "/transaction/initialize"][-1]
    assert init["plan"] == "PLN_old"


def test_a_new_paystack_business_gets_its_own_plans(api, db, fake, acme, monkeypatch):
    checkout_plan(api, acme)
    new_key = "sk_test_second_business_key"
    fake.key = new_key
    monkeypatch.setattr(get_settings(), "paystack_secret_key", new_key)
    checkout_plan(api, acme)
    checkout_plan(api, acme)
    assert fake.paths("POST").count("/plan") == 2  # one per business, never repeated
    init = [b for m, p, b in fake.calls if p == "/transaction/initialize"][-1]
    assert init["plan"] in fake.plans[new_key]
    # Going back to the first key uses its saved plan again.
    fake.key = KEY
    monkeypatch.setattr(get_settings(), "paystack_secret_key", KEY)
    checkout_plan(api, acme)
    assert fake.paths("POST").count("/plan") == 2
    init = [b for m, p, b in fake.calls if p == "/transaction/initialize"][-1]
    assert init["plan"] == "PLN_1500000_NGN"


def test_a_paystack_outage_does_not_create_duplicate_plans(api, db, fake, acme, monkeypatch):
    checkout_plan(api, acme)
    monkeypatch.setattr(get_settings(), "paystack_secret_key", "sk_live_real_key")
    fake.key = "sk_live_real_key"
    fake.plan_lookup_status = 500
    r = api.post("/api/billing/checkout", json={"plan": "starter"}, headers=h(acme))
    assert r.status_code == 502
    assert fake.paths("POST").count("/plan") == 1


def test_payment_with_wrong_amount_does_not_unlock(api, db, fake, acme):
    r = api.post("/api/billing/checkout", json={"plan": "business"}, headers=h(acme))
    ref = r.json()["reference"]
    fake.verify[ref] = {"status": "success", "amount": 100, "currency": "NGN"}
    r = api.post("/api/billing/confirm", json={"reference": ref}, headers=h(acme))
    assert r.status_code == 409
    assert sub_of(db, acme["current_organization_id"]).status == "trialing"


def test_abandoned_payment_changes_nothing(api, db, fake, acme):
    ref = api.post("/api/billing/checkout", json={"plan": "starter"}, headers=h(acme)).json()[
        "reference"
    ]
    r = api.post("/api/billing/confirm", json={"reference": ref}, headers=h(acme))
    assert r.json()["status"] == "abandoned"
    assert r.json()["access"]["status"] == "trialing"


def test_dollars_only_when_turned_on(api, fake, acme, monkeypatch):
    r = api.post(
        "/api/billing/checkout", json={"plan": "starter", "currency": "USD"}, headers=h(acme)
    )
    assert r.status_code == 400
    monkeypatch.setattr(get_settings(), "paystack_usd_enabled", True)
    r = api.post(
        "/api/billing/checkout", json={"plan": "starter", "currency": "USD"}, headers=h(acme)
    )
    assert r.status_code == 200
    init = [b for m, p, b in fake.calls if p == "/transaction/initialize"][-1]
    assert init["amount"] == 1500 and init["currency"] == "USD"


def test_only_owners_can_pay(api, db, fake, acme):
    from app.modules.identity.models import User
    from app.modules.organizations.service import add_member

    org_id = uuid.UUID(acme["current_organization_id"])
    register(api, "ada@acme.ng", "Admin Own Org")
    set_tenant_context(db, org_id, None)
    owner = db.scalar(select(User).where(User.email == "owner@acme.ng"))
    person = db.scalar(select(User).where(User.email == "ada@acme.ng"))
    add_member(db, organization_id=org_id, actor=owner, user=person, role_key="admin")
    db.flush()
    s = login(api, "ada@acme.ng")
    r = api.post(
        "/api/auth/switch-organization", json={"organization_id": str(org_id)}, headers=h(s)
    )
    assert r.status_code == 200, r.text
    s = r.json()
    assert api.get("/api/billing/overview").json()["can_manage"] is False
    assert (
        api.post("/api/billing/checkout", json={"plan": "starter"}, headers=h(s)).status_code == 403
    )
    assert api.get("/api/billing/payments").status_code == 403


def test_cancel_keeps_access_until_the_paid_period_ends(api, db, fake, acme):
    paid_checkout(api, db, fake, acme)
    sub = sub_of(db, acme["current_organization_id"])
    sub.provider_subscription_code, sub.provider_email_token = "SUB_1", "tok_1"
    db.flush()
    r = api.post("/api/billing/cancel", headers=h(acme))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled" and r.json()["state"] == "full"
    assert ("POST", "/subscription/disable", {"code": "SUB_1", "token": "tok_1"}) in fake.calls
    link = api.post("/api/billing/card-link", headers=h(acme)).json()["link"]
    assert link == "https://paystack.com/manage/fake"


def test_cancel_finds_the_subscription_when_paystack_sent_it_too_early(api, db, fake, acme):
    """Paystack sends the payment and the new subscription at the same moment. When the
    subscription arrives first it cannot be matched, so Cancel asks Paystack for it."""
    early = {
        "event": "subscription.create",
        "data": {
            "subscription_code": "SUB_new",
            "email_token": "tok_new",
            "plan": {"plan_code": "PLN_1500000_NGN"},
            "customer": {"customer_code": "CUS_acme"},
        },
    }
    assert webhook(api, early).status_code == 200  # no organisation knows CUS_acme yet
    paid_checkout(api, db, fake, acme, plan="starter")
    sub = sub_of(db, acme["current_organization_id"])
    assert sub.provider_subscription_code is None
    fake.subscriptions = [
        {  # someone's other plan on the same Paystack customer: not ours
            "subscription_code": "SUB_other",
            "email_token": "tok_other",
            "status": "active",
            "plan": {"plan_code": "PLN_999_NGN"},
            "createdAt": "2026-12-16T18:30:00Z",
        },
        {
            "subscription_code": "SUB_old",
            "email_token": "tok_old",
            "status": "cancelled",
            "plan": {"plan_code": "PLN_1500000_NGN"},
            "createdAt": "2026-11-01T10:00:00Z",
        },
        {
            "subscription_code": "SUB_new",
            "email_token": "tok_new",
            "status": "active",
            "plan": {"plan_code": "PLN_1500000_NGN"},
            "createdAt": "2026-12-16T18:18:14Z",
        },
    ]
    r = api.post("/api/billing/cancel", headers=h(acme))
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    assert ("POST", "/subscription/disable", {"code": "SUB_new", "token": "tok_new"}) in fake.calls
    assert sub_of(db, acme["current_organization_id"]).provider_subscription_code == "SUB_new"


def test_cancel_says_so_when_paystack_has_no_live_subscription(api, db, fake, acme):
    paid_checkout(api, db, fake, acme, plan="starter")
    r = api.post("/api/billing/cancel", headers=h(acme))
    assert r.status_code == 400
    assert "/subscription/disable" not in fake.paths("POST")
    assert sub_of(db, acme["current_organization_id"]).status == "active"


# --- Paystack webhooks -------------------------------------------------------------------------


def test_webhook_needs_a_valid_signature(api, fake, acme):
    body = {"event": "charge.success", "data": {"reference": "x"}}
    assert webhook(api, body, key="sk_test_wrong").status_code == 401
    r = api.post("/api/billing/paystack/webhook", json=body)
    assert r.status_code == 401


def test_renewal_charge_extends_the_plan(api, db, fake, acme, outbox):
    paid_checkout(api, db, fake, acme, plan="starter")
    before = sub_of(db, acme["current_organization_id"]).current_period_end
    body = {
        "event": "charge.success",
        "data": {
            "reference": "renewal-1",
            "amount": 1_500_000,
            "currency": "NGN",
            "paid_at": (NOW + timedelta(days=30)).isoformat(),
            "customer": {"customer_code": "CUS_acme", "email": "owner@acme.ng"},
        },
    }
    assert webhook(api, body).status_code == 200
    after = sub_of(db, acme["current_organization_id"]).current_period_end
    assert timedelta(days=27) < after - before < timedelta(days=32)
    # The same event again (Paystack retries) changes nothing.
    assert webhook(api, body).status_code == 200
    assert sub_of(db, acme["current_organization_id"]).current_period_end == after
    assert sum(m.template == "payment_receipt" for m in outbox) == 2


def test_renewal_with_too_little_money_is_ignored(api, db, fake, acme):
    paid_checkout(api, db, fake, acme, plan="business")
    before = sub_of(db, acme["current_organization_id"]).current_period_end
    body = {
        "event": "charge.success",
        "data": {
            "reference": "cheap",
            "amount": 100,
            "currency": "NGN",
            "customer": {"customer_code": "CUS_acme"},
        },
    }
    assert webhook(api, body).status_code == 200
    assert sub_of(db, acme["current_organization_id"]).current_period_end == before


def test_failed_renewal_gives_three_days_then_view_only(api, db, fake, acme, outbox):
    paid_checkout(api, db, fake, acme)
    body = {
        "event": "invoice.payment_failed",
        "data": {"customer": {"customer_code": "CUS_acme", "email": "owner@acme.ng"}},
    }
    assert webhook(api, body).status_code == 200
    sub = sub_of(db, acme["current_organization_id"])
    assert sub.status == "past_due"
    assert timedelta(days=2) < sub.grace_ends_at - NOW < timedelta(days=4)
    assert api.get("/api/billing/overview").json()["access"]["state"] == "full"
    assert any(m.template == "payment_failed" for m in outbox)
    sub = sub_of(db, acme["current_organization_id"])
    sub.grace_ends_at = NOW - timedelta(minutes=1)
    db.flush()
    assert api.get("/api/billing/overview").json()["access"]["state"] == "read_only"


def test_new_paystack_subscription_stops_the_old_one(api, db, fake, acme):
    paid_checkout(api, db, fake, acme)
    first = {
        "event": "subscription.create",
        "data": {
            "subscription_code": "SUB_old",
            "email_token": "tok_old",
            "plan": {"plan_code": "PLN_a"},
            "customer": {"customer_code": "CUS_acme"},
            "metadata": {"organization_id": acme["current_organization_id"]},
        },
    }
    assert webhook(api, first).status_code == 200
    second = {
        "event": "subscription.create",
        "data": {
            "subscription_code": "SUB_new",
            "email_token": "tok_new",
            "plan": {"plan_code": "PLN_b"},
            "customer": {"customer_code": "CUS_acme"},
        },
    }
    assert webhook(api, second).status_code == 200
    assert ("POST", "/subscription/disable", {"code": "SUB_old", "token": "tok_old"}) in fake.calls
    sub = sub_of(db, acme["current_organization_id"])
    assert (sub.provider_subscription_code, sub.provider_plan_code) == ("SUB_new", "PLN_b")
    # Paystack saying the old one stopped does not cancel the new one.
    stop_old = {
        "event": "subscription.disable",
        "data": {"subscription_code": "SUB_old", "customer": {"customer_code": "CUS_acme"}},
    }
    assert webhook(api, stop_old).status_code == 200
    assert sub_of(db, acme["current_organization_id"]).status == "active"
    stop_new = {"event": "subscription.disable", "data": {"subscription_code": "SUB_new"}}
    assert webhook(api, stop_new).status_code == 200
    assert sub_of(db, acme["current_organization_id"]).status == "cancelled"


def test_webhook_for_unknown_customer_is_ignored(api, fake, acme):
    body = {
        "event": "charge.success",
        "data": {"reference": "r", "customer": {"customer_code": "CUS_nobody"}},
    }
    assert webhook(api, body).status_code == 200


# --- User limits -------------------------------------------------------------------------------


def test_plan_user_limit_blocks_extra_invitations(api, db, fake):
    from tests.test_team_api import invite
    from tests.test_team_api import register as register_confirmed

    boss = register_confirmed(api, "boss@limit.ng", "Limit Co")
    paid_checkout(api, db, fake, boss, plan="starter")  # 3 people
    assert invite(api, boss, "one@limit.ng").status_code == 201
    assert invite(api, boss, "two@limit.ng").status_code == 201
    r = invite(api, boss, "three@limit.ng")
    assert r.status_code == 402
    assert "3 people" in r.json()["detail"]
    # Re-sending an invitation to someone already invited is fine.
    assert invite(api, boss, "two@limit.ng").status_code == 201


def test_cannot_choose_a_plan_smaller_than_the_team(api, db, fake, acme):
    from app.modules.identity.models import User
    from app.modules.organizations.service import add_member

    org_id = uuid.UUID(acme["current_organization_id"])
    owner = db.scalar(select(User).where(User.email == "owner@acme.ng"))
    for i in range(3):
        register(api, f"p{i}@acme.ng", f"Own Org {i}")
        person = db.scalar(select(User).where(User.email == f"p{i}@acme.ng"))
        set_tenant_context(db, org_id, None)
        add_member(db, organization_id=org_id, actor=owner, user=person, role_key="member")
    db.flush()
    login(api, "owner@acme.ng")
    s = login(api, "owner@acme.ng")
    r = api.post("/api/billing/checkout", json={"plan": "starter"}, headers=h(s))
    assert r.status_code == 400
    assert "4 active" in r.json()["detail"]


# --- Privacy between organisations ---------------------------------------------------------------


def test_organisations_never_see_each_others_billing(api, db, fake, acme):
    paid_checkout(api, db, fake, acme)
    kemi = register(api, "kemi@kemico.ng", "Kemi Co", kind="business")
    set_tenant_context(db, uuid.UUID(kemi["current_organization_id"]), None)
    assert db.scalars(select(Payment)).all() == []
    subs = db.scalars(select(Subscription)).all()
    assert [str(s.organization_id) for s in subs] == [kemi["current_organization_id"]]
    assert api.get("/api/billing/payments").json() == []


# --- Platform admin ------------------------------------------------------------------------------


@pytest.fixture
def staff(api, db, acme):
    register(api, "staff@workfluxhq.ng", "Workflux Staff Org", kind="business")
    make_admin(db, "staff@workfluxhq.ng")
    return login(api, "staff@workfluxhq.ng")


def test_admin_sees_every_organisation_and_when_its_trial_ends(api, db, staff, acme):
    page = api.get("/api/admin/billing").json()
    row = next(r for r in page["items"] if r["name"] == "Acme Agency")
    assert row["owner_email"] == "owner@acme.ng"
    assert row["status"] == "trialing" and row["days_left"] == 14
    assert row["active_members"] == 1
    assert page["total"] >= 2
    found = api.get("/api/admin/billing", params={"search": "owner@acme"}).json()
    assert [r["name"] for r in found["items"]] == ["Acme Agency"]


def test_admin_extends_a_trial_and_it_is_logged(api, db, staff, acme):
    from app.modules.audit.models import AuditEvent

    org_id = acme["current_organization_id"]
    end_trial(db, org_id)
    r = api.post(
        f"/api/admin/billing/{org_id}",
        json={"action": "extend_trial", "days": 10},
        headers=h(staff),
    )
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "full" and r.json()["days_left"] == 10
    r = api.post(
        f"/api/admin/billing/{org_id}", json={"action": "extend_trial", "days": 5}, headers=h(staff)
    )
    assert r.json()["days_left"] == 15  # added on top of the remaining days
    set_tenant_context(db, uuid.UUID(org_id), None)
    events = db.scalars(
        select(AuditEvent.action).where(AuditEvent.action.like("platform.billing%"))
    ).all()
    assert events.count("platform.billing_extend_trial") == 2


def test_admin_gives_and_ends_free_access(api, db, staff, acme):
    org_id = acme["current_organization_id"]
    r = api.post(
        f"/api/admin/billing/{org_id}",
        json={"action": "make_free", "reason": "Friend of the business"},
        headers=h(staff),
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "free" and r.json()["free_reason"] == "Friend of the business"
    end_trial(db, org_id)  # an old trial date no longer matters
    assert api.get("/api/admin/billing").status_code == 200
    r = api.post(f"/api/admin/billing/{org_id}", json={"action": "end_free"}, headers=h(staff))
    assert r.json()["status"] == "trialing" and r.json()["days_left"] == 14
    bad = api.post(
        f"/api/admin/billing/{org_id}", json={"action": "extend_trial"}, headers=h(staff)
    )
    assert bad.status_code == 422


def test_admin_cannot_make_a_paying_customer_free(api, db, fake, staff, acme):
    login(api, "owner@acme.ng")
    s = login(api, "owner@acme.ng")
    paid_checkout(api, db, fake, s)
    staff = login(api, "staff@workfluxhq.ng")
    org_id = acme["current_organization_id"]
    r = api.post(
        f"/api/admin/billing/{org_id}",
        json={"action": "make_free", "reason": "test it"},
        headers=h(staff),
    )
    assert r.status_code == 400
    r = api.post(
        f"/api/admin/billing/{org_id}", json={"action": "extend_trial", "days": 3}, headers=h(staff)
    )
    assert r.status_code == 400


def test_billing_admin_is_hidden_from_customers_and_support_staff_cannot_change_it(api, db, acme):
    login(api, "owner@acme.ng")
    assert api.get("/api/admin/billing").status_code == 404
    register(api, "helper@workfluxhq.ng", "Helper Org", kind="business")
    make_admin(db, "helper@workfluxhq.ng", role="support")
    helper = login(api, "helper@workfluxhq.ng")
    assert api.get("/api/admin/billing").status_code == 200
    org_id = acme["current_organization_id"]
    r = api.post(
        f"/api/admin/billing/{org_id}",
        json={"action": "extend_trial", "days": 3},
        headers=h(helper),
    )
    assert r.status_code == 403
