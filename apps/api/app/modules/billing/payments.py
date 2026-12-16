"""Paying for Marketing HQ with Paystack: checkout, confirming payments, renewals, failed
renewals and cancelling. Callers own the transaction; emails are returned to be delivered
after the commit."""

import calendar
import logging
import secrets
import uuid
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.deps import TenantContext
from app.core.tenancy import set_platform_admin_context, set_tenant_context
from app.modules.audit.service import record_event
from app.modules.billing import paystack
from app.modules.billing.models import Payment, PaystackPlan, Subscription
from app.modules.billing.plans import CURRENCIES, GRACE_DAYS, INTERVALS, PLANS
from app.modules.billing.service import (
    PAID_STATUSES,
    BillingConflict,
    BillingError,
    BillingNotFound,
    active_members,
    get_subscription,
    now,
)
from app.modules.email import templates
from app.modules.email.service import EmailMessage, queue_email
from app.modules.organizations.models import Organization

log = logging.getLogger(__name__)

PAYSTACK_INTERVAL = {"monthly": "monthly", "yearly": "annually"}
REFERENCE_PREFIX = "mhq-"


def add_months(start: datetime, months: int) -> datetime:
    month = start.month - 1 + months
    year = start.year + month // 12
    month = month % 12 + 1
    day = min(start.day, calendar.monthrange(year, month)[1])
    return start.replace(year=year, month=month, day=day)


def period_end(start: datetime, interval: str) -> datetime:
    return add_months(start, 12 if interval == "yearly" else 1)


def money(amount: int, currency: str) -> str:
    symbol = "₦" if currency == "NGN" else "$"
    return f"{symbol}{amount / 100:,.0f}"


def allowed_currencies() -> list[str]:
    return [c for c in CURRENCIES if c == "NGN" or get_settings().paystack_usd_enabled]


def plans_for_display() -> list[dict]:
    return [
        {"key": key, "name": p["name"], "max_users": p["max_users"], "prices": p["prices"]}
        for key, p in PLANS.items()
    ]


def _plan_key(plan: str, interval: str, currency: str, amount: int) -> str:
    """Saved plans are filed per price and per Paystack key (see paystack.account_tag)."""
    return f"{plan}:{interval}:{currency}:{amount}@{paystack.account_tag()}"


def _reusable(found: dict | None, amount: int, currency: str, interval: str) -> bool:
    return bool(
        found
        and int(found.get("amount") or 0) == amount
        and str(found.get("currency") or "").upper() == currency
        and found.get("interval") == PAYSTACK_INTERVAL[interval]
    )


def plan_code(db: Session, plan: str, interval: str, currency: str) -> tuple[str, int]:
    """Find (or create once at Paystack) the Paystack plan for this price and key."""
    amount = PLANS[plan]["prices"][currency][interval]
    base = f"{plan}:{interval}:{currency}:{amount}"
    key = _plan_key(plan, interval, currency, amount)
    row = db.scalar(select(PaystackPlan).where(PaystackPlan.key == key))
    if row is not None:
        return row.plan_code, amount
    # Plans saved earlier (before keys were tagged, or under an older key of the same
    # business) are reused when Paystack still knows them under the current key.
    older = db.scalars(
        select(PaystackPlan)
        .where(
            (PaystackPlan.key == base) | PaystackPlan.key.startswith(f"{base}@", autoescape=True)
        )
        .order_by(PaystackPlan.created_at.desc())
    ).all()
    code = next(
        (
            old.plan_code
            for old in older
            if _reusable(paystack.fetch_plan(old.plan_code), amount, currency, interval)
        ),
        None,
    )
    if code is None:
        name = f"Marketing HQ {PLANS[plan]['name']} ({interval}, {currency})"
        code = paystack.create_plan(name, PAYSTACK_INTERVAL[interval], amount, currency)
    db.add(PaystackPlan(key=key, plan_code=code, amount=amount))
    db.flush()
    return code, amount


def callback_url() -> str:
    return f"{get_settings().app_base_url.rstrip('/')}/billing"


# --- Checkout ------------------------------------------------------------------------------


