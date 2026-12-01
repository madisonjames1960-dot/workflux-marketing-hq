"""Team endpoints: members, roles and invitations."""

import uuid
from datetime import UTC, datetime
from urllib.parse import quote

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import (
    AuthContext,
    TenantContext,
    client_ip,
    get_auth,
    get_tenant,
    require_permission,
)
from app.modules.email import templates
from app.modules.email.service import deliver, queue_email
from app.modules.identity.router import _session_out, _set_cookie
from app.modules.identity.schemas import SessionOut
from app.modules.identity.service import create_session
from app.modules.team import service
from app.modules.team.schemas import (
    AcceptAsNewUser,
    InvitationCreate,
    InvitationCreated,
    InvitationOut,
    InvitationPreview,
    MemberOut,
    MemberUpdate,
    TokenRequest,
)

router = APIRouter(prefix="/api", tags=["team"])


def _fail(db: Session, exc: service.TeamError) -> HTTPException:
    db.rollback()
    return HTTPException(exc.status_code, str(exc))


def _limit_token_use(request: Request) -> None:
    # Slows down anyone guessing invitation links.
    try:
        rate_limit.hit("invite:ip", client_ip(request) or "unknown", limit=30, window_seconds=900)
    except rate_limit.RateLimited as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many attempts. Please wait and try again.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


def _inv_out(inv, role_key: str) -> InvitationOut:
    return InvitationOut(
        id=inv.id,
        email=inv.email,
        role=role_key,
        created_at=inv.created_at,
        expires_at=inv.expires_at,
        expired=inv.expires_at <= datetime.now(UTC),
    )


# --- Members -----------------------------------------------------------------------------


@router.get("/members", response_model=list[MemberOut])
def list_members(
    tenant: TenantContext = Depends(get_tenant), db: Session = Depends(get_db)
) -> list[MemberOut]:
    return [
        MemberOut(
            id=m.id,
            user_id=u.id,
            full_name=u.full_name,
            email=u.email,
            role=role_key,
            status=m.status,
            joined_at=m.created_at,
        )
        for m, u, role_key in service.list_members(db)
    ]


@router.patch("/members/{membership_id}", response_model=MemberOut)
def update_member(
    membership_id: uuid.UUID,
    body: MemberUpdate,
    tenant: TenantContext = Depends(require_permission("members.manage")),
    db: Session = Depends(get_db),
) -> MemberOut:
    if body.role is None and body.status is None:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Nothing to change")
    try:
        service.update_member(db, tenant, membership_id, role_key=body.role, status=body.status)
    except service.TeamError as exc:
        raise _fail(db, exc) from exc
    member = next(row for row in service.list_members(db) if row[0].id == membership_id)
    m, u, role_key = member
    out = MemberOut(
        id=m.id,
        user_id=u.id,
        full_name=u.full_name,
        email=u.email,
        role=role_key,
        status=m.status,
        joined_at=m.created_at,
    )
    db.commit()
    return out


@router.delete("/members/{membership_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    membership_id: uuid.UUID,
    tenant: TenantContext = Depends(get_tenant),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.remove_member(db, tenant, membership_id)
    except service.TeamError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Invitations (inside an organisation) -----------------------------------------------


@router.post("/invitations", response_model=InvitationCreated, status_code=status.HTTP_201_CREATED)
def create_invitation(
    body: InvitationCreate,
    background: BackgroundTasks,
    tenant: TenantContext = Depends(require_permission("members.manage")),
    db: Session = Depends(get_db),
) -> InvitationCreated:
    try:
        inv, token = service.create_invitation(db, tenant, email=body.email, role_key=body.role)
    except service.TeamError as exc:
        raise _fail(db, exc) from exc
    db.refresh(inv)
    link = f"{get_settings().app_base_url.rstrip('/')}/invite?token={quote(token)}"
    email = queue_email(
        db,
        templates.invitation(
            inv.email, tenant.user.full_name, tenant.organization.name, body.role, link
        ),
    )
    out = InvitationCreated(**_inv_out(inv, body.role).model_dump(), invite_token=token)
    db.commit()
    background.add_task(deliver, [email])
    return out


@router.get("/invitations", response_model=list[InvitationOut])
def list_invitations(
    tenant: TenantContext = Depends(require_permission("members.manage")),
    db: Session = Depends(get_db),
) -> list[InvitationOut]:
    return [_inv_out(inv, key) for inv, key in service.list_open_invitations(db)]


@router.delete("/invitations/{invitation_id}", status_code=status.HTTP_204_NO_CONTENT)
def revoke_invitation(
    invitation_id: uuid.UUID,
    tenant: TenantContext = Depends(require_permission("members.manage")),
    db: Session = Depends(get_db),
) -> Response:
    try:
        service.revoke_invitation(db, tenant, invitation_id)
    except service.TeamError as exc:
        raise _fail(db, exc) from exc
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Invitations (the person invited) ---------------------------------------------------


@router.post("/invitations/preview", response_model=InvitationPreview)
def preview_invitation(
    body: TokenRequest, request: Request, db: Session = Depends(get_db)
) -> InvitationPreview:
    _limit_token_use(request)
    try:
        return InvitationPreview(**service.preview_invitation(db, body.token))
    except service.TeamError as exc:
        raise _fail(db, exc) from exc


@router.post("/invitations/accept", response_model=SessionOut)
def accept_invitation(
    body: TokenRequest,
    request: Request,
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> SessionOut:
    _limit_token_use(request)
    try:
        org = service.accept_invitation(db, auth.user, body.token)
    except service.TeamError as exc:
        raise _fail(db, exc) from exc
    auth.session.current_organization_id = org.id
    out = _session_out(db, auth.session, auth.user)
    db.commit()
    return out


@router.post(
    "/invitations/accept-new", response_model=SessionOut, status_code=status.HTTP_201_CREATED
)
def accept_invitation_as_new_user(
    body: AcceptAsNewUser, request: Request, response: Response, db: Session = Depends(get_db)
) -> SessionOut:
    _limit_token_use(request)
    try:
        user, org = service.accept_invitation_as_new_user(
            db, body.token, full_name=body.full_name, password=body.password
        )
    except service.TeamError as exc:
        raise _fail(db, exc) from exc
    session, token = create_session(
        db,
        user=user,
        organization_id=org.id,
        ip=client_ip(request),
        user_agent=request.headers.get("user-agent"),
    )
    out = _session_out(db, session, user)
    db.commit()
    _set_cookie(response, token)
    return out
