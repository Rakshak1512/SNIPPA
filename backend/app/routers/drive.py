import io
import secrets
import uuid
import zipfile
from datetime import timedelta
from typing import Dict, List, Optional

from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
    status,
)
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.database import parse_iso, utc_now
from app.dependencies import (
    AuthenticatedUser,
    get_current_user,
    get_drive_repo,
    get_storage_service,
)
from app.drive_models import (
    ActivityItem,
    DriveFileItem,
    DriveFileListResponse,
    DriveOverviewResponse,
    DriveUploadConfirmRequest,
    DriveUploadPrepareRequest,
    DriveUploadPrepareResponse,
    FileMoveOrCopyRequest,
    FolderCreateRequest,
    FolderItem,
    FolderRenameRequest,
    SharedLinkCreateRequest,
    SharedLinkItem,
    TextSnippetCreateRequest,
    TextSnippetItem,
    TextSnippetUpdateRequest,
)
from app.drive_repository import SupabaseDriveRepository
from app.rate_limit import enforce_rate_limit, get_client_ip, rate_limiter
from app.security import (
    build_content_disposition,
    create_drive_confirm_token,
    get_extension,
    hash_password,
    sanitize_filename,
    validate_drive_upload,
    validate_folder_name,
    validate_uuid,
    verify_drive_confirm_token,
)
from app.services.compression import compute_sha256
from app.services.storage import SupabaseStorageService

router = APIRouter(prefix="/api/drive", tags=["drive"])

PREVIEWABLE_CATEGORIES = frozenset({"image", "video", "audio"})

CATEGORY_TO_STORAGE_DIR = {
    "image": "images",
    "document": "documents",
    "spreadsheet": "documents",
    "presentation": "documents",
    "video": "videos",
    "audio": "audio",
    "archive": "archives",
    "data": "other",
}


async def _read_bounded(upload: UploadFile, max_bytes: int) -> bytes:
    chunks = []
    total = 0
    while True:
        chunk = await upload.read(65536)
        if not chunk:
            break
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(
                status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                detail="File exceeds the 50 MB per-file upload limit.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _to_drive_file_item(
    row: dict,
    storage: SupabaseStorageService,
    settings: Settings,
    include_urls: bool = True,
) -> DriveFileItem:
    preview_url: Optional[str] = None
    download_url: Optional[str] = None
    if include_urls:
        ttl = settings.signed_url_ttl_seconds
        download_url = storage.create_signed_url(
            row["storage_path"],
            expires_in=ttl,
            download_filename=row["file_name"],
        )
        if row["category"] in PREVIEWABLE_CATEGORIES or row["mime_type"] == "application/pdf":
            preview_url = storage.create_signed_url(row["storage_path"], expires_in=ttl)

    return DriveFileItem(
        id=row["id"],
        user_id=row["user_id"],
        folder_id=row.get("folder_id"),
        file_name=row["file_name"],
        mime_type=row["mime_type"],
        category=row["category"],
        file_size=int(row["file_size"]),
        storage_path=row["storage_path"],
        sha256=row["sha256"],
        created_at=parse_iso(row["created_at"]),
        updated_at=parse_iso(row["updated_at"]),
        expires_at=parse_iso(row["expires_at"]) if row.get("expires_at") else None,
        preview_url=preview_url,
        download_url=download_url,
    )


def _to_folder_item(row: dict) -> FolderItem:
    return FolderItem(
        id=row["id"],
        user_id=row["user_id"],
        parent_id=row.get("parent_id"),
        name=row["name"],
        created_at=parse_iso(row["created_at"]),
        updated_at=parse_iso(row["updated_at"]),
        expires_at=parse_iso(row["expires_at"]) if row.get("expires_at") else None,
    )


def _to_snippet_item(row: dict) -> TextSnippetItem:
    return TextSnippetItem(
        id=row["id"],
        user_id=row["user_id"],
        folder_id=row.get("folder_id"),
        title=row["title"],
        content=row["content"],
        created_at=parse_iso(row["created_at"]),
        updated_at=parse_iso(row["updated_at"]),
        expires_at=parse_iso(row["expires_at"]) if row.get("expires_at") else None,
    )


