"""Billing endpoints: the customer's Billing page, Paystack's webhook, and the platform
admin's list of every organisation's plan with trial controls."""

import json
import logging
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, status
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import (
    AdminContext,
    TenantContext,
    client_ip,
    get_platform_admin,
    get_tenant,
    require_permission,
    require_superadmin,
)
from app.modules.audit.service import record_event
from app.modules.billing import payments, paystack, service
from app.modules.billing.models import Subscription
from app.modules.billing.schemas import (
    AccessOut,
    AdminApprovalAction,
    AdminBillingAction,
    AdminBillingPage,
    AdminBillingRow,
    CardLinkOut,
    CheckoutIn,
    CheckoutOut,
    ConfirmIn,
    ConfirmOut,
    OverviewOut,
    PaymentOut,
)
from app.modules.email.service import deliver
from app.modules.identity.models import User
from app.modules.organizations import approval
from app.modules.organizations.models import Membership, Organization, Role

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/billing", tags=["billing"])
admin_router = APIRouter(prefix="/api/admin/billing", tags=["platform admin: billing"])

MANAGE = "billing.manage"


def _fail(db: Session, exc: service.BillingError) -> HTTPException:
    db.rollback()
    return HTTPException(exc.status_code, str(exc))


def _access(db: Session, org_id: uuid.UUID) -> AccessOut:
    return AccessOut(**service.access(service.get_subscription(db, org_id)))


# --- Customer ------------------------------------------------------------------------------


@router.get("/overview", response_model=OverviewOut)
def overview(
    tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
) -> OverviewOut:
    org_id = tenant.organization.id
    sub = service.get_subscription(db, org_id)
    out = OverviewOut(
        access=AccessOut(**service.access(sub)),
        active_members=service.active_members(db, org_id),
        can_manage=MANAGE in tenant.permissions,
        payments_ready=paystack.configured(),
        currencies=payments.allowed_currencies(),
        plans=payments.plans_for_display(),
        has_saved_card=bool(sub.provider_subscription_code),
        billing_enabled=service.billing_enabled(),
    )
    db.commit()  # keeps a subscription created just now for an older organisation
    return out


@router.post("/checkout", response_model=CheckoutOut)
def checkout(
    body: CheckoutIn,
    request: Request,
    tenant: TenantContext = Depends(require_permission(MANAGE)),
    db: Session = Depends(get_db),
) -> CheckoutOut:
    try:
        service.require_billing_on()
        result = payments.start_checkout(
            db,
            tenant,
            plan=body.plan,
            interval=body.interval,
            currency=body.currency,
            ip=client_ip(request),
        )
    except service.BillingError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return CheckoutOut(**result)


@router.post("/confirm", response_model=ConfirmOut)
def confirm(
    body: ConfirmIn,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_permission(MANAGE)),
    db: Session = Depends(get_db),
) -> ConfirmOut:
    try:
        result, emails = payments.confirm(db, tenant, body.reference)
    except service.BillingError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    background.add_task(deliver, emails)
    return ConfirmOut(status=result["status"], access=_access(db, tenant.organization.id))


@router.post("/cancel", response_model=AccessOut)
def cancel(
    request: Request,
    tenant: TenantContext = Depends(require_permission(MANAGE)),
    db: Session = Depends(get_db),
) -> AccessOut:
    try:
        sub = payments.cancel(db, tenant, client_ip(request))
    except service.BillingError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return AccessOut(**service.access(sub))


@router.post("/card-link", response_model=CardLinkOut)
def card_link(
    tenant: TenantContext = Depends(require_permission(MANAGE)), db: Session = Depends(get_db)
) -> CardLinkOut:
    try:
        service.require_billing_on()
        link = payments.card_link(db, tenant)
    except service.BillingError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return CardLinkOut(link=link)


@router.get("/payments", response_model=list[PaymentOut])
def list_payments(
    tenant: TenantContext = Depends(require_permission(MANAGE)), db: Session = Depends(get_db)
) -> list[PaymentOut]:
    return [
        PaymentOut.model_validate(p) for p in payments.recent_payments(db, tenant.organization.id)
    ]


@router.post("/paystack/webhook", include_in_schema=False)
async def paystack_webhook(
    request: Request, background: BackgroundTasks, db: Session = Depends(get_db)
) -> dict:
    raw = await request.body()
    if not paystack.signature_ok(raw, request.headers.get("x-paystack-signature")):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid signature")
    try:
        event = json.loads(raw)
    except ValueError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid body") from exc
    if not isinstance(event, dict):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Invalid body")
    try:
        note, emails = payments.handle_event(db, event)
    except Exception:
        db.rollback()
        log.exception("Paystack event %s could not be processed", event.get("event"))
        # Paystack tries again later when it does not get a 200.
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, "Try again") from None
    db.commit()
    log.info("Paystack event %s: %s", event.get("event"), note)
    background.add_task(deliver, emails)
    return {"ok": True}


