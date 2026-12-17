from typing import Any, Dict, Optional

from fastapi import Depends, HTTPException, Request, status

from app.config import Settings, get_settings
from app.database import SupabasePadRepository, get_supabase_client
from app.dev_store import get_local_dev_store
from app.security import validate_pad_slug, verify_pad_token
from app.services.storage import SupabaseStorageService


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


def get_pad_repo(settings: Settings = Depends(get_settings)):
    if _use_local_dev_fallback(settings):
        repo, _ = get_local_dev_store(settings.pad_token_secret)
        return repo
    client = get_supabase_client()
    return SupabasePadRepository(client=client, settings=settings)


def get_storage_service(settings: Settings = Depends(get_settings)):
    if _use_local_dev_fallback(settings):
        _, storage = get_local_dev_store(settings.pad_token_secret)
        return storage
    client = get_supabase_client()
    return SupabaseStorageService(client=client, bucket=settings.supabase_storage_bucket)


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
    pad = repo.get_active_pad_by_slug(clean_slug)
    if not pad:
        raw = repo.get_pad_raw_by_slug(clean_slug)
        if raw:
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="This pad has expired after 24 hours.",
            )
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Pad not found.",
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