def _unique_copy_name(
    repo: SupabaseDriveRepository,
    user_id: str,
    target_folder_id: Optional[str],
    original_name: str,
) -> str:
    if not repo.find_file_in_folder(user_id, target_folder_id, original_name):
        return original_name
    ext = get_extension(original_name)
    stem = original_name[: -len(ext)] if ext else original_name
    for idx in range(1, 100):
        suffix = " (copy)" if idx == 1 else f" (copy {idx})"
        candidate = f"{stem}{suffix}{ext}"
        if not repo.find_file_in_folder(user_id, target_folder_id, candidate):
            return candidate
    return f"{stem}_{uuid.uuid4().hex[:6]}{ext}"


# --- Overview ---
@router.get("/overview", response_model=DriveOverviewResponse)
async def drive_overview(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> DriveOverviewResponse:
    enforce_rate_limit(request, bucket="drive_overview", limit=120, window_seconds=60)

    def _load():
        stats = repo.get_overview_stats(user.id)
        recent = [
            _to_drive_file_item(r, storage, settings, include_urls=True)
            for r in stats["recent_files"]
        ]
        return stats, recent

    stats, recent = await run_in_threadpool(_load)
    return DriveOverviewResponse(
        total_files=stats["total_files"],
        total_folders=stats["total_folders"],
        total_snippets=stats["total_snippets"],
        storage_used_bytes=stats["storage_used_bytes"],
        max_file_bytes=settings.max_drive_file_size_bytes,
        category_counts=stats["category_counts"],
        recent_files=recent,
    )


# --- Folders ---
@router.get("/folders", response_model=List[FolderItem])
async def list_folders(
    parent_id: Optional[str] = Query(default=None),
    all_folders: bool = Query(default=False),
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> List[FolderItem]:
    rows = await run_in_threadpool(
        repo.list_folders, user.id, parent_id=parent_id, all_folders=all_folders
    )
    return [_to_folder_item(r) for r in rows]


@router.post("/folders", response_model=FolderItem, status_code=status.HTTP_201_CREATED)
async def create_folder(
    body: FolderCreateRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> FolderItem:
    enforce_rate_limit(request, bucket="drive_folder_create", limit=60, window_seconds=60)
    clean_name = validate_folder_name(body.name)

    def _create():
        if body.parent_id:
            parent = repo.get_folder(user.id, body.parent_id)
            if not parent:
                raise HTTPException(status_code=404, detail="Parent folder not found.")
        if repo.find_folder_by_name(user.id, body.parent_id, clean_name):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A folder named '{clean_name}' already exists here.",
            )
        folder = repo.create_folder(user.id, clean_name, parent_id=body.parent_id)
        repo.log_activity(
            user.id,
            action="create_folder",
            resource_type="folder",
            resource_id=folder["id"],
            resource_name=folder["name"],
        )
        return _to_folder_item(folder)

    return await run_in_threadpool(_create)


@router.patch("/folders/{folder_id}", response_model=FolderItem)
async def rename_folder(
    folder_id: str,
    body: FolderRenameRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> FolderItem:
    enforce_rate_limit(request, bucket="drive_folder_write", limit=60, window_seconds=60)
    clean_folder_id = validate_uuid(folder_id, "folder ID")
    clean_name = validate_folder_name(body.name)

    def _rename():
        existing = repo.get_folder(user.id, clean_folder_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Folder not found.")
        conflict = repo.find_folder_by_name(user.id, existing.get("parent_id"), clean_name)
        if conflict and conflict["id"] != clean_folder_id:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Another folder named '{clean_name}' already exists here.",
            )
        updated = repo.rename_folder(user.id, clean_folder_id, clean_name)
        if not updated:
            raise HTTPException(status_code=404, detail="Folder not found.")
        repo.log_activity(
            user.id,
            action="rename",
            resource_type="folder",
            resource_id=clean_folder_id,
            resource_name=clean_name,
            details={"old_name": existing["name"]},
        )
        return _to_folder_item(updated)

    return await run_in_threadpool(_rename)


@router.delete("/folders/{folder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_folder(
    folder_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
) -> Response:
    enforce_rate_limit(request, bucket="drive_folder_write", limit=60, window_seconds=60)
    clean_folder_id = validate_uuid(folder_id, "folder ID")

    def _delete():
        folder = repo.get_folder(user.id, clean_folder_id)
        if not folder:
            raise HTTPException(status_code=404, detail="Folder not found.")
        folder_ids = repo.get_descendant_folder_ids(user.id, clean_folder_id)
        files = repo.list_files_in_folders(user.id, folder_ids)
        paths = [f["storage_path"] for f in files]
        if paths:
            storage.delete_paths(paths)
        repo.delete_folder(user.id, clean_folder_id)
        repo.log_activity(
            user.id,
            action="delete_folder",
            resource_type="folder",
            resource_id=clean_folder_id,
            resource_name=folder["name"],
            details={"deleted_files": len(files)},
        )

    await run_in_threadpool(_delete)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


MAX_ZIP_TOTAL_BYTES = 100 * 1024 * 1024  # 100 MB safety cap for in-memory ZIP builds


def build_folder_zip_bytes(
    repo: SupabaseDriveRepository,
    storage: SupabaseStorageService,
    user_id: str,
    root_folder: dict,
) -> bytes:
    all_folders = {f["id"]: f for f in repo.list_folders(user_id, all_folders=True)}
    descendant_ids = repo.get_descendant_folder_ids(user_id, root_folder["id"])

    def _rel_dir(fid: str) -> str:
        parts = []
        curr = fid
        while curr and curr in all_folders:
            node = all_folders[curr]
            parts.append(node["name"])
            if curr == root_folder["id"]:
                break
            curr = node.get("parent_id")
        return "/".join(reversed(parts))

    files = repo.list_files_in_folders(user_id, descendant_ids)
    total_size = sum(int(f.get("file_size", 0)) for f in files)
    if total_size > MAX_ZIP_TOTAL_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Folder total size exceeds the 100 MB ZIP export limit. Download large files individually.",
        )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for f in files:
            dir_prefix = _rel_dir(f["folder_id"])
            arcname = f"{dir_prefix}/{f['file_name']}" if dir_prefix else f["file_name"]
            blob = storage.download_bytes(f["storage_path"])
            zf.writestr(arcname, blob)
    return buf.getvalue()


@router.get("/folders/{folder_id}/download-zip")
async def download_folder_zip(
    folder_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
) -> Response:
    enforce_rate_limit(request, bucket="drive_zip", limit=15, window_seconds=60)
    clean_folder_id = validate_uuid(folder_id, "folder ID")

    def _build():
        with rate_limiter.limit_concurrency("drive_zip", get_client_ip(request), max_concurrent=2):
            folder = repo.get_folder(user.id, clean_folder_id)
            if not folder:
                raise HTTPException(status_code=404, detail="Folder not found.")
            zip_bytes = build_folder_zip_bytes(repo, storage, user.id, folder)
            repo.log_activity(
                user.id,
                action="download",
                resource_type="folder",
                resource_id=clean_folder_id,
                resource_name=f"{folder['name']}.zip",
            )
            return folder["name"], zip_bytes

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


# --- Files ---
@router.get("/files", response_model=DriveFileListResponse)
async def list_files(
    request: Request,
    folder_id: Optional[str] = Query(default=None),
    scope: str = Query(default="folder", pattern="^(folder|all)$"),
    category: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None, max_length=100),
    sort_by: str = Query(default="created_at", pattern="^(created_at|file_name|file_size|updated_at)$"),
    sort_dir: str = Query(default="desc", pattern="^(asc|desc)$"),
    limit: int = Query(default=24, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> DriveFileListResponse:
    enforce_rate_limit(request, bucket="drive_files_list", limit=120, window_seconds=60)
    clean_folder_id = validate_uuid(folder_id, "folder ID") if folder_id else None

    def _fetch():
        filter_folder = scope == "folder" and not category and not (search and search.strip())
        rows, total = repo.list_files(
            user.id,
            folder_id=clean_folder_id,
            filter_folder=filter_folder,
            category=category,
            search=search,
            sort_by=sort_by,
            sort_dir=sort_dir,
            limit=limit,
            offset=offset,
        )
        items = [_to_drive_file_item(r, storage, settings, include_urls=True) for r in rows]
        return items, total

    items, total = await run_in_threadpool(_fetch)
    return DriveFileListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
    )


@router.post("/files/prepare", response_model=DriveUploadPrepareResponse)
async def prepare_drive_upload(
    body: DriveUploadPrepareRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> DriveUploadPrepareResponse:
    enforce_rate_limit(request, bucket="drive_upload", limit=120, window_seconds=60)
    if body.file_size > settings.max_drive_file_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="File exceeds the 50 MB per-file upload limit.",
        )

    raw_filename = body.file_name or "file"
    rel_segments: List[str] = []
    if body.relative_path:
        normalized_rel = body.relative_path.replace("\\", "/").strip("/")
        parts = [p for p in normalized_rel.split("/") if p]
        if len(parts) > 1:
            rel_segments = [validate_folder_name(seg) for seg in parts[:-1]]
            raw_filename = parts[-1]
        elif len(parts) == 1:
            raw_filename = parts[0]

    safe_name = sanitize_filename(raw_filename)
    safe_mime, category = validate_drive_upload(
        filename=safe_name,
        claimed_mime=body.mime_type,
        payload_bytes=b"",
        verify_magic=False,
    )
    clean_folder_id = validate_uuid(body.folder_id, "folder ID") if body.folder_id else None

    def _prepare() -> DriveUploadPrepareResponse:
        target_folder_id = clean_folder_id
        if target_folder_id and not repo.get_folder(user.id, target_folder_id):
            raise HTTPException(status_code=404, detail="Target folder not found.")
        if rel_segments:
            target_folder_id = repo.ensure_folder_path(
                user.id, rel_segments, base_parent_id=target_folder_id
            )

        existing = repo.find_file_in_folder(user.id, target_folder_id, safe_name)
        final_name = safe_name
        if existing:
            if body.on_duplicate == "rename":
                final_name = _unique_copy_name(repo, user.id, target_folder_id, safe_name)
            else:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"A file named '{safe_name}' already exists in this folder.",
                )

        file_id = str(uuid.uuid4())
        storage_dir = CATEGORY_TO_STORAGE_DIR.get(category, "other")
        nested_prefix = "/".join(rel_segments) + "/" if rel_segments else ""
        storage_path = f"{user.id}/{storage_dir}/{nested_prefix}{file_id}_{final_name}"
        signed_upload_url = storage.create_signed_upload_url(storage_path)
        confirm_token = create_drive_confirm_token(
            {
                "file_id": file_id,
                "user_id": user.id,
                "folder_id": target_folder_id,
                "file_name": final_name,
                "claimed_mime": safe_mime,
                "category": category,
                "file_size": body.file_size,
                "storage_path": storage_path,
            },
            secret=settings.pad_token_secret,
        )
        return DriveUploadPrepareResponse(
            file_id=file_id,
            bucket=settings.supabase_storage_bucket,
            storage_path=storage_path,
            safe_name=final_name,
            safe_mime=safe_mime,
            category=category,
            folder_id=target_folder_id,
            signed_upload_url=signed_upload_url,
            confirm_token=confirm_token,
        )

    return await run_in_threadpool(_prepare)


@router.post("/files/confirm", response_model=DriveFileItem, status_code=status.HTTP_201_CREATED)
async def confirm_drive_upload(
    body: DriveUploadConfirmRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> DriveFileItem:
    enforce_rate_limit(request, bucket="drive_upload", limit=120, window_seconds=60)
    payload = verify_drive_confirm_token(
        body.confirm_token, user_id=user.id, secret=settings.pad_token_secret
    )
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid or expired upload confirmation token.",
        )

    storage_path = str(payload["storage_path"])
    file_name = str(payload["file_name"])
    claimed_mime = str(payload["claimed_mime"])
    expected_size = int(payload["file_size"])
    client_sha = (body.sha256 or "").strip().lower()
    valid_sha = len(client_sha) == 64 and all(c in "0123456789abcdef" for c in client_sha)

    def _confirm() -> DriveFileItem:
        try:
            object_size, header_bytes = storage.inspect_uploaded_object(storage_path)
        except Exception as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Uploaded object was not found in Supabase Storage bucket snippa-files.",
            ) from exc

        try:
            if object_size > settings.max_drive_file_size_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="File exceeds the 50 MB per-file upload limit.",
                )
            if object_size != expected_size:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Uploaded file size mismatch in storage.",
                )

            if valid_sha and object_size > 1_048_576:
                validation_bytes = header_bytes
                sha256_hex = client_sha
            else:
                raw_bytes = storage.download_bytes(storage_path)
                validation_bytes = raw_bytes
                sha256_hex = compute_sha256(raw_bytes)

            safe_mime, category = validate_drive_upload(
                filename=file_name,
                claimed_mime=claimed_mime,
                payload_bytes=validation_bytes,
            )

            created = repo.create_file({
                "id": str(payload["file_id"]),
                "user_id": user.id,
                "folder_id": payload.get("folder_id"),
                "file_name": file_name,
                "mime_type": safe_mime,
                "category": category,
                "file_size": object_size,
                "storage_path": storage_path,
                "sha256": sha256_hex,
            })
        except Exception:
            storage.delete_paths([storage_path])
            raise

        repo.log_activity(
            user.id,
            action="upload",
            resource_type="file",
            resource_id=created["id"],
            resource_name=created["file_name"],
            details={"category": category, "file_size": object_size, "folder_id": payload.get("folder_id")},
        )
        return _to_drive_file_item(created, storage, settings, include_urls=True)

    return await run_in_threadpool(_confirm)