# --- Platform admin ------------------------------------------------------------------------


def _admin_row(db: Session, org: Organization, sub: Subscription | None) -> AdminBillingRow:
    owner = db.execute(
        select(User.full_name, User.email)
        .join(Membership, Membership.user_id == User.id)
        .join(Role, Role.id == Membership.role_id)
        .where(Membership.organization_id == org.id, Role.key == "owner")
        .order_by(Membership.created_at)
        .limit(1)
    ).first()
    return AdminBillingRow(
        **service.access(sub),
        organization_id=org.id,
        name=org.name,
        slug=org.slug,
        kind=org.kind,
        organization_status=org.status,
        created_at=org.created_at,
        owner_name=owner[0] if owner else None,
        owner_email=owner[1] if owner else None,
        active_members=service.active_members(db, org.id),
        approval_status=org.approval_status,
        approval_decided_at=org.approval_decided_at,
    )


@admin_router.get("", response_model=AdminBillingPage)
def admin_list(
    search: str | None = Query(None, max_length=100),
    approval_status: str | None = Query(None, pattern="^(pending|approved|declined|removed)$"),
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    admin: AdminContext = Depends(get_platform_admin),
    db: Session = Depends(get_db),
) -> AdminBillingPage:
    query = select(Organization, Subscription).outerjoin(
        Subscription, Subscription.organization_id == Organization.id
    )
    if search:
        like = f"%{search.strip().lower()}%"
        owner_match = (
            select(Membership.id)
            .join(User, User.id == Membership.user_id)
            .where(
                Membership.organization_id == Organization.id,
                func.lower(User.email).like(like),
            )
            .exists()
        )
        query = query.where(
            or_(func.lower(Organization.name).like(like), Organization.slug.like(like), owner_match)
        )
    if approval_status:
        query = query.where(Organization.approval_status == approval_status)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    waiting = db.scalar(
        select(func.count())
        .select_from(Organization)
        .where(Organization.approval_status == "pending")
    )
    rows = db.execute(
        query.order_by(Organization.created_at.desc()).limit(limit).offset(offset)
    ).all()
    return AdminBillingPage(
        items=[_admin_row(db, o, s) for o, s in rows],
        total=total,
        waiting=waiting or 0,
        billing_enabled=service.billing_enabled(),
        approval_required=approval.required(),
    )


@admin_router.post("/{org_id}/approval", response_model=AdminBillingRow)
def admin_approval(
    org_id: uuid.UUID,
    body: AdminApprovalAction,
    background: BackgroundTasks,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> AdminBillingRow:
    """Approve a waiting sign-up, decline it, or take an approved organisation's access away.
    Nothing is deleted; a removed or declined organisation can be approved later."""
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organisation not found")
    before = org.approval_status
    try:
        emails = approval.decide(db, org, body.action)
    except approval.ApprovalError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, str(exc)) from exc
    record_event(
        db,
        action=f"platform.approval_{body.action}",
        organization_id=org_id,
        actor_user_id=admin.user.id,
        target_type="organization",
        target_id=str(org_id),
        details={"from": before, "to": org.approval_status},
    )
    sub = db.scalar(select(Subscription).where(Subscription.organization_id == org_id))
    row = _admin_row(db, org, sub)
    db.commit()
    background.add_task(deliver, emails)
    return row


@admin_router.post("/{org_id}", response_model=AdminBillingRow)
def admin_action(
    org_id: uuid.UUID,
    body: AdminBillingAction,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> AdminBillingRow:
    org = db.get(Organization, org_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organisation not found")
    sub = service.get_subscription(db, org_id)
    before = service.access(sub)
    try:
        if body.action == "extend_trial":
            service.extend_trial(sub, body.days)
        elif body.action == "make_free":
            service.make_free(sub, body.reason)
        else:
            service.end_free(sub)
    except service.BillingError as exc:
        raise _fail(db, exc) from exc
    db.flush()
    # Recorded in the customer's own log too, so they can see what the platform did.
    record_event(
        db,
        action=f"platform.billing_{body.action}",
        organization_id=org_id,
        actor_user_id=admin.user.id,
        target_type="subscription",
        target_id=str(sub.id),
        details={
            "days": body.days,
            "reason": body.reason,
            "trial_ends_before": str(before["trial_ends_at"]),
            "trial_ends_after": str(sub.trial_ends_at),
        },
    )
    db.commit()
    return _admin_row(db, org, sub)
