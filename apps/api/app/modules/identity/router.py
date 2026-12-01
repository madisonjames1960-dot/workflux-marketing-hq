"""Sign-up, sign-in, sign-out and session endpoints."""

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import AuthContext, client_ip, get_auth
from app.core.tenancy import set_tenant_context
from app.modules.audit.service import record_event
from app.modules.identity.models import UserSession
from app.modules.identity.schemas import (
    LoginRequest,
    RegisterRequest,
    SessionOut,
    SwitchOrganizationRequest,
    UserOut,
)
from app.modules.identity.service import (
    AuthError,
    RegistrationError,
    authenticate,
    create_session,
    register_user,
    revoke_session,
    user_organizations,
)
from app.modules.organizations.models import Membership
from app.modules.organizations.service import OrganizationError, create_organization

router = APIRouter(prefix="/api/auth", tags=["auth"])

WINDOW_15_MIN = 15 * 60


def _set_cookie(response: Response, token: str) -> None:
    s = get_settings()
    response.set_cookie(
        key=s.session_cookie_name,
        value=token,
        max_age=s.session_absolute_days * 24 * 3600,
        httponly=True,
        secure=s.cookie_secure,
        samesite="lax",
        path="/",
    )


def _session_out(db: Session, session: UserSession, user) -> SessionOut:
    return SessionOut(
        user=UserOut.model_validate(user),
        organizations=user_organizations(db, user.id),
        current_organization_id=session.current_organization_id,
        csrf_token=session.csrf_token,
    )


def _limit(scope: str, value: str | None, limit: int, window: int) -> None:
    if not value:
        return
    try:
        rate_limit.hit(scope, value, limit=limit, window_seconds=window)
    except rate_limit.RateLimited as exc:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many attempts. Please wait and try again.",
            headers={"Retry-After": str(exc.retry_after)},
        ) from exc


@router.post("/register", response_model=SessionOut, status_code=status.HTTP_201_CREATED)
def register(
    body: RegisterRequest, request: Request, response: Response, db: Session = Depends(get_db)
) -> SessionOut:
    ip = client_ip(request)
    _limit("register:ip", ip, get_settings().register_limit_per_ip_hour, 3600)
    try:
        user = register_user(db, email=body.email, password=body.password, full_name=body.full_name)
        org = create_organization(
            db, owner=user, name=body.organization_name, kind=body.organization_kind
        )
    except (RegistrationError, OrganizationError) as exc:
        db.rollback()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from exc
    session, token = create_session(
        db, user=user, organization_id=org.id, ip=ip, user_agent=request.headers.get("user-agent")
    )
    out = _session_out(db, session, user)
    db.commit()
    _set_cookie(response, token)
    return out


@router.post("/login", response_model=SessionOut)
def login(
    body: LoginRequest, request: Request, response: Response, db: Session = Depends(get_db)
) -> SessionOut:
    s = get_settings()
    ip = client_ip(request)
    _limit("login:ip", ip, s.login_limit_per_ip, WINDOW_15_MIN)
    _limit("login:email", body.email, s.login_limit_per_email, WINDOW_15_MIN)
    try:
        user = authenticate(db, email=body.email, password=body.password, ip=ip)
    except AuthError as exc:
        db.commit()  # keep the failed-login audit event
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from exc

    rate_limit.reset("login:email", body.email)
    orgs = user_organizations(db, user.id)
    session, token = create_session(
        db,
        user=user,
        organization_id=orgs[0]["id"] if len(orgs) == 1 else None,
        ip=ip,
        user_agent=request.headers.get("user-agent"),
    )
    out = _session_out(db, session, user)
    db.commit()
    _set_cookie(response, token)
    return out


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> Response:
    revoke_session(db, auth.session)
    record_event(db, action="auth.logout", organization_id=None, actor_user_id=auth.user.id)
    db.commit()
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(get_settings().session_cookie_name, path="/")
    return resp


@router.get("/me", response_model=SessionOut)
def me(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> SessionOut:
    out = _session_out(db, auth.session, auth.user)
    db.commit()
    return out


@router.post("/switch-organization", response_model=SessionOut)
def switch_organization(
    body: SwitchOrganizationRequest,
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> SessionOut:
    set_tenant_context(db, None, auth.user.id)
    membership = db.scalar(
        select(Membership).where(
            Membership.organization_id == body.organization_id,
            Membership.user_id == auth.user.id,
            Membership.status == "active",
        )
    )
    if membership is None:
        # Same answer whether the org exists or not.
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Organisation not found")
    auth.session.current_organization_id = body.organization_id
    auth.session.support_grant_id = None  # leaving support mode, if in it
    set_tenant_context(db, body.organization_id, auth.user.id)
    record_event(
        db,
        action="auth.organization_switched",
        organization_id=body.organization_id,
        actor_user_id=auth.user.id,
    )
    out = _session_out(db, auth.session, auth.user)
    db.commit()
    return out
