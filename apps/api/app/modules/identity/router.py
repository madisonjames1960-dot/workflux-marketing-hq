"""Sign-up, sign-in, sign-out and session endpoints."""

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, Response, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import rate_limit
from app.core.config import get_settings
from app.core.database import get_db
from app.core.deps import AuthContext, client_ip, get_auth, get_auth_mfa_pending
from app.core.tenancy import set_tenant_context
from app.modules.audit.service import record_event
from app.modules.email.service import deliver
from app.modules.identity import email_flows, mfa
from app.modules.identity.models import UserSession
from app.modules.identity.schemas import (
    EmailTokenRequest,
    ForgotPasswordRequest,
    LoginRequest,
    MfaCode,
    MfaDisable,
    MfaSetupOut,
    MfaStatus,
    RecoveryCodesOut,
    RegisterRequest,
    ResetPasswordRequest,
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
    if session.mfa_pending:
        # Before the second step: nothing about organisations yet.
        return SessionOut(
            user=UserOut.model_validate(user),
            organizations=[],
            current_organization_id=None,
            csrf_token=session.csrf_token,
            mfa_enabled=True,
            mfa_required=True,
        )
    return SessionOut(
        user=UserOut.model_validate(user),
        organizations=user_organizations(db, user.id),
        current_organization_id=session.current_organization_id,
        csrf_token=session.csrf_token,
        mfa_enabled=mfa.is_enabled(db, user.id),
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
    body: RegisterRequest,
    request: Request,
    response: Response,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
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
    email = email_flows.verification_email(db, user)
    out = _session_out(db, session, user)
    db.commit()
    background.add_task(deliver, [email])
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
    needs_code = mfa.is_enabled(db, user.id)
    orgs = [] if needs_code else user_organizations(db, user.id)
    session, token = create_session(
        db,
        user=user,
        organization_id=orgs[0]["id"] if len(orgs) == 1 else None,
        ip=ip,
        user_agent=request.headers.get("user-agent"),
        mfa_pending=needs_code,
    )
    out = _session_out(db, session, user)
    db.commit()
    _set_cookie(response, token)
    return out


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    auth: AuthContext = Depends(get_auth_mfa_pending), db: Session = Depends(get_db)
) -> Response:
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
    auth.session.current_workspace_id = None  # default workspace of the new organisation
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


# --- Two-step login (MFA) ----------------------------------------------------------------


def _limit_mfa(user_id) -> None:
    # 6-digit codes: limit guesses to 5 per 15 minutes per account.
    _limit("mfa:user", str(user_id), 5, WINDOW_15_MIN)


def _mfa_fail(db: Session, exc: mfa.MfaError) -> HTTPException:
    if isinstance(exc, mfa.MfaInvalidCode):
        db.commit()  # keep the failed-attempt audit event
    else:
        db.rollback()
    return HTTPException(exc.status_code, str(exc))


@router.get("/mfa", response_model=MfaStatus)
def mfa_status(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> MfaStatus:
    return MfaStatus(
        enabled=mfa.is_enabled(db, auth.user.id),
        recovery_codes_left=mfa.recovery_codes_left(db, auth.user.id),
    )


@router.post("/mfa/setup", response_model=MfaSetupOut)
def mfa_setup(auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)) -> MfaSetupOut:
    """Step 1: get a secret / QR link for the authenticator app."""
    try:
        secret, uri = mfa.start_setup(db, auth.user)
    except mfa.MfaError as exc:
        raise _mfa_fail(db, exc) from exc
    db.commit()
    return MfaSetupOut(secret=secret, otpauth_uri=uri)


@router.post("/mfa/enable", response_model=RecoveryCodesOut)
def mfa_enable(
    body: MfaCode,
    background: BackgroundTasks,
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> RecoveryCodesOut:
    """Step 2: confirm with a code from the app. Signs out the user's other devices."""
    _limit_mfa(auth.user.id)
    try:
        codes = mfa.enable(db, auth.user, auth.session, body.code)
    except mfa.MfaError as exc:
        raise _mfa_fail(db, exc) from exc
    rate_limit.reset("mfa:user", str(auth.user.id))
    alert = email_flows.security_alert(db, auth.user, "two-step login was turned on")
    db.commit()
    background.add_task(deliver, [alert])
    return RecoveryCodesOut(recovery_codes=codes)


@router.post("/mfa/verify", response_model=SessionOut)
def mfa_verify(
    body: MfaCode,
    auth: AuthContext = Depends(get_auth_mfa_pending),
    db: Session = Depends(get_db),
) -> SessionOut:
    """Second step of login: a code from the app, or one recovery code."""
    if not auth.session.mfa_pending:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "You are already signed in")
    _limit_mfa(auth.user.id)
    try:
        mfa.verify_login(db, auth.user, auth.session, body.code)
    except mfa.MfaError as exc:
        raise _mfa_fail(db, exc) from exc
    rate_limit.reset("mfa:user", str(auth.user.id))
    orgs = user_organizations(db, auth.user.id)
    if len(orgs) == 1:
        auth.session.current_organization_id = orgs[0]["id"]
    out = _session_out(db, auth.session, auth.user)
    db.commit()
    return out


@router.post("/mfa/disable", status_code=status.HTTP_204_NO_CONTENT)
def mfa_disable(
    body: MfaDisable,
    background: BackgroundTasks,
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> Response:
    _limit_mfa(auth.user.id)
    try:
        mfa.disable(db, auth.user, auth.session, password=body.password, code=body.code)
    except mfa.MfaError as exc:
        raise _mfa_fail(db, exc) from exc
    rate_limit.reset("mfa:user", str(auth.user.id))
    alert = email_flows.security_alert(db, auth.user, "two-step login was turned off")
    db.commit()
    background.add_task(deliver, [alert])
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/mfa/recovery-codes", response_model=RecoveryCodesOut)
def mfa_new_recovery_codes(
    body: MfaCode, auth: AuthContext = Depends(get_auth), db: Session = Depends(get_db)
) -> RecoveryCodesOut:
    """Replace all recovery codes (old ones stop working)."""
    _limit_mfa(auth.user.id)
    try:
        codes = mfa.regenerate_recovery_codes(db, auth.user, auth.session, body.code)
    except mfa.MfaError as exc:
        raise _mfa_fail(db, exc) from exc
    rate_limit.reset("mfa:user", str(auth.user.id))
    db.commit()
    return RecoveryCodesOut(recovery_codes=codes)


# --- Email verification and password reset -------------------------------------------


@router.post("/verify-email", response_model=UserOut)
def verify_email(
    body: EmailTokenRequest, request: Request, db: Session = Depends(get_db)
) -> UserOut:
    """Works without being signed in (the link may be opened on another device)."""
    _limit("verify:ip", client_ip(request), 30, WINDOW_15_MIN)
    try:
        user = email_flows.confirm_email(db, body.token)
    except email_flows.EmailFlowError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, str(exc)) from exc
    out = UserOut.model_validate(user)
    db.commit()
    return out


@router.post("/resend-verification", status_code=status.HTTP_202_ACCEPTED)
def resend_verification(
    background: BackgroundTasks,
    auth: AuthContext = Depends(get_auth),
    db: Session = Depends(get_db),
) -> dict:
    if auth.user.email_verified:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Your email address is already confirmed")
    _limit("verify:resend", str(auth.user.id), 3, 3600)
    email = email_flows.verification_email(db, auth.user)
    db.commit()
    background.add_task(deliver, [email])
    return {"detail": f"We sent a new link to {auth.user.email}"}


FORGOT_REPLY = {"detail": "If an account uses that email, we sent a link to reset the password."}


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
def forgot_password(
    body: ForgotPasswordRequest,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> dict:
    """Same answer, same speed, whether or not the account exists."""
    _limit("forgot:ip", client_ip(request), 20, 3600)
    _limit("forgot:email", body.email, 5, 3600)
    email = email_flows.password_reset_email(db, body.email)
    db.commit()
    if email is not None:
        background.add_task(deliver, [email])
    return FORGOT_REPLY


@router.post("/reset-password", status_code=status.HTTP_204_NO_CONTENT)
def reset_password(
    body: ResetPasswordRequest,
    request: Request,
    background: BackgroundTasks,
    db: Session = Depends(get_db),
) -> Response:
    """Sets the new password and signs the account out everywhere. Then sign in again."""
    _limit("reset:ip", client_ip(request), 20, WINDOW_15_MIN)
    try:
        user, alert = email_flows.reset_password(db, body.token, body.password)
    except email_flows.EmailFlowError as exc:
        db.rollback()
        raise HTTPException(exc.status_code, str(exc)) from exc
    rate_limit.reset("login:email", user.email)
    db.commit()
    background.add_task(deliver, [alert])
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    resp.delete_cookie(get_settings().session_cookie_name, path="/")
    return resp