@router.post("/files", response_model=DriveFileItem, status_code=status.HTTP_201_CREATED)
async def upload_file(
    request: Request,
    file: UploadFile = File(...),
    folder_id: Optional[str] = Form(default=None),
    relative_path: Optional[str] = Form(default=None),
    on_duplicate: str = Form(default="reject"),
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> DriveFileItem:
    enforce_rate_limit(request, bucket="drive_upload", limit=120, window_seconds=60)
    raw_bytes = await _read_bounded(file, settings.max_drive_file_size_bytes)

    raw_filename = file.filename or "file"
    rel_segments: List[str] = []
    if relative_path:
        normalized_rel = relative_path.replace("\\", "/").strip("/")
        parts = [p for p in normalized_rel.split("/") if p]
        if len(parts) > 1:
            rel_segments = [validate_folder_name(seg) for seg in parts[:-1]]
            raw_filename = parts[-1]
        elif len(parts) == 1:
            raw_filename = parts[0]

    safe_name = sanitize_filename(raw_filename)
    safe_mime, category = validate_drive_upload(
        filename=safe_name,
        claimed_mime=file.content_type,
        payload_bytes=raw_bytes,
    )
    sha256_hex = await run_in_threadpool(compute_sha256, raw_bytes)

    def _persist() -> DriveFileItem:
        target_folder_id = folder_id or None
        if target_folder_id:
            if not repo.get_folder(user.id, target_folder_id):
                raise HTTPException(status_code=404, detail="Target folder not found.")

        if rel_segments:
            target_folder_id = repo.ensure_folder_path(
                user.id, rel_segments, base_parent_id=target_folder_id
            )

        existing = repo.find_file_in_folder(user.id, target_folder_id, safe_name)
        final_name = safe_name
        if existing:
            if on_duplicate == "rename":
                final_name = _unique_copy_name(repo, user.id, target_folder_id, safe_name)
            else:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"A file named '{safe_name}' already exists in this folder.",
                )

        file_id = str(uuid.uuid4())
        storage_dir = CATEGORY_TO_STORAGE_DIR.get(category, "other")
        nested_prefix = "/".join(rel_segments) + "/" if rel_segments else ""
        storage_path = f"{user.id}/{storage_dir}/{nested_prefix}{file_id}_{final_name}"
        storage.upload_bytes(storage_path, raw_bytes, content_type=safe_mime)
        try:
            created = repo.create_file({
                "id": file_id,
                "user_id": user.id,
                "folder_id": target_folder_id,
                "file_name": final_name,
                "mime_type": safe_mime,
                "category": category,
                "file_size": len(raw_bytes),
                "storage_path": storage_path,
                "sha256": sha256_hex,
            })
        except Exception:
            storage.delete_paths([storage_path])
            raise

        repo.log_activity(
            user.id,
            action="upload",
            resource_type="file",
            resource_id=created["id"],
            resource_name=created["file_name"],
            details={"category": category, "file_size": len(raw_bytes), "folder_id": target_folder_id},
        )
        return _to_drive_file_item(created, storage, settings, include_urls=True)

    return await run_in_threadpool(_persist)


