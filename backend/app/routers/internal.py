from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.database import SupabasePadRepository
from app.dependencies import (
    get_current_user,
    get_drive_repo,
    get_pad_repo,
    get_storage_service,
)
from app.drive_repository import SupabaseDriveRepository
from app.models import CleanupReport, CleanupStatsResponse
from app.security import verify_cleanup_secret
from app.services.cleanup import run_cleanup_cycle
from app.services.storage import SupabaseStorageService

router = APIRouter(prefix="/api/internal", tags=["internal"])


@router.post("/cleanup", response_model=CleanupReport)
async def trigger_cleanup(
    x_cleanup_secret: Optional[str] = Header(default=None),
    repo: SupabasePadRepository = Depends(get_pad_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> CleanupReport:
    if not verify_cleanup_secret(x_cleanup_secret, settings.cleanup_secret):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid cleanup secret.",
        )

    drive_repo: Optional[SupabaseDriveRepository] = (
        get_drive_repo(settings) if hasattr(repo, "client") else None
    )
    return await run_in_threadpool(run_cleanup_cycle, repo, storage, drive_repo)


@router.get("/cleanup-stats", response_model=CleanupStatsResponse)
async def get_cleanup_monitoring_stats(
    request: Request,
    x_cleanup_secret: Optional[str] = Header(default=None),
    repo: SupabasePadRepository = Depends(get_pad_repo),
    settings: Settings = Depends(get_settings),
) -> CleanupStatsResponse:
    """
    Admin-only cleanup monitoring endpoint.
    Requires either a valid X-Cleanup-Secret header or an authenticated admin user
    whose email is listed in ADMIN_EMAILS. Regular users receive 403 Forbidden.
    """
    if x_cleanup_secret and verify_cleanup_secret(x_cleanup_secret, settings.cleanup_secret):
        stats = await run_in_threadpool(repo.get_cleanup_stats)
        return CleanupStatsResponse(**stats)

    user = await get_current_user(request, settings)
    if not settings.admin_email_set or user.email.strip().lower() not in settings.admin_email_set:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin access required for cleanup monitoring.",
        )

    stats = await run_in_threadpool(repo.get_cleanup_stats)
    return CleanupStatsResponse(**stats)
