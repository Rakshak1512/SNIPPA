from fastapi import APIRouter, Depends, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.dependencies import (
    AuthenticatedUser,
    create_stateless_auth_client,
    get_current_user,
    get_drive_repo,
)
from app.drive_repository import SupabaseDriveRepository
from app.drive_models import (
    AuthCredentialsRequest,
    AuthRefreshRequest,
    AuthSessionResponse,
    AuthUserInfo,
)
from app.rate_limit import enforce_rate_limit, get_client_ip, rate_limiter

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _to_session_response(res) -> AuthSessionResponse:
    user = getattr(res, "user", None)
    session = getattr(res, "session", None)
    if not user or not getattr(user, "id", None):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authentication could not be completed.",
        )
    return AuthSessionResponse(
        user=AuthUserInfo(id=str(user.id), email=str(getattr(user, "email", "") or "")),
        access_token=getattr(session, "access_token", None) if session else None,
        refresh_token=getattr(session, "refresh_token", None) if session else None,
        expires_at=getattr(session, "expires_at", None) if session else None,
        confirmation_required=session is None,
    )


@router.post("/signup", response_model=AuthSessionResponse, status_code=status.HTTP_201_CREATED)
async def signup(
    body: AuthCredentialsRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    enforce_rate_limit(request, bucket="auth_signup", limit=10, window_seconds=60)

    def _run():
        client = create_stateless_auth_client(settings)
        return client.auth.sign_up({
            "email": body.email.strip().lower(),
            "password": body.password,
        })

    try:
        res = await run_in_threadpool(_run)
        session_resp = _to_session_response(res)
        repo = get_drive_repo(settings)
        await run_in_threadpool(repo.ensure_profile, session_resp.user.id, session_resp.user.email)
        return session_resp
    except HTTPException:
        raise
    except Exception as exc:
        msg = str(exc)
        if "already registered" in msg.lower() or "already exists" in msg.lower():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists. Please sign in.",
            ) from exc
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=msg or "Could not create account.",
        ) from exc


@router.post("/login", response_model=AuthSessionResponse)
async def login(
    body: AuthCredentialsRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    enforce_rate_limit(request, bucket="auth_login", limit=15, window_seconds=60)

    def _run():
        client = create_stateless_auth_client(settings)
        return client.auth.sign_in_with_password({
            "email": body.email.strip().lower(),
            "password": body.password,
        })

    try:
        res = await run_in_threadpool(_run)
        if not getattr(res, "session", None):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Email confirmation is pending or credentials are invalid.",
            )
        session_resp = _to_session_response(res)
        repo = get_drive_repo(settings)
        await run_in_threadpool(repo.ensure_profile, session_resp.user.id, session_resp.user.email)
        return session_resp
    except HTTPException:
        raise
    except Exception as exc:
        rate_limiter.record_strike(get_client_ip(request))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        ) from exc


@router.post("/refresh", response_model=AuthSessionResponse)
async def refresh(
    body: AuthRefreshRequest,
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthSessionResponse:
    enforce_rate_limit(request, bucket="auth_refresh", limit=30, window_seconds=60)

    def _run():
        client = create_stateless_auth_client(settings)
        return client.auth.refresh_session(body.refresh_token)

    try:
        res = await run_in_threadpool(_run)
        if not getattr(res, "session", None):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Could not refresh session.",
            )
        return _to_session_response(res)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session refresh failed. Please sign in again.",
        ) from exc


@router.get("/me", response_model=AuthUserInfo)
async def me(user: AuthenticatedUser = Depends(get_current_user)) -> AuthUserInfo:
    return AuthUserInfo(id=user.id, email=user.email)
