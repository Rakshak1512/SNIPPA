import uuid
from typing import List, Optional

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
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.database import SupabasePadRepository, parse_iso, utc_now
from app.dependencies import (
    get_pad_repo,
    get_storage_service,
    require_unlocked_active_pad,
)
from app.models import PadFileItem, PadFileListResponse
from app.rate_limit import enforce_rate_limit
from app.security import (
    ACTIVE_DANGEROUS_EXTENSIONS,
    build_content_disposition,
    classify_and_validate_file,
    create_download_token,
    create_upload_confirm_token,
    get_extension,
    sanitize_filename,
    verify_download_token,
    verify_upload_confirm_token,
)
from app.services.compression import safe_gunzip, validate_uploaded_payload
from app.services.realtime import realtime_hub
from app.services.storage import SupabaseStorageService

router = APIRouter(tags=["files"])


async def _read_upload_bounded(upload: UploadFile, max_bytes: int) -> bytes:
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
                detail="File exceeds the 10 MB per-file limit.",
            )
        chunks.append(chunk)
    return b"".join(chunks)


def _to_file_item(
    row: dict,
    storage: SupabaseStorageService,
    settings: Settings,
) -> PadFileItem:
    expires_dt = parse_iso(row["expires_at"])
    dl_token, _ = create_download_token(
        file_id=row["id"],
        pad_id=row["pad_id"],
        disposition="attachment",
        ttl_seconds=settings.signed_url_ttl_seconds,
        expires_at_ts=expires_dt.timestamp(),
        secret=settings.pad_token_secret,
    )
    preview_url: Optional[str] = None
    if row.get("is_image") and not row.get("is_compressed"):
        ttl = max(1, min(settings.signed_url_ttl_seconds, int(expires_dt.timestamp() - utc_now().timestamp())))
        preview_url = storage.create_signed_url(row["storage_path"], expires_in=ttl)

    return PadFileItem(
        id=row["id"],
        original_filename=row["original_filename"],
        mime_type=row["mime_type"],
        is_image=bool(row["is_image"]),
        is_compressed=bool(row["is_compressed"]),
        original_size=int(row["original_size"]),
        stored_size=int(row["stored_size"]),
        sha256=row["sha256"],
        created_at=parse_iso(row["created_at"]),
        expires_at=expires_dt,
        preview_url=preview_url,
        download_url=f"/api/files/{row['id']}/download?token={dl_token}",
    )


def _to_file_items(
    rows: List[dict],
    storage: SupabaseStorageService,
    settings: Settings,
) -> List[PadFileItem]:
    now_ts = utc_now().timestamp()
    image_rows = [r for r in rows if r.get("is_image") and not r.get("is_compressed")]
    signed_map: dict = {}
    if image_rows:
        ttls = [max(1, min(settings.signed_url_ttl_seconds, int(parse_iso(r["expires_at"]).timestamp() - now_ts))) for r in image_rows]
        batch_ttl = min(ttls)
        signed_map = storage.create_signed_urls([r["storage_path"] for r in image_rows], expires_in=batch_ttl)

    items: List[PadFileItem] = []
    for row in rows:
        expires_dt = parse_iso(row["expires_at"])
        dl_token, _ = create_download_token(
            file_id=row["id"],
            pad_id=row["pad_id"],
            disposition="attachment",
            ttl_seconds=settings.signed_url_ttl_seconds,
            expires_at_ts=expires_dt.timestamp(),
            secret=settings.pad_token_secret,
        )
        preview_url = (
            signed_map.get(row["storage_path"])
            if row.get("is_image") and not row.get("is_compressed")
            else None
        )
        items.append(
            PadFileItem(
                id=row["id"],
                original_filename=row["original_filename"],
                mime_type=row["mime_type"],
                is_image=bool(row["is_image"]),
                is_compressed=bool(row["is_compressed"]),
                original_size=int(row["original_size"]),
                stored_size=int(row["stored_size"]),
                sha256=row["sha256"],
                created_at=parse_iso(row["created_at"]),
                expires_at=expires_dt,
                preview_url=preview_url,
                download_url=f"/api/files/{row['id']}/download?token={dl_token}",
            )
        )
    return items


