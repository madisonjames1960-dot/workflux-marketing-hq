"""Organisation and workspace endpoints. All data access goes through RLS."""

import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.deps import AuthContext, TenantContext, get_auth, get_tenant, require_permission
from app.modules.audit.service import record_event
from app.modules.email.service import deliver
from app.modules.organizations import approval
from app.modules.organizations.models import Workspace
from app.modules.organizations.schemas import (
    OrganizationCreate,
    OrganizationOut,
    WorkspaceCreate,
    WorkspaceOut,
)
from app.modules.organizations.service import (
    OrganizationError,
    create_organization,
    slugify,
)

router = APIRouter(prefix="/api", tags=["organizations"])


@router.post("/organizations", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
def create_org(
    body: OrganizationCreate,
    background: BackgroundTasks,
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> OrganizationOut:
    """Create another organisation (the user becomes its owner and switches to it)."""
    try:
        org = create_organization(db, owner=auth.user, name=body.name, kind=body.kind)
        db.flush()
    except OrganizationError as exc:
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That organisation name is taken. Try another."
        ) from exc
    # A new organisation waits for a platform admin, like a new sign-up.
    waiting = approval.mark_new_signup(db, org, auth.user)
    auth.session.current_organization_id = org.id
    out = OrganizationOut.model_validate(org)
    db.commit()
    background.add_task(deliver, waiting)
    return out


@router.get("/organizations/current", response_model=OrganizationOut)
def current_org(tenant: TenantContext = Depends(get_tenant)) -> OrganizationOut:
    return OrganizationOut.model_validate(tenant.organization)


@router.get("/workspaces", response_model=list[WorkspaceOut])
def list_workspaces(
    tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
) -> list[WorkspaceOut]:
    rows = db.scalars(select(Workspace).order_by(Workspace.is_default.desc(), Workspace.name))
    return [WorkspaceOut.model_validate(w) for w in rows]


@router.get("/workspaces/current", response_model=WorkspaceOut)
def current_workspace(tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)):
    out = WorkspaceOut.model_validate(tenant.workspace)
    db.commit()  # keeps the resolved workspace on the session
    return out


@router.post("/workspaces/{workspace_id}/select", response_model=WorkspaceOut)
def select_workspace(
    workspace_id: uuid.UUID,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
) -> WorkspaceOut:
    """Work in another workspace of the current organisation (agencies: switch client)."""
    ws = db.get(Workspace, workspace_id)  # RLS: only this organisation's workspaces
    if ws is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Workspace not found")
    tenant.session.current_workspace_id = ws.id
    out = WorkspaceOut.model_validate(ws)
    db.commit()
    return out


@router.post("/workspaces", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
def create_workspace(
    body: WorkspaceCreate,
    tenant: TenantContext = Depends(require_permission("workspaces.manage")),
    db: Session = Depends(get_db),
) -> WorkspaceOut:
    """Agencies add one workspace per client. A business has exactly one workspace."""
    if tenant.organization.kind != "agency":
        raise HTTPException(
            status.HTTP_400_BAD_REQUEST, "Only agency accounts can add client workspaces"
        )
    slug = slugify(body.name)
    if len(slug) < 2:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Workspace name needs letters or numbers")
    exists = db.scalar(select(func.count()).select_from(Workspace).where(Workspace.slug == slug))
    if exists:
        raise HTTPException(status.HTTP_409_CONFLICT, "A workspace with this name already exists")
    ws = Workspace(organization_id=tenant.organization.id, name=body.name, slug=slug)
    db.add(ws)
    db.flush()
    record_event(
        db,
        action="workspace.created",
        organization_id=tenant.organization.id,
        actor_user_id=tenant.user.id,
        target_type="workspace",
        target_id=str(ws.id),
    )
    out = WorkspaceOut.model_validate(ws)
    db.commit()
    return out
