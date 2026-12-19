from dataclasses import dataclass
from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool
from supabase import ClientOptions, create_client

from app.config import Settings, get_settings
from app.database import SupabasePadRepository, get_supabase_client, parse_iso, utc_now
from app.dev_store import get_local_dev_store
from app.drive_repository import SupabaseDriveRepository
from app.security import validate_pad_slug, verify_pad_token
from app.services.storage import SupabaseStorageService


@dataclass
class AuthenticatedUser:
    id: str
    email: str


def _use_local_dev_fallback(settings: Settings) -> bool:
    if settings.is_production:
        return False
    url = (settings.supabase_url or "").strip()
    key = (settings.supabase_service_role_key or "").strip()
    return (
        not url
        or not key
        or "your-project-ref" in url
        or "your-supabase-service-role-key" in key
    )


def create_stateless_auth_client(settings: Settings):
    if not settings.supabase_url or not settings.supabase_service_role_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Supabase credentials are not configured.",
        )
    return create_client(
        settings.supabase_url,
        settings.supabase_service_role_key,
        options=ClientOptions(auto_refresh_token=False, persist_session=False),
    )


def get_pad_repo(settings: Settings = Depends(get_settings)):
    if _use_local_dev_fallback(settings):
        repo, _ = get_local_dev_store(settings.pad_token_secret)
        return repo
    client = get_supabase_client()
    return SupabasePadRepository(client=client, settings=settings)


def get_drive_repo(settings: Settings = Depends(get_settings)) -> SupabaseDriveRepository:
    client = get_supabase_client()
    return SupabaseDriveRepository(client=client)


def get_storage_service(settings: Settings = Depends(get_settings)):
    if _use_local_dev_fallback(settings):
        _, storage = get_local_dev_store(settings.pad_token_secret)
        return storage
    client = get_supabase_client()
    return SupabaseStorageService(client=client, bucket=settings.supabase_storage_bucket)


async def get_current_user(
    request: Request,
    settings: Settings = Depends(get_settings),
) -> AuthenticatedUser:
    auth_header = request.headers.get("authorization") or ""
    if not auth_header.lower().startswith("bearer "):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required. Sign in to access your SNIPPA Drive.",
        )
    token = auth_header[7:].strip()
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
        )

    def _verify():
        auth_client = create_stateless_auth_client(settings)
        return auth_client.auth.get_user(token)

    try:
        user_resp = await run_in_threadpool(_verify)
        user_obj = getattr(user_resp, "user", None)
        if not user_obj or not getattr(user_obj, "id", None):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Session expired or invalid. Please sign in again.",
            )
        return AuthenticatedUser(
            id=str(user_obj.id),
            email=str(getattr(user_obj, "email", "") or ""),
        )
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired or invalid. Please sign in again.",
        )


def extract_pad_token(request: Request, slug: str) -> Optional[str]:
    header_token = request.headers.get("x-pad-token")
    if header_token:
        return header_token.strip()
    auth_header = request.headers.get("authorization")
    if auth_header and auth_header.lower().startswith("bearer "):
        return auth_header[7:].strip()
    return None


def require_unlocked_active_pad(
    slug: str,
    request: Request,
    repo: SupabasePadRepository,
    settings: Settings,
) -> Dict[str, Any]:
    clean_slug = validate_pad_slug(slug)
    pad = repo.get_pad_meta_by_slug(clean_slug)
    if not pad:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pad not found.",
        )
    if parse_iso(pad["expires_at"]) <= utc_now():
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This pad has expired and its content has been permanently deleted.",
        )

    if pad.get("password_hash"):
        token = extract_pad_token(request, clean_slug)
        if not verify_pad_token(
            token,
            pad_id=pad["id"],
            pw_version=int(pad["pw_version"]),
            secret=settings.pad_token_secret,
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="This pad is password-protected. Please unlock it first.",
            )
    return pad