def start_checkout(
    db: Session, tenant: TenantContext, *, plan: str, interval: str, currency: str, ip: str | None
) -> dict:
    if plan not in PLANS or interval not in INTERVALS or currency not in CURRENCIES:
        raise BillingError("Choose a valid plan, billing period and currency.")
    if currency not in allowed_currencies():
        raise BillingError("Paying in US dollars is not available yet. Please pay in naira.")
    org_id = tenant.organization.id
    limit = PLANS[plan]["max_users"]
    people = active_members(db, org_id)
    if limit is not None and people > limit:
        raise BillingError(
            f"The {PLANS[plan]['name']} plan allows {limit} people and you have {people} "
            "active. Turn some off on the Team page first, or choose a bigger plan."
        )
    sub = get_subscription(db, org_id)
    if sub.status == "free":
        raise BillingError("Your organisation has free access, so there is nothing to pay.")
    if (
        sub.status == "active"
        and not sub.cancel_at_period_end
        and (sub.plan, sub.interval, sub.currency) == (plan, interval, currency)
    ):
        raise BillingConflict("You are already on this plan.")
    code, amount = plan_code(db, plan, interval, currency)
    reference = REFERENCE_PREFIX + secrets.token_hex(10)
    db.add(
        Payment(
            organization_id=org_id,
            reference=reference,
            plan=plan,
            interval=interval,
            currency=currency,
            amount=amount,
            status="pending",
            created_by_user_id=tenant.user.id,
        )
    )
    db.flush()
    data = paystack.initialize(
        email=tenant.user.email,
        amount=amount,
        currency=currency,
        plan_code=code,
        reference=reference,
        callback_url=callback_url(),
        metadata={
            "organization_id": str(org_id),
            "plan": plan,
            "interval": interval,
            "currency": currency,
        },
    )
    record_event(
        db,
        action="billing.checkout_started",
        organization_id=org_id,
        actor_user_id=tenant.user.id,
        target_type="payment",
        target_id=reference,
        details={"plan": plan, "interval": interval, "currency": currency},
        ip_address=ip,
    )
    return {"authorization_url": data["authorization_url"], "reference": reference}


def _apply_payment(
    payment: Payment, sub: Subscription, paid_at: datetime | None, customer_code: str | None
) -> bool:
    """Mark a successful payment and extend access. Safe to call more than once."""
    if payment.applied:
        return False
    when = paid_at or now()
    same_plan = (sub.plan, sub.interval, sub.currency) == (
        payment.plan,
        payment.interval,
        payment.currency,
    )
    current_end = sub.current_period_end if sub.status in PAID_STATUSES and same_plan else None
    start = current_end if current_end and current_end > when else when
    sub.status = "active"
    sub.plan = payment.plan
    sub.interval = payment.interval
    sub.currency = payment.currency
    sub.current_period_end = period_end(start, payment.interval)
    sub.grace_ends_at = None
    sub.cancel_at_period_end = False
    sub.free_reason = ""
    if customer_code:
        sub.provider_customer_code = customer_code
    payment.status = "success"
    payment.paid_at = when
    payment.applied = True
    return True


def _receipt(
    db: Session, sub: Subscription, payment: Payment, email: str | None
) -> list[EmailMessage]:
    org = db.get(Organization, sub.organization_id)
    if not email or org is None:
        return []
    msg = templates.payment_receipt(
        email,
        org=org.name,
        plan=PLANS[payment.plan]["name"],
        interval=payment.interval,
        amount=money(payment.amount, payment.currency),
        paid_on=payment.paid_at,
        access_until=sub.current_period_end,
        reference=payment.reference,
        link=callback_url(),
    )
    return [queue_email(db, msg)]


