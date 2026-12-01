"""Platform admin endpoints (/api/admin) and the customer's support-access controls."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import (
    AdminContext,
    TenantContext,
    get_platform_admin,
    require_permission,
    require_superadmin,
)
from app.modules.platform import service
from app.modules.platform.schemas import (
    AdminCreate,
    AdminMe,
    AdminOrgDetail,
    AdminOrgPage,
    AdminOut,
    PlatformEventOut,
    StatusChange,
    SupportDecision,
    SupportGrantOut,
    SupportRequestCreate,
)

admin_router = APIRouter(prefix="/api/admin", tags=["platform admin"])
customer_router = APIRouter(prefix="/api/support-access", tags=["support access"])


def _fail(db: Session, exc: service.PlatformError) -> HTTPException:
    db.rollback()
    return HTTPException(exc.status_code, str(exc))


# --- Admin area --------------------------------------------------------------------------


@admin_router.get("/me", response_model=AdminMe)
def admin_me(admin: AdminContext = Depends(get_platform_admin)) -> AdminMe:
    return AdminMe(user_id=admin.user.id, email=admin.user.email, role=admin.admin_role)


@admin_router.get("/organizations", response_model=AdminOrgPage)
def admin_list_organizations(
    search: str | None = Query(None, max_length=100),
    org_status: str | None = Query(None, alias="status", pattern="^(active|suspended|closed)$"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    admin: AdminContext = Depends(get_platform_admin),
    db: Session = Depends(get_db),
) -> AdminOrgPage:
    items, total = service.list_organizations(
        db, search=search, status=org_status, limit=limit, offset=offset
    )
    return AdminOrgPage(items=items, total=total)


@admin_router.get("/organizations/{org_id}", response_model=AdminOrgDetail)
def admin_get_organization(
    org_id: uuid.UUID,
    admin: AdminContext = Depends(get_platform_admin),
    db: Session = Depends(get_db),
) -> AdminOrgDetail:
    try:
        return AdminOrgDetail(**service.get_organization(db, org_id))
    except service.PlatformError as exc:
        raise _fail(db, exc) from exc


def _change_status(db, admin, org_id, new_status, reason) -> AdminOrgDetail:
    try:
        service.set_organization_status(db, admin, org_id, status=new_status, reason=reason)
        out = AdminOrgDetail(**service.get_organization(db, org_id))
    except service.PlatformError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return out


@admin_router.post("/organizations/{org_id}/suspend", response_model=AdminOrgDetail)
def admin_suspend(
    org_id: uuid.UUID,
    body: StatusChange,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> AdminOrgDetail:
    return _change_status(db, admin, org_id, "suspended", body.reason)


@admin_router.post("/organizations/{org_id}/reactivate", response_model=AdminOrgDetail)
def admin_reactivate(
    org_id: uuid.UUID,
    body: StatusChange,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> AdminOrgDetail:
    return _change_status(db, admin, org_id, "active", body.reason)


@admin_router.get("/audit-events", response_model=list[PlatformEventOut])
def admin_platform_events(
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    admin: AdminContext = Depends(get_platform_admin),
    db: Session = Depends(get_db),
) -> list[PlatformEventOut]:
    return [
        PlatformEventOut.model_validate(e)
        for e in service.list_platform_events(db, limit=limit, offset=offset)
    ]


@admin_router.get("/admins", response_model=list[AdminOut])
def admin_list_admins(
    admin: AdminContext = Depends(require_superadmin), db: Session = Depends(get_db)
) -> list[AdminOut]:
    return [
        AdminOut(
            user_id=a.user_id,
            full_name=u.full_name,
            email=u.email,
            role=a.role,
            created_at=a.created_at,
        )
        for a, u in service.list_admins(db)
    ]


@admin_router.post("/admins", response_model=AdminOut, status_code=status.HTTP_201_CREATED)
def admin_add_admin(
    body: AdminCreate,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> AdminOut:
    try:
        service.add_admin(db, admin, email=body.email, role=body.role)
    except service.PlatformError as exc:
        raise _fail(db, exc) from exc
    a, u = next(row for row in service.list_admins(db) if row[1].email == body.email.lower())
    out = AdminOut(
        user_id=a.user_id,
        full_name=u.full_name,
        email=u.email,
        role=a.role,
        created_at=a.created_at,
    )
    db.commit()
    return out


@admin_router.delete("/admins/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def admin_remove_admin(
    user_id: uuid.UUID,
    admin: AdminContext = Depends(require_superadmin),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.remove_admin(db, admin, user_id)
    except service.PlatformError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@admin_router.post(
    "/support-access", response_model=SupportGrantOut, status_code=status.HTTP_201_CREATED
)
def admin_request_support(
    body: SupportRequestCreate,
    admin: AdminContext = Depends(get_platform_admin),
    db: Session = Depends(get_db),
) -> SupportGrantOut:
    try:
        grant = service.request_support_access(
            db, admin, organization_id=body.organization_id, reason=body.reason
        )
    except service.PlatformError as exc:
        raise _fail(db, exc) from exc
    db.refresh(grant)
    out = SupportGrantOut.model_validate(grant)
    db.commit()
    return out


@admin_router.get("/support-access", response_model=list[SupportGrantOut])
def admin_my_support_grants(
    admin: AdminContext = Depends(get_platform_admin), db: Session = Depends(get_db)
) -> list[SupportGrantOut]:
    return [SupportGrantOut.model_validate(g) for g in service.list_my_support_grants(db, admin)]


@admin_router.post("/support-access/{grant_id}/enter", response_model=SupportGrantOut)
def admin_enter_support(
    grant_id: uuid.UUID,
    admin: AdminContext = Depends(get_platform_admin),
    db: Session = Depends(get_db),
) -> SupportGrantOut:
    try:
        grant = service.enter_support_mode(db, admin, grant_id)
    except service.PlatformError as exc:
        raise _fail(db, exc) from exc
    out = SupportGrantOut.model_validate(grant)
    db.commit()
    return out


@admin_router.post("/support-access/exit", status_code=status.HTTP_204_NO_CONTENT)
def admin_exit_support(
    admin: AdminContext = Depends(get_platform_admin), db: Session = Depends(get_db)
) -> Response:
    service.exit_support_mode(db, admin)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Customer side -----------------------------------------------------------------------


@customer_router.get("", response_model=list[SupportGrantOut])
def list_support_requests(
    tenant: TenantContext = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
) -> list[SupportGrantOut]:
    return [SupportGrantOut.model_validate(g) for g in service.list_org_support_grants(db)]


def _decide(db, tenant, grant_id, decision, hours=None) -> SupportGrantOut:
    try:
        grant = service.decide_support_grant(db, tenant, grant_id, decision=decision, hours=hours)
    except service.PlatformError as exc:
        raise _fail(db, exc) from exc
    out = SupportGrantOut.model_validate(grant)
    db.commit()
    return out


@customer_router.post("/{grant_id}/approve", response_model=SupportGrantOut)
def approve_support(
    grant_id: uuid.UUID,
    body: SupportDecision,
    tenant: TenantContext = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
) -> SupportGrantOut:
    return _decide(db, tenant, grant_id, "approved", body.hours)


@customer_router.post("/{grant_id}/deny", response_model=SupportGrantOut)
def deny_support(
    grant_id: uuid.UUID,
    tenant: TenantContext = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
) -> SupportGrantOut:
    return _decide(db, tenant, grant_id, "denied")


@customer_router.post("/{grant_id}/revoke", response_model=SupportGrantOut)
def revoke_support(
    grant_id: uuid.UUID,
    tenant: TenantContext = Depends(require_permission("org.manage")),
    db: Session = Depends(get_db),
) -> SupportGrantOut:
    return _decide(db, tenant, grant_id, "revoked")
