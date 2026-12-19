from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.database import parse_iso, utc_now
from app.dependencies import get_drive_repo, get_storage_service
from app.drive_models import (
    ShareAccessRequest,
    ShareContentResponse,
    ShareMetadataResponse,
)
from app.drive_repository import SupabaseDriveRepository
from app.rate_limit import enforce_rate_limit, get_client_ip, rate_limiter
from app.routers.drive import (
    _to_drive_file_item,
    _to_folder_item,
    _to_snippet_item,
    build_folder_zip_bytes,
)
from app.security import build_content_disposition, sanitize_filename, verify_password
from app.services.storage import SupabaseStorageService

router = APIRouter(prefix="/api/shares", tags=["shares"])


def _load_active_share(repo: SupabaseDriveRepository, token: str) -> dict:
    share = repo.get_shared_link_by_token(token)
    if not share:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Share link not found.")
    if share.get("revoked_at"):
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This share link has been revoked by its owner.",
        )
    if share.get("expires_at") and parse_iso(share["expires_at"]) <= utc_now():
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This share link has expired and its content has been permanently deleted.",
        )
    return share


@router.get("/{token}", response_model=ShareMetadataResponse)
async def get_share_metadata(
    token: str,
    request: Request,
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> ShareMetadataResponse:
    enforce_rate_limit(request, bucket="share_meta", limit=120, window_seconds=60)
    share = await run_in_threadpool(_load_active_share, repo, token)
    return ShareMetadataResponse(
        token=share["token"],
        resource_type=share["resource_type"],
        protected=bool(share.get("password_hash")),
        expires_at=parse_iso(share["expires_at"]) if share.get("expires_at") else None,
        created_at=parse_iso(share["created_at"]),
    )


@router.post("/{token}/access", response_model=ShareContentResponse)
async def access_shared_resource(
    token: str,
    body: ShareAccessRequest,
    request: Request,
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> ShareContentResponse:
    enforce_rate_limit(request, bucket="share_access", limit=20, window_seconds=60)

    def _resolve() -> ShareContentResponse:
        share = _load_active_share(repo, token)
        pw_hash = share.get("password_hash")
        if pw_hash:
            if not body.password or not verify_password(body.password, pw_hash):
                rate_limiter.record_strike(get_client_ip(request))
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Incorrect share password.",
                )

        owner_id = share["user_id"]
        rtype = share["resource_type"]
        expires_dt = parse_iso(share["expires_at"]) if share.get("expires_at") else None
        repo.increment_share_access(share["id"], int(share["access_count"]))

        if rtype == "file":
            f = repo.get_file(owner_id, share["file_id"])
            if not f:
                raise HTTPException(status_code=404, detail="Shared file no longer exists.")
            return ShareContentResponse(
                token=share["token"],
                resource_type="file",
                expires_at=expires_dt,
                file=_to_drive_file_item(f, storage, settings, include_urls=True),
            )

        if rtype == "folder":
            folder = repo.get_folder(owner_id, share["folder_id"])
            if not folder:
                raise HTTPException(status_code=404, detail="Shared folder no longer exists.")
            descendant_ids = repo.get_descendant_folder_ids(owner_id, folder["id"])
            all_folders = {
                fld["id"]: _to_folder_item(fld)
                for fld in repo.list_folders(owner_id, all_folders=True)
                if fld["id"] in descendant_ids and fld["id"] != folder["id"]
            }
            files = [
                _to_drive_file_item(f, storage, settings, include_urls=True)
                for f in repo.list_files_in_folders(owner_id, descendant_ids)
            ]
            return ShareContentResponse(
                token=share["token"],
                resource_type="folder",
                expires_at=expires_dt,
                folder=_to_folder_item(folder),
                folder_subfolders=list(all_folders.values()),
                folder_files=files,
                download_zip_url=f"/api/shares/{share['token']}/download-zip",
            )

        snippet = repo.get_snippet(owner_id, share["snippet_id"])
        if not snippet:
            raise HTTPException(status_code=404, detail="Shared snippet no longer exists.")
        return ShareContentResponse(
            token=share["token"],
            resource_type="snippet",
            expires_at=expires_dt,
            snippet=_to_snippet_item(snippet),
        )

    return await run_in_threadpool(_resolve)


@router.get("/{token}/download-zip")
async def download_shared_folder_zip(
    token: str,
    request: Request,
    password: Optional[str] = Query(default=None),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
) -> Response:
    enforce_rate_limit(request, bucket="share_zip", limit=20, window_seconds=60)

    def _build():
        share = _load_active_share(repo, token)
        if share["resource_type"] != "folder":
            raise HTTPException(status_code=400, detail="Only folder shares can be downloaded as ZIP.")
        pw_hash = share.get("password_hash")
        if pw_hash:
            if not password or not verify_password(password, pw_hash):
                raise HTTPException(status_code=401, detail="Incorrect share password.")
        folder = repo.get_folder(share["user_id"], share["folder_id"])
        if not folder:
            raise HTTPException(status_code=404, detail="Shared folder no longer exists.")
        return folder["name"], build_folder_zip_bytes(repo, storage, share["user_id"], folder)

    folder_name, zip_bytes = await run_in_threadpool(_build)
    safe_zip = sanitize_filename(f"{folder_name}.zip")
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": build_content_disposition("attachment", safe_zip),
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
            "Content-Length": str(len(zip_bytes)),
        },
    )
