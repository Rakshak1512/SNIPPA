from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, status
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.database import SupabasePadRepository
from app.dependencies import get_pad_repo, get_storage_service
from app.models import CleanupReport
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

    return await run_in_threadpool(run_cleanup_cycle, repo, storage)
