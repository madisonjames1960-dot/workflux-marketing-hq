"""Onboarding, business profile, brand profile, brand builder and brand guide."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import TenantContext, get_tenant, require_permission
from app.modules.business import catalog, service
from app.modules.business.schemas import BrandProfileUpdate, BusinessProfileUpdate

router = APIRouter(prefix="/api", tags=["business"])


def _fail(db: Session, exc: service.ProfileError) -> HTTPException:
    db.rollback()
    return HTTPException(exc.status_code, str(exc))


@router.get("/onboarding/catalog")
def onboarding_catalog(tenant: TenantContext = Depends(get_tenant)) -> dict:
    return catalog.catalog()


@router.get("/business-profile")
def get_business_profile(
    tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
) -> dict:
    return service.business_view(db, tenant)


@router.patch("/business-profile")
def update_business_profile(
    body: BusinessProfileUpdate,
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
) -> dict:
    try:
        out = service.update_business(db, tenant, body)
    except service.ProfileError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return out


@router.post("/business-profile/complete")
def complete_onboarding(
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
) -> dict:
    try:
        out = service.complete_onboarding(db, tenant)
    except service.ProfileError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return out


@router.get("/brand-profile")
def get_brand_profile(
    tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
) -> dict:
    return service.brand_view(db, tenant)


@router.patch("/brand-profile")
def update_brand_profile(
    body: BrandProfileUpdate,
    tenant: TenantContext = Depends(require_permission("brand.manage")),
    db: Session = Depends(get_db),
) -> dict:
    try:
        out = service.update_brand(db, tenant, body)
    except service.ProfileError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return out


@router.get("/brand-builder/suggestions")
def brand_builder_suggestions(
    tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
) -> dict:
    return service.brand_suggestions(db, tenant)


@router.get("/brand-guide")
def get_brand_guide(
    tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
) -> dict:
    return service.brand_guide(db, tenant)
