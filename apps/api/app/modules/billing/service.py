"""Subscription rules: free trial, paid plans, grace period, view-only, and user limits.

Callers own the transaction (commit/rollback). Functions run under whichever RLS context the
caller set: the organisation's own (customer requests, jobs) or platform admin (admin area).
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.modules.billing.models import Subscription
from app.modules.billing.plans import PLANS, TRIAL_DAYS
from app.modules.organizations.models import Membership

READ_ONLY_MESSAGE = (
    "Your Marketing HQ plan is not active, so this account is view-only. "
    "The owner can choose a plan on the Billing page to unlock it."
)
PAID_STATUSES = ("active", "past_due", "cancelled")


class BillingError(ValueError):
    status_code = 400


class BillingNotFound(BillingError):
    status_code = 404


class BillingConflict(BillingError):
    status_code = 409


class UserLimitReached(BillingError):
    status_code = 402


def now() -> datetime:
    return datetime.now(UTC)


def start_subscription(db: Session, organization_id: uuid.UUID) -> Subscription:
    """Every new organisation starts with a 14-day free trial."""
    sub = Subscription(
        organization_id=organization_id,
        status="trialing",
        trial_ends_at=now() + timedelta(days=TRIAL_DAYS),
    )
    db.add(sub)
    db.flush()
    return sub


def get_subscription(db: Session, organization_id: uuid.UUID) -> Subscription:
    """The organisation's subscription, created (as a fresh trial) if it is missing."""
    sub = db.scalar(select(Subscription).where(Subscription.organization_id == organization_id))
    if sub is not None:
        return sub
    try:
        with db.begin_nested():
            return start_subscription(db, organization_id)
    except IntegrityError:  # created at the same moment by another request
        sub = db.scalar(select(Subscription).where(Subscription.organization_id == organization_id))
        if sub is None:
            raise
        return sub


def _days_until(end: datetime, at: datetime) -> int:
    left = end - at
    if left.total_seconds() <= 0:
        return 0
    return left.days + (1 if left.seconds or left.microseconds else 0)


def access(sub: Subscription | None, at: datetime | None = None) -> dict:
    """Whether the organisation has full access or is view-only right now, and why."""
    at = at or now()
    if sub is None:
        # No record yet (should not happen after the migration): never lock anyone out.
        return {
            "state": "full",
            "status": "trialing",
            "plan": None,
            "plan_name": "Free trial",
            "max_users": None,
            "interval": "monthly",
            "currency": "NGN",
            "trial_ends_at": None,
            "current_period_end": None,
            "grace_ends_at": None,
            "days_left": None,
            "cancel_at_period_end": False,
            "free_reason": "",
        }
    status = sub.status
    full = False
    days_left = None
    if status == "free":
        full = True
    elif status == "trialing":
        full = bool(sub.trial_ends_at and at < sub.trial_ends_at)
        if sub.trial_ends_at:
            days_left = _days_until(sub.trial_ends_at, at)
    elif status in ("active", "cancelled"):
        # One spare day for active plans, so a renewal charge has time to arrive.
        buffer = timedelta(days=1) if status == "active" else timedelta(0)
        end = sub.current_period_end
        full = bool(end and at < end + buffer)
        if end:
            days_left = _days_until(end, at)
    elif status == "past_due":
        full = bool(sub.grace_ends_at and at < sub.grace_ends_at)
        if sub.grace_ends_at:
            days_left = _days_until(sub.grace_ends_at, at)
    if not full:
        status = "expired"
    plan = PLANS.get(sub.plan or "")
    paid = sub.status in PAID_STATUSES and plan is not None
    return {
        "state": "full" if full else "read_only",
        "status": status,
        "plan": sub.plan if paid else None,
        "plan_name": plan["name"] if paid else ("Free" if sub.status == "free" else "Free trial"),
        # Trials and free organisations have no user limit; paid plans use the plan's limit.
        "max_users": plan["max_users"] if paid else None,
        "interval": sub.interval,
        "currency": sub.currency,
        "trial_ends_at": sub.trial_ends_at,
        "current_period_end": sub.current_period_end,
        "grace_ends_at": sub.grace_ends_at,
        "days_left": days_left,
        "cancel_at_period_end": bool(sub.cancel_at_period_end),
        "free_reason": sub.free_reason or "",
    }


def billing_enabled() -> bool:
    """False while billing is switched off (BILLING_ENABLED): nobody pays and nothing locks.
    Subscriptions, trial dates and payments are kept as they are."""
    return get_settings().billing_enabled


def is_read_only(db: Session, organization_id: uuid.UUID) -> bool:
    if not billing_enabled():
        return False
    return access(get_subscription(db, organization_id))["state"] == "read_only"


def require_billing_on() -> None:
    if not billing_enabled():
        raise BillingConflict(
            "Marketing HQ is not taking payments right now, so there is nothing to pay."
        )


# --- User limits -------------------------------------------------------------------------


def active_members(db: Session, organization_id: uuid.UUID) -> int:
    return db.scalar(
        select(func.count())
        .select_from(Membership)
        .where(Membership.organization_id == organization_id, Membership.status == "active")
    )


def ensure_user_capacity(
    db: Session, organization_id: uuid.UUID, *, adding: int = 1, pending: int = 0
) -> None:
    """Refuse to add or re-enable people beyond the plan's limit.

    `pending` counts open invitations that would also take a place when accepted.
    """
    if not billing_enabled():
        return
    info = access(get_subscription(db, organization_id))
    limit = info["max_users"]
    if limit is None:
        return
    if active_members(db, organization_id) + pending + adding > limit:
        raise UserLimitReached(
            f"Your {info['plan_name']} plan allows {limit} people. "
            "Choose a bigger plan on the Billing page to add more."
        )


# --- Paused background work ----------------------------------------------------------------

PAUSE_MINUTES = 60


def postpone_job(db: Session, job_id: uuid.UUID) -> None:
    """A view-only organisation's scheduled work waits and is tried again later, so it
    carries on by itself once they pay. The claim does not count as an attempt."""
    db.execute(
        text(
            "UPDATE ai_job_queue SET locked_until = NULL, "
            "attempts = GREATEST(attempts - 1, 0), "
            "run_after = now() + make_interval(mins => :m) WHERE job_id = :j"
        ),
        {"m": PAUSE_MINUTES, "j": job_id},
    )


# --- Platform admin actions ----------------------------------------------------------------


def extend_trial(sub: Subscription, days: int) -> None:
    if sub.status in ("active", "past_due", "free"):
        raise BillingError(
            "Only organisations on a free trial, or whose trial or plan has ended, "
            "can get more trial days."
        )
    start = sub.trial_ends_at if sub.trial_ends_at and sub.trial_ends_at > now() else now()
    sub.status = "trialing"
    sub.trial_ends_at = start + timedelta(days=days)


def make_free(sub: Subscription, reason: str) -> None:
    if sub.status in ("active", "past_due"):
        raise BillingError(
            "This organisation is on a paid plan. They need to cancel it first, "
            "so their card is not charged again."
        )
    sub.status = "free"
    sub.free_reason = reason.strip() or "Given free access by Marketing HQ"


def end_free(sub: Subscription) -> None:
    """Back to a fresh 14-day trial, so nobody is locked out without warning."""
    if sub.status != "free":
        raise BillingError("This organisation is not on free access.")
    sub.status = "trialing"
    sub.free_reason = ""
    sub.trial_ends_at = now() + timedelta(days=TRIAL_DAYS)