@router.get("/api/pads/{slug}/files", response_model=PadFileListResponse)
async def list_pad_files(
    slug: str,
    request: Request,
    response: Response,
    limit: int = Query(default=12, ge=1, le=50),
    offset: int = Query(default=0, ge=0),
    repo: SupabasePadRepository = Depends(get_pad_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> PadFileListResponse:
    enforce_rate_limit(request, bucket="list_files", limit=120, window_seconds=60)
    pad = await run_in_threadpool(
        require_unlocked_active_pad, slug, request, repo, settings
    )

    def _fetch():
        rows, total = repo.list_pad_files(pad["id"], limit=limit, offset=offset)
        # Skip extra DB round-trip when the returned page already holds every file in the pad
        if offset == 0 and len(rows) >= total:
            used = sum(int(r["stored_size"]) for r in rows)
        else:
            used = repo.get_pad_used_bytes(pad["id"])
        items = _to_file_items(rows, storage, settings)
        return items, total, used

    items, total, used_bytes = await run_in_threadpool(_fetch)
    response.headers["Cache-Control"] = "no-store"
    return PadFileListResponse(
        items=items,
        total=total,
        limit=limit,
        offset=offset,
        has_more=(offset + len(items)) < total,
        used_bytes=used_bytes,
        max_pad_bytes=settings.max_pad_size_bytes,
    )


class SignedUploadInitRequest(BaseModel):
    filename: str = Field(..., min_length=1, max_length=255)
    mime_type: Optional[str] = Field(default="application/octet-stream", max_length=150)
    is_compressed: bool = False
    stored_size: int = Field(..., ge=0)
    original_size: int = Field(..., ge=0)
    source_size: Optional[int] = Field(default=None, ge=0)


class SignedUploadInitResponse(BaseModel):
    upload_url: Optional[str] = None
    content_type: str
    confirm_token: str


class SignedUploadConfirmRequest(BaseModel):
    confirm_token: str = Field(..., min_length=10)
    sha256: Optional[str] = Field(default=None, max_length=64)


@router.post("/api/pads/{slug}/files/upload-url", response_model=SignedUploadInitResponse)
async def prepare_signed_pad_upload(
    slug: str,
    body: SignedUploadInitRequest,
    request: Request,
    repo: SupabasePadRepository = Depends(get_pad_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> SignedUploadInitResponse:
    enforce_rate_limit(request, bucket="upload_file", limit=40, window_seconds=60)
    pad = await run_in_threadpool(require_unlocked_active_pad, slug, request, repo, settings)

    if body.stored_size > settings.max_file_size_bytes or body.original_size > settings.max_file_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="File exceeds the 10 MB per-file limit.",
        )

    used_bytes = await run_in_threadpool(repo.get_pad_used_bytes, pad["id"])
    if used_bytes + body.stored_size > settings.max_pad_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Pad storage limit of 50 MB would be exceeded.",
        )

    safe_name = sanitize_filename(body.filename)
    file_id = str(uuid.uuid4())
    ext = get_extension(safe_name)
    storage_ext = ".gz" if body.is_compressed else (ext if len(ext) <= 12 else "")
    storage_path = f"{pad['id']}/{file_id}{storage_ext}"
    # Use a universally bucket-accepted raw content type on Storage PUT; safe MIME is enforced in pad_files metadata
    upload_content_type = "application/gzip" if body.is_compressed else "application/octet-stream"

    upload_url = await run_in_threadpool(storage.create_signed_upload_url, storage_path)
    confirm_token = create_upload_confirm_token(
        {
            "file_id": file_id,
            "pad_id": pad["id"],
            "storage_path": storage_path,
            "safe_name": safe_name,
            "claimed_mime": body.mime_type or "application/octet-stream",
            "is_compressed": body.is_compressed,
            "stored_size": body.stored_size,
            "original_size": body.original_size,
            "source_size": body.source_size,
        },
        secret=settings.pad_token_secret,
    )
    return SignedUploadInitResponse(
        upload_url=upload_url,
        content_type=upload_content_type,
        confirm_token=confirm_token,
    )


@router.post("/api/pads/{slug}/files/confirm", response_model=PadFileItem, status_code=status.HTTP_201_CREATED)
async def confirm_signed_pad_upload(
    slug: str,
    body: SignedUploadConfirmRequest,
    request: Request,
    repo: SupabasePadRepository = Depends(get_pad_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> PadFileItem:
    enforce_rate_limit(request, bucket="upload_file", limit=40, window_seconds=60)
    pad = await run_in_threadpool(require_unlocked_active_pad, slug, request, repo, settings)
    payload = verify_upload_confirm_token(body.confirm_token, pad_id=pad["id"], secret=settings.pad_token_secret)
    if not payload:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid or expired upload confirmation token.")

    storage_path = str(payload["storage_path"])
    is_compressed = bool(payload["is_compressed"])
    claimed_original_size = payload.get("original_size")
    claimed_stored_size = payload.get("stored_size")
    source_size = payload.get("source_size")
    client_sha256 = (body.sha256 or "").strip().lower()
    valid_client_sha = len(client_sha256) == 64 and all(c in "0123456789abcdef" for c in client_sha256)

    def _verify_and_save() -> PadFileItem:
        try:
            fast_large_uncompressed = (
                not is_compressed
                and valid_client_sha
                and claimed_stored_size is not None
                and int(claimed_stored_size) > 1_048_576
            )
            if fast_large_uncompressed:
                object_size, header_bytes = storage.inspect_uploaded_object(storage_path)
                if object_size > settings.max_file_size_bytes:
                    raise HTTPException(
                        status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                        detail="File exceeds the 10 MB per-file limit.",
                    )
                if object_size != int(claimed_stored_size):
                    raise HTTPException(
                        status_code=status.HTTP_400_BAD_REQUEST,
                        detail="Uploaded file size mismatch.",
                    )
                stored_size = object_size
                verified_original_size = object_size
                sha256_hex = client_sha256
                validation_bytes = header_bytes
            else:
                try:
                    raw_bytes = storage.download_bytes(storage_path)
                except Exception as exc:
                    raise HTTPException(status_code=400, detail="Uploaded file could not be verified in storage.") from exc
                stored_bytes, verified_original_size, sha256_hex = validate_uploaded_payload(
                    raw_bytes,
                    is_compressed,
                    claimed_original_size,
                    settings.max_file_size_bytes,
                )
                stored_size = len(stored_bytes)
                validation_bytes = stored_bytes

            recorded_original_size = verified_original_size
            if (
                not is_compressed
                and source_size is not None
                and 0 <= int(source_size) <= settings.max_pad_size_bytes
            ):
                recorded_original_size = int(source_size)

            safe_name = str(payload["safe_name"])
            safe_mime, is_image = classify_and_validate_file(
                filename=safe_name,
                claimed_mime=payload.get("claimed_mime"),
                payload_bytes=validation_bytes,
                is_compressed=is_compressed,
            )

            used_bytes = repo.get_pad_used_bytes(pad["id"])
            if used_bytes + stored_size > settings.max_pad_size_bytes:
                raise HTTPException(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    detail="Pad storage limit of 50 MB would be exceeded.",
                )

            created = repo.create_pad_file({
                "id": str(payload["file_id"]),
                "pad_id": pad["id"],
                "storage_path": storage_path,
                "original_filename": safe_name,
                "mime_type": safe_mime,
                "is_image": is_image,
                "is_compressed": is_compressed,
                "original_size": recorded_original_size,
                "stored_size": stored_size,
                "sha256": sha256_hex,
                "created_at": utc_now().isoformat(),
                "expires_at": pad["expires_at"],
            })
            return _to_file_item(created, storage, settings)
        except Exception:
            storage.delete_paths([storage_path])
            raise

    item = await run_in_threadpool(_verify_and_save)
    await realtime_hub.broadcast(
        pad["slug"],
        {
            "type": "file_added",
            "file_id": item.id,
            "client_id": request.headers.get("x-client-id"),
        },
    )
    return item


@router.post("/api/pads/{slug}/files", response_model=PadFileItem, status_code=status.HTTP_201_CREATED)
async def upload_pad_file(
    slug: str,
    request: Request,
    file: UploadFile = File(...),
    is_compressed: bool = Form(default=False),
    original_filename: Optional[str] = Form(default=None),
    original_mime: Optional[str] = Form(default=None),
    original_size: Optional[int] = Form(default=None),
    source_size: Optional[int] = Form(default=None),
    repo: SupabasePadRepository = Depends(get_pad_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> PadFileItem:
    enforce_rate_limit(request, bucket="upload_file", limit=40, window_seconds=60)
    pad = await run_in_threadpool(
        require_unlocked_active_pad, slug, request, repo, settings
    )

    raw_bytes = await _read_upload_bounded(file, settings.max_file_size_bytes)
    stored_bytes, verified_original_size, sha256_hex = await run_in_threadpool(
        validate_uploaded_payload,
        raw_bytes,
        is_compressed,
        original_size,
        settings.max_file_size_bytes,
    )

    recorded_original_size = verified_original_size
    if (
        not is_compressed
        and source_size is not None
        and 0 <= source_size <= settings.max_pad_size_bytes
    ):
        recorded_original_size = source_size

    safe_name = sanitize_filename(original_filename or file.filename)
    claimed_mime = original_mime or file.content_type
    safe_mime, is_image = classify_and_validate_file(
        filename=safe_name,
        claimed_mime=claimed_mime,
        payload_bytes=stored_bytes,
        is_compressed=is_compressed,
    )

    stored_size = len(stored_bytes)
    used_bytes = await run_in_threadpool(repo.get_pad_used_bytes, pad["id"])
    if used_bytes + stored_size > settings.max_pad_size_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail="Pad storage limit of 50 MB would be exceeded.",
        )

    file_id = str(uuid.uuid4())
    ext = get_extension(safe_name)
    storage_ext = ".gz" if is_compressed else (ext if len(ext) <= 12 else "")
    storage_path = f"{pad['id']}/{file_id}{storage_ext}"
    upload_content_type = "application/gzip" if is_compressed else safe_mime
    now_iso = utc_now().isoformat()

    def _persist() -> PadFileItem:
        storage.upload_bytes(storage_path, stored_bytes, content_type=upload_content_type)
        try:
            created = repo.create_pad_file({
                "id": file_id,
                "pad_id": pad["id"],
                "storage_path": storage_path,
                "original_filename": safe_name,
                "mime_type": safe_mime,
                "is_image": is_image,
                "is_compressed": is_compressed,
                "original_size": recorded_original_size,
                "stored_size": stored_size,
                "sha256": sha256_hex,
                "created_at": now_iso,
                "expires_at": pad["expires_at"],
            })
        except Exception:
            storage.delete_paths([storage_path])
            raise
        return _to_file_item(created, storage, settings)

    item = await run_in_threadpool(_persist)
    await realtime_hub.broadcast(
        pad["slug"],
        {
            "type": "file_added",
            "file_id": item.id,
            "client_id": request.headers.get("x-client-id"),
        },
    )
    return item


@router.get("/api/files/{file_id}/download")
async def download_file_signed(
    file_id: str,
    request: Request,
    token: str = Query(...),
    repo: SupabasePadRepository = Depends(get_pad_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> Response:
    enforce_rate_limit(request, bucket="download_file", limit=120, window_seconds=60)
    payload = verify_download_token(token, file_id=file_id, secret=settings.pad_token_secret)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Download link is invalid or has expired.",
        )

    pad_id = str(payload["pad_id"])

    def _resolve_download():
        record = repo.get_active_file(file_id, pad_id=pad_id)
        if not record:
            pad = repo.get_active_pad_by_id(pad_id)
            return ("expired" if not pad else "missing"), None, None
        expires_dt = parse_iso(record["expires_at"])
        ext = get_extension(record["original_filename"])
        # Direct signed CDN redirect for safe uncompressed files (avoids serverless proxy overhead & 4.5 MB limit)
        if not record["is_compressed"] and ext not in ACTIVE_DANGEROUS_EXTENSIONS:
            ttl = max(1, min(settings.signed_url_ttl_seconds, int(expires_dt.timestamp() - utc_now().timestamp())))
            signed_dl = storage.create_signed_url(
                record["storage_path"],
                expires_in=ttl,
                download_filename=record["original_filename"],
            )
            if signed_dl.startswith(("http://", "https://")) and not signed_dl.startswith("https://storage.example.test/"):
                return "redirect", signed_dl, None
        blob = storage.download_bytes(record["storage_path"])
        return "bytes", record, blob

    mode, data_or_url, blob = await run_in_threadpool(_resolve_download)
    if mode == "expired":
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This pad has expired and its content has been permanently deleted.",
        )
    if mode == "missing":
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found or expired.")
    if mode == "redirect":
        return RedirectResponse(
            url=str(data_or_url),
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Cache-Control": "no-store"},
        )

    record = data_or_url
    assert record is not None and blob is not None
    if record["is_compressed"]:
        output_bytes = await run_in_threadpool(safe_gunzip, blob, settings.max_file_size_bytes)
    else:
        output_bytes = blob

    filename = record["original_filename"]
    ext = get_extension(filename)
    # Never serve uploaded HTML/SVG/XML/JS with an executable/renderable MIME type
    disposition = str(payload.get("disp", "attachment"))
    is_inline_preview = (
        disposition == "inline"
        and bool(record.get("is_image"))
        and not record.get("is_compressed")
        and ext not in ACTIVE_DANGEROUS_EXTENSIONS
    )
    media_type = (
        "application/octet-stream"
        if ext in ACTIVE_DANGEROUS_EXTENSIONS
        else record["mime_type"]
    )
    headers = {
        "Content-Disposition": build_content_disposition(
            "inline" if is_inline_preview else "attachment", filename
        ),
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "default-src 'none'; sandbox",
        "Cache-Control": "no-store",
        "Content-Length": str(len(output_bytes)),
    }
    return Response(content=output_bytes, media_type=media_type, headers=headers)


@router.delete("/api/pads/{slug}/files/{file_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_pad_file(
    slug: str,
    file_id: str,
    request: Request,
    repo: SupabasePadRepository = Depends(get_pad_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> Response:
    enforce_rate_limit(request, bucket="delete_file", limit=60, window_seconds=60)
    pad = await run_in_threadpool(
        require_unlocked_active_pad, slug, request, repo, settings
    )

    def _delete() -> bool:
        record = repo.get_active_file(file_id, pad_id=pad["id"])
        if not record:
            return False
        _, failures = storage.delete_paths([record["storage_path"]])
        if failures:
            repo.enqueue_pending_deletions(failures)
        repo.delete_pad_file(file_id, pad["id"])
        return True

    deleted = await run_in_threadpool(_delete)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found.")

    await realtime_hub.broadcast(
        pad["slug"],
        {
            "type": "file_deleted",
            "file_id": file_id,
            "client_id": request.headers.get("x-client-id"),
        },
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