def _parse_time(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def confirm(db: Session, tenant: TenantContext, reference: str) -> tuple[dict, list]:
    """When someone comes back from Paystack: ask Paystack before unlocking anything."""
    org_id = tenant.organization.id
    payment = db.scalar(
        select(Payment).where(Payment.reference == reference, Payment.organization_id == org_id)
    )
    if payment is None:
        raise BillingNotFound("That payment was not found.")
    if payment.applied:
        return {"status": "success"}, []
    data = paystack.verify(reference)
    state = data.get("status") or "pending"
    if state != "success":
        if state in ("failed", "abandoned", "reversed"):
            payment.status = "failed"
        return {"status": state}, []
    paid = int(data.get("amount") or 0)
    if paid < payment.amount or (data.get("currency") or "").upper() != payment.currency:
        log.error("Paystack amount or currency did not match for payment %s", reference)
        raise BillingConflict("The payment amount did not match. Please contact support.")
    sub = get_subscription(db, org_id)
    customer = data.get("customer") or {}
    emails: list = []
    if _apply_payment(
        payment, sub, _parse_time(data.get("paid_at")), customer.get("customer_code")
    ):
        record_event(
            db,
            action="billing.payment_confirmed",
            organization_id=org_id,
            actor_user_id=tenant.user.id,
            target_type="payment",
            target_id=reference,
            details={"plan": payment.plan, "amount": payment.amount, "currency": payment.currency},
        )
        emails = _receipt(db, sub, payment, customer.get("email") or tenant.user.email)
    return {"status": "success"}, emails


# --- Webhook -------------------------------------------------------------------------------


def _find_subscription(db: Session, data: dict) -> Subscription | None:
    """Which organisation an event is about. Works across organisations, so it looks in
    platform-admin mode, then switches to that organisation for every change."""
    org_id = None
    metadata = data.get("metadata")
    if isinstance(metadata, dict) and metadata.get("organization_id"):
        try:
            org_id = uuid.UUID(str(metadata["organization_id"]))
        except ValueError:
            org_id = None
    set_platform_admin_context(db, None)
    sub = None
    if org_id is not None:
        sub = db.scalar(select(Subscription).where(Subscription.organization_id == org_id))
    nested = data.get("subscription")
    sub_code = data.get("subscription_code") or (
        nested.get("subscription_code") if isinstance(nested, dict) else None
    )
    if sub is None and sub_code:
        sub = db.scalar(
            select(Subscription).where(Subscription.provider_subscription_code == sub_code)
        )
    customer = data.get("customer")
    customer_code = customer.get("customer_code") if isinstance(customer, dict) else None
    if sub is None and customer_code:
        sub = db.scalar(
            select(Subscription).where(Subscription.provider_customer_code == customer_code)
        )
    if sub is None:
        set_tenant_context(db, None, None)
        return None
    set_tenant_context(db, sub.organization_id, None)
    return sub


def handle_event(db: Session, event: dict) -> tuple[str, list]:
    """Process one Paystack webhook event (signature already checked).
    Returns a short note for the logs and emails to deliver after the commit."""
    kind = event.get("event") or ""
    data = event.get("data") if isinstance(event.get("data"), dict) else {}
    sub = _find_subscription(db, data)
    if sub is None:
        return f"ignored {kind}: no matching organisation", []
    customer = data.get("customer") if isinstance(data.get("customer"), dict) else {}

    if kind == "charge.success":
        reference = str(data.get("reference") or "")
        if not reference:
            return "ignored charge.success: no reference", []
        payment = db.scalar(select(Payment).where(Payment.reference == reference))
        if payment is None:
            # A renewal: Paystack charged the saved card. Record it with the current plan.
            if not sub.plan or sub.status == "free":
                return "ignored charge.success: no plan", []
            payment = Payment(
                organization_id=sub.organization_id,
                reference=reference[:100],
                plan=sub.plan,
                interval=sub.interval,
                currency=str(data.get("currency") or sub.currency).upper()[:3],
                amount=int(data.get("amount") or 0),
                status="pending",
            )
            db.add(payment)
            db.flush()
            expected = PLANS[sub.plan]["prices"][sub.currency][sub.interval]
            if payment.currency != sub.currency or payment.amount < expected:
                return "ignored charge.success: amount or currency too low", []
        elif payment.organization_id != sub.organization_id:
            return "ignored charge.success: organisation mismatch", []
        elif (
            int(data.get("amount") or 0) < payment.amount
            or str(data.get("currency") or "").upper() != payment.currency
        ):
            return "ignored charge.success: amount or currency too low", []
        if _apply_payment(
            payment, sub, _parse_time(data.get("paid_at")), customer.get("customer_code")
        ):
            record_event(
                db,
                action="billing.payment_received",
                organization_id=sub.organization_id,
                actor_user_id=None,
                target_type="payment",
                target_id=payment.reference,
                details={"amount": payment.amount, "currency": payment.currency},
            )
            return "payment applied", _receipt(db, sub, payment, customer.get("email"))
        return "payment already applied", []

    if kind == "subscription.create":
        code = data.get("subscription_code")
        token = data.get("email_token")
        old_code, old_token = sub.provider_subscription_code, sub.provider_email_token
        if old_code and old_code != code and old_token:
            # They changed plans: stop the old one so they are not charged twice.
            try:
                paystack.disable_subscription(old_code, old_token)
            except BillingError:
                log.exception("Could not stop the previous Paystack subscription")
        sub.provider_subscription_code = code
        sub.provider_email_token = token
        plan = data.get("plan") if isinstance(data.get("plan"), dict) else {}
        sub.provider_plan_code = plan.get("plan_code")
        if customer.get("customer_code"):
            sub.provider_customer_code = customer["customer_code"]
        next_payment = _parse_time(data.get("next_payment_date"))
        if next_payment and sub.status == "active":
            sub.current_period_end = next_payment
        return "subscription saved", []

    if kind == "invoice.payment_failed":
        emails: list = []
        if sub.status in ("active", "past_due"):
            sub.status = "past_due"
            if not sub.grace_ends_at:
                sub.grace_ends_at = now() + timedelta(days=GRACE_DAYS)
            record_event(
                db,
                action="billing.payment_failed",
                organization_id=sub.organization_id,
                actor_user_id=None,
                target_type="subscription",
                target_id=str(sub.id),
                details={},
            )
            org = db.get(Organization, sub.organization_id)
            if customer.get("email") and org is not None:
                msg = templates.payment_failed(
                    customer["email"],
                    org=org.name,
                    usable_until=sub.grace_ends_at,
                    link=callback_url(),
                )
                emails.append(queue_email(db, msg))
        return "payment failure recorded", emails

    if kind in ("subscription.not_renew", "subscription.disable"):
        code = data.get("subscription_code")
        if code and sub.provider_subscription_code and code != sub.provider_subscription_code:
            return "ignored: an older subscription", []
        if sub.status in ("active", "past_due"):
            sub.cancel_at_period_end = True
            if kind == "subscription.disable":
                sub.status = "cancelled"
        return "cancellation recorded", []

    return f"ignored {kind}", []


# --- Cancel and card -----------------------------------------------------------------------


LIVE_PAYSTACK_STATES = ("active", "non-renewing", "attention")


def _link_subscription(db: Session, sub: Subscription) -> bool:
    """Make sure we know the Paystack subscription behind a paid plan.

    Paystack sends the payment and the new subscription at the same moment. If the
    subscription arrives first, we cannot tell yet whose it is, so ask Paystack directly."""
    if sub.provider_subscription_code and sub.provider_email_token:
        return True
    if not sub.provider_customer_code or not sub.plan:
        return False
    customer = paystack.fetch_customer(sub.provider_customer_code)
    if not customer.get("id"):
        return False
    wanted = {sub.provider_plan_code} if sub.provider_plan_code else set()
    amount = PLANS[sub.plan]["prices"][sub.currency][sub.interval]
    row = db.scalar(
        select(PaystackPlan).where(
            PaystackPlan.key == _plan_key(sub.plan, sub.interval, sub.currency, amount)
        )
    )
    if row is not None:
        wanted.add(row.plan_code)
    found = [
        s
        for s in paystack.list_subscriptions(customer["id"])
        if s.get("status") in LIVE_PAYSTACK_STATES
        and s.get("subscription_code")
        and s.get("email_token")
        and (s.get("plan") or {}).get("plan_code") in wanted
    ]
    if not found:
        return False
    newest = max(found, key=lambda s: str(s.get("createdAt") or s.get("created_at") or ""))
    sub.provider_subscription_code = newest["subscription_code"]
    sub.provider_email_token = newest["email_token"]
    sub.provider_plan_code = (newest.get("plan") or {}).get("plan_code")
    return True


def cancel(db: Session, tenant: TenantContext, ip: str | None) -> Subscription:
    sub = get_subscription(db, tenant.organization.id)
    if sub.status not in ("active", "past_due") or not _link_subscription(db, sub):
        raise BillingError("There is no active paid plan to cancel.")
    paystack.disable_subscription(sub.provider_subscription_code, sub.provider_email_token)
    sub.cancel_at_period_end = True
    sub.status = "cancelled"
    record_event(
        db,
        action="billing.cancelled",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="subscription",
        target_id=str(sub.id),
        details={"access_until": str(sub.current_period_end)},
        ip_address=ip,
    )
    return sub


def card_link(db: Session, tenant: TenantContext) -> str:
    sub = get_subscription(db, tenant.organization.id)
    if not _link_subscription(db, sub):
        raise BillingError("There is no saved card yet.")
    return paystack.manage_link(sub.provider_subscription_code)


def recent_payments(db: Session, organization_id: uuid.UUID, limit: int = 24) -> list[Payment]:
    return list(
        db.scalars(
            select(Payment)
            .where(Payment.organization_id == organization_id, Payment.status != "pending")
            .order_by(Payment.created_at.desc())
            .limit(limit)
        )
    )