@router.get("/files/{file_id}/url")
async def get_file_signed_urls(
    file_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> dict:
    enforce_rate_limit(request, bucket="drive_file_url", limit=120, window_seconds=60)
    clean_file_id = validate_uuid(file_id, "file ID")

    def _sign():
        record = repo.get_file(user.id, clean_file_id)
        if not record:
            raise HTTPException(status_code=404, detail="File not found.")
        item = _to_drive_file_item(record, storage, settings, include_urls=True)
        return {"preview_url": item.preview_url, "download_url": item.download_url}

    return await run_in_threadpool(_sign)


@router.post("/files/{file_id}/move", response_model=DriveFileItem)
async def move_file(
    file_id: str,
    body: FileMoveOrCopyRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> DriveFileItem:
    enforce_rate_limit(request, bucket="drive_file_write", limit=60, window_seconds=60)
    clean_file_id = validate_uuid(file_id, "file ID")
    target_id = validate_uuid(body.target_folder_id, "target folder ID") if body.target_folder_id else None

    def _move():
        record = repo.get_file(user.id, clean_file_id)
        if not record:
            raise HTTPException(status_code=404, detail="File not found.")
        if target_id:
            if not repo.get_folder(user.id, target_id):
                raise HTTPException(status_code=404, detail="Destination folder not found.")
        if record.get("folder_id") == target_id:
            return _to_drive_file_item(record, storage, settings)
        conflict = repo.find_file_in_folder(user.id, target_id, record["file_name"])
        if conflict:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"A file named '{record['file_name']}' already exists in the destination folder.",
            )
        updated = repo.update_file_folder(user.id, clean_file_id, target_id)
        if not updated:
            raise HTTPException(status_code=404, detail="File not found.")
        repo.log_activity(
            user.id,
            action="move",
            resource_type="file",
            resource_id=clean_file_id,
            resource_name=updated["file_name"],
            details={"target_folder_id": target_id},
        )
        return _to_drive_file_item(updated, storage, settings)

    return await run_in_threadpool(_move)


@router.post("/files/{file_id}/copy", response_model=DriveFileItem, status_code=status.HTTP_201_CREATED)
async def copy_file(
    file_id: str,
    body: FileMoveOrCopyRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> DriveFileItem:
    enforce_rate_limit(request, bucket="drive_file_write", limit=40, window_seconds=60)
    clean_file_id = validate_uuid(file_id, "file ID")
    target_id = validate_uuid(body.target_folder_id, "target folder ID") if body.target_folder_id else None

    def _copy():
        record = repo.get_file(user.id, clean_file_id)
        if not record:
            raise HTTPException(status_code=404, detail="File not found.")
        if target_id:
            if not repo.get_folder(user.id, target_id):
                raise HTTPException(status_code=404, detail="Destination folder not found.")

        copy_name = _unique_copy_name(repo, user.id, target_id, record["file_name"])
        new_id = str(uuid.uuid4())
        storage_dir = CATEGORY_TO_STORAGE_DIR.get(record["category"], "other")
        new_path = f"{user.id}/{storage_dir}/{new_id}_{copy_name}"
        storage.copy_object(record["storage_path"], new_path)
        try:
            created = repo.create_file({
                "id": new_id,
                "user_id": user.id,
                "folder_id": target_id,
                "file_name": copy_name,
                "mime_type": record["mime_type"],
                "category": record["category"],
                "file_size": record["file_size"],
                "storage_path": new_path,
                "sha256": record["sha256"],
            })
        except Exception:
            storage.delete_paths([new_path])
            raise

        repo.log_activity(
            user.id,
            action="copy",
            resource_type="file",
            resource_id=created["id"],
            resource_name=created["file_name"],
            details={"source_file_id": clean_file_id, "target_folder_id": target_id},
        )
        return _to_drive_file_item(created, storage, settings)

    return await run_in_threadpool(_copy)


@router.delete("/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_file(
    file_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
) -> Response:
    enforce_rate_limit(request, bucket="drive_file_write", limit=60, window_seconds=60)
    clean_file_id = validate_uuid(file_id, "file ID")

    def _delete():
        record = repo.get_file(user.id, clean_file_id)
        if not record:
            raise HTTPException(status_code=404, detail="File not found.")
        storage.delete_paths([record["storage_path"]])
        repo.delete_file(user.id, clean_file_id)
        repo.log_activity(
            user.id,
            action="delete",
            resource_type="file",
            resource_id=clean_file_id,
            resource_name=record["file_name"],
        )

    await run_in_threadpool(_delete)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Text Snippets ---
@router.get("/snippets", response_model=List[TextSnippetItem])
async def list_snippets(
    request: Request,
    folder_id: Optional[str] = Query(default=None),
    filter_folder: bool = Query(default=False),
    search: Optional[str] = Query(default=None, max_length=100),
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> List[TextSnippetItem]:
    enforce_rate_limit(request, bucket="drive_snippets_read", limit=120, window_seconds=60)
    clean_folder_id = validate_uuid(folder_id, "folder ID") if folder_id else None
    rows = await run_in_threadpool(
        repo.list_snippets,
        user.id,
        folder_id=clean_folder_id,
        filter_folder=filter_folder,
        search=search,
    )
    return [_to_snippet_item(r) for r in rows]


@router.post("/snippets", response_model=TextSnippetItem, status_code=status.HTTP_201_CREATED)
async def create_snippet(
    body: TextSnippetCreateRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> TextSnippetItem:
    enforce_rate_limit(request, bucket="drive_snippets_write", limit=60, window_seconds=60)
    clean_folder_id = validate_uuid(body.folder_id, "folder ID") if body.folder_id else None

    def _create():
        if clean_folder_id and not repo.get_folder(user.id, clean_folder_id):
            raise HTTPException(status_code=404, detail="Folder not found.")
        title = body.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="Title is required.")
        created = repo.create_snippet(user.id, title, body.content, folder_id=clean_folder_id)
        repo.log_activity(
            user.id,
            action="create_snippet",
            resource_type="snippet",
            resource_id=created["id"],
            resource_name=created["title"],
        )
        return _to_snippet_item(created)

    return await run_in_threadpool(_create)


@router.patch("/snippets/{snippet_id}", response_model=TextSnippetItem)
async def update_snippet(
    snippet_id: str,
    body: TextSnippetUpdateRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> TextSnippetItem:
    enforce_rate_limit(request, bucket="drive_snippets_write", limit=60, window_seconds=60)
    clean_snippet_id = validate_uuid(snippet_id, "snippet ID")
    clean_folder_id = validate_uuid(body.folder_id, "folder ID") if body.folder_id else None

    def _update():
        existing = repo.get_snippet(user.id, clean_snippet_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Text snippet not found.")
        updates: Dict[str, object] = {}
        if body.title is not None:
            updates["title"] = body.title.strip()
        if body.content is not None:
            updates["content"] = body.content
        if body.folder_id is not None:
            if clean_folder_id and not repo.get_folder(user.id, clean_folder_id):
                raise HTTPException(status_code=404, detail="Folder not found.")
            updates["folder_id"] = clean_folder_id or None
        updated = repo.update_snippet(user.id, clean_snippet_id, updates)
        if not updated:
            raise HTTPException(status_code=404, detail="Text snippet not found.")
        return _to_snippet_item(updated)

    return await run_in_threadpool(_update)


@router.delete("/snippets/{snippet_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_snippet(
    snippet_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> Response:
    enforce_rate_limit(request, bucket="drive_snippets_write", limit=60, window_seconds=60)
    clean_snippet_id = validate_uuid(snippet_id, "snippet ID")

    def _delete():
        existing = repo.get_snippet(user.id, clean_snippet_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Text snippet not found.")
        repo.delete_snippet(user.id, clean_snippet_id)
        repo.log_activity(
            user.id,
            action="delete",
            resource_type="snippet",
            resource_id=clean_snippet_id,
            resource_name=existing["title"],
        )

    await run_in_threadpool(_delete)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# --- Shared Links ---
@router.get("/shares", response_model=List[SharedLinkItem])
async def list_shares(
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> List[SharedLinkItem]:
    enforce_rate_limit(request, bucket="drive_shares_list", limit=60, window_seconds=60)

    def _list():
        rows = repo.list_shared_links(user.id)
        file_ids = [r["file_id"] for r in rows if r.get("file_id")]
        folder_ids = [r["folder_id"] for r in rows if r.get("folder_id")]
        snippet_ids = [r["snippet_id"] for r in rows if r.get("snippet_id")]

        files_map = repo.get_files_by_ids(user.id, file_ids)
        folders_map = repo.get_folders_by_ids(user.id, folder_ids)
        snippets_map = repo.get_snippets_by_ids(user.id, snippet_ids)

        items: List[SharedLinkItem] = []
        for r in rows:
            name = None
            if r.get("file_id"):
                f = files_map.get(r["file_id"])
                name = f["file_name"] if f else "Deleted file"
            elif r.get("folder_id"):
                fld = folders_map.get(r["folder_id"])
                name = fld["name"] if fld else "Deleted folder"
            elif r.get("snippet_id"):
                sn = snippets_map.get(r["snippet_id"])
                name = sn["title"] if sn else "Deleted snippet"
            items.append(
                SharedLinkItem(
                    id=r["id"],
                    token=r["token"],
                    resource_type=r["resource_type"],
                    file_id=r.get("file_id"),
                    folder_id=r.get("folder_id"),
                    snippet_id=r.get("snippet_id"),
                    resource_name=name,
                    protected=bool(r.get("password_hash")),
                    expires_at=parse_iso(r["expires_at"]) if r.get("expires_at") else None,
                    revoked_at=parse_iso(r["revoked_at"]) if r.get("revoked_at") else None,
                    access_count=int(r["access_count"]),
                    created_at=parse_iso(r["created_at"]),
                )
            )
        return items

    return await run_in_threadpool(_list)


@router.post("/shares", response_model=SharedLinkItem, status_code=status.HTTP_201_CREATED)
async def create_share_link(
    body: SharedLinkCreateRequest,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> SharedLinkItem:
    enforce_rate_limit(request, bucket="drive_shares_write", limit=40, window_seconds=60)
    clean_resource_id = validate_uuid(body.resource_id, "resource ID")

    def _create():
        target_name = ""
        record = {
            "user_id": user.id,
            "token": secrets.token_urlsafe(18),
            "resource_type": body.resource_type,
            "file_id": None,
            "folder_id": None,
            "snippet_id": None,
            "password_hash": hash_password(body.password) if body.password else None,
            "expires_at": (
                (utc_now() + timedelta(hours=body.expires_in_hours)).isoformat()
                if body.expires_in_hours
                else None
            ),
        }
        if body.resource_type == "file":
            f = repo.get_file(user.id, clean_resource_id)
            if not f:
                raise HTTPException(status_code=404, detail="File not found.")
            record["file_id"] = f["id"]
            target_name = f["file_name"]
        elif body.resource_type == "folder":
            fld = repo.get_folder(user.id, clean_resource_id)
            if not fld:
                raise HTTPException(status_code=404, detail="Folder not found.")
            record["folder_id"] = fld["id"]
            target_name = fld["name"]
        else:
            sn = repo.get_snippet(user.id, clean_resource_id)
            if not sn:
                raise HTTPException(status_code=404, detail="Text snippet not found.")
            record["snippet_id"] = sn["id"]
            target_name = sn["title"]

        created = repo.create_shared_link(record)
        repo.log_activity(
            user.id,
            action="share",
            resource_type=body.resource_type,
            resource_id=clean_resource_id,
            resource_name=target_name,
            details={"expires_in_hours": body.expires_in_hours, "protected": bool(body.password)},
        )
        return SharedLinkItem(
            id=created["id"],
            token=created["token"],
            resource_type=created["resource_type"],
            file_id=created.get("file_id"),
            folder_id=created.get("folder_id"),
            snippet_id=created.get("snippet_id"),
            resource_name=target_name,
            protected=bool(created.get("password_hash")),
            expires_at=parse_iso(created["expires_at"]) if created.get("expires_at") else None,
            revoked_at=None,
            access_count=0,
            created_at=parse_iso(created["created_at"]),
        )

    return await run_in_threadpool(_create)


@router.post("/shares/{share_id}/revoke", response_model=SharedLinkItem)
async def revoke_share_link(
    share_id: str,
    request: Request,
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> SharedLinkItem:
    enforce_rate_limit(request, bucket="drive_shares_write", limit=40, window_seconds=60)
    clean_share_id = validate_uuid(share_id, "share ID")

    def _revoke():
        existing = repo.get_shared_link_by_id(user.id, clean_share_id)
        if not existing:
            raise HTTPException(status_code=404, detail="Share link not found.")
        updated = repo.revoke_shared_link(user.id, clean_share_id)
        if not updated:
            raise HTTPException(status_code=404, detail="Share link not found.")
        repo.log_activity(
            user.id,
            action="revoke_share",
            resource_type="share",
            resource_id=clean_share_id,
            resource_name=existing["token"],
        )
        return SharedLinkItem(
            id=updated["id"],
            token=updated["token"],
            resource_type=updated["resource_type"],
            file_id=updated.get("file_id"),
            folder_id=updated.get("folder_id"),
            snippet_id=updated.get("snippet_id"),
            protected=bool(updated.get("password_hash")),
            expires_at=parse_iso(updated["expires_at"]) if updated.get("expires_at") else None,
            revoked_at=parse_iso(updated["revoked_at"]) if updated.get("revoked_at") else None,
            access_count=int(updated["access_count"]),
            created_at=parse_iso(updated["created_at"]),
        )

    return await run_in_threadpool(_revoke)


# --- Activity Log ---
@router.get("/activity", response_model=List[ActivityItem])
async def list_activity(
    request: Request,
    limit: int = Query(default=30, ge=1, le=100),
    user: AuthenticatedUser = Depends(get_current_user),
    repo: SupabaseDriveRepository = Depends(get_drive_repo),
) -> List[ActivityItem]:
    enforce_rate_limit(request, bucket="drive_activity", limit=60, window_seconds=60)
    rows = await run_in_threadpool(repo.list_activity, user.id, limit=limit)
    return [
        ActivityItem(
            id=r["id"],
            action=r["action"],
            resource_type=r["resource_type"],
            resource_id=r.get("resource_id"),
            resource_name=r["resource_name"],
            details=r.get("details") or {},
            created_at=parse_iso(r["created_at"]),
        )
        for r in rows
    ]
