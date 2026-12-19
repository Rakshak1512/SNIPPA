from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, WebSocket, WebSocketDisconnect, status
from starlette.concurrency import run_in_threadpool

from app.config import Settings, get_settings
from app.database import SupabasePadRepository, parse_iso, utc_now
from app.dependencies import (
    extract_pad_token,
    get_pad_repo,
    get_storage_service,
    require_unlocked_active_pad,
)
from app.models import (
    PadPasswordActionResponse,
    PadPasswordRemoveRequest,
    PadPasswordSetRequest,
    PadStateResponse,
    PadUnlockRequest,
    PadUpdateRequest,
    PadUpdateResponse,
)
from app.rate_limit import enforce_rate_limit, get_client_ip, rate_limiter
from app.security import (
    create_pad_token,
    hash_password,
    validate_pad_slug,
    verify_pad_token,
    verify_password,
)
from app.services.cleanup import purge_pad_and_files
from app.services.realtime import realtime_hub
from app.services.storage import SupabaseStorageService

router = APIRouter(prefix="/api/pads", tags=["pads"])


@router.get("/{slug}", response_model=PadStateResponse)
async def get_or_create_pad(
    slug: str,
    request: Request,
    response: Response,
    repo: SupabasePadRepository = Depends(get_pad_repo),
    storage: SupabaseStorageService = Depends(get_storage_service),
    settings: Settings = Depends(get_settings),
) -> PadStateResponse:
    enforce_rate_limit(request, bucket="get_pad", limit=120, window_seconds=60)
    clean_slug = validate_pad_slug(slug)

    def _load_or_create():
        existing = repo.get_pad_raw_by_slug(clean_slug)
        if existing:
            if parse_iso(existing["expires_at"]) > utc_now():
                return existing, False
            purge_pad_and_files(repo, storage, existing["id"])
        return repo.create_pad(clean_slug), True

    def _fetch_pad_and_usage():
        pad_row, is_new = _load_or_create()
        protected = bool(pad_row.get("password_hash"))
        unlocked = True
        if protected:
            token = extract_pad_token(request, clean_slug)
            unlocked = verify_pad_token(
                token,
                pad_id=pad_row["id"],
                pw_version=int(pad_row["pw_version"]),
                secret=settings.pad_token_secret,
            )
        used_bytes = 0
        file_count = 0
        if unlocked and not is_new:
            used_bytes, file_count = repo.get_pad_usage_summary(pad_row["id"])
        return pad_row, protected, unlocked, used_bytes, file_count

    pad, protected, unlocked, used_bytes, file_count = await run_in_threadpool(_fetch_pad_and_usage)

    response.headers["Cache-Control"] = "no-store"
    return PadStateResponse(
        slug=pad["slug"],
        protected=protected,
        unlocked=unlocked,
        content=pad["content"] if unlocked else None,
        version=int(pad["version"]) if unlocked else None,
        created_at=parse_iso(pad["created_at"]),
        updated_at=parse_iso(pad["updated_at"]),
        expires_at=parse_iso(pad["expires_at"]),
        used_bytes=used_bytes,
        file_count=file_count,
        max_pad_bytes=settings.max_pad_size_bytes,
        max_file_bytes=settings.max_file_size_bytes,
    )


@router.patch("/{slug}", response_model=PadUpdateResponse)
async def update_pad_text(
    slug: str,
    body: PadUpdateRequest,
    request: Request,
    repo: SupabasePadRepository = Depends(get_pad_repo),
    settings: Settings = Depends(get_settings),
) -> PadUpdateResponse:
    enforce_rate_limit(request, bucket="update_pad", limit=180, window_seconds=60)
    if len(body.content) > settings.max_text_length:
        raise HTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=f"Text exceeds maximum length of {settings.max_text_length} characters.",
        )

    pad = await run_in_threadpool(
        require_unlocked_active_pad, slug, request, repo, settings
    )

    updated, conflict = await run_in_threadpool(
        repo.update_pad_content,
        pad["id"],
        body.content,
        body.expected_version,
        body.force,
    )

    if updated is None and conflict is None:
        raise HTTPException(
            status_code=status.HTTP_410_GONE,
            detail="This pad has expired and its content has been permanently deleted.",
        )

    if conflict is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "message": "Pad was modified by another session.",
                "latest_content": conflict["content"],
                "latest_version": int(conflict["version"]),
                "updated_at": parse_iso(conflict["updated_at"]).isoformat(),
            },
        )

    assert updated is not None
    client_id = request.headers.get("x-client-id")
    await realtime_hub.broadcast(
        pad["slug"],
        {
            "type": "pad_updated",
            "content": updated["content"],
            "version": int(updated["version"]),
            "updated_at": parse_iso(updated["updated_at"]).isoformat(),
            "client_id": client_id,
        },
    )

    return PadUpdateResponse(
        slug=updated["slug"],
        content=updated["content"],
        version=int(updated["version"]),
        updated_at=parse_iso(updated["updated_at"]),
        expires_at=parse_iso(updated["expires_at"]),
    )


@router.post("/{slug}/unlock", response_model=PadPasswordActionResponse)
async def unlock_pad(
    slug: str,
    body: PadUnlockRequest,
    request: Request,
    response: Response,
    repo: SupabasePadRepository = Depends(get_pad_repo),
    settings: Settings = Depends(get_settings),
) -> PadPasswordActionResponse:
    # Strict rate limit to resist password brute-forcing
    enforce_rate_limit(request, bucket="unlock_pad", limit=10, window_seconds=60)
    clean_slug = validate_pad_slug(slug)
    pad = await run_in_threadpool(repo.get_active_pad_by_slug, clean_slug)
    if not pad:
        raw = await run_in_threadpool(repo.get_pad_raw_by_slug, clean_slug)
        if raw:
            raise HTTPException(
                status_code=status.HTTP_410_GONE,
                detail="This pad has expired and its content has been permanently deleted.",
            )
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Pad not found.")

    expires_at = parse_iso(pad["expires_at"])
    pw_hash = pad.get("password_hash")
    if not pw_hash:
        return PadPasswordActionResponse(
            slug=pad["slug"],
            protected=False,
            unlocked=True,
            expires_at=expires_at,
        )

    valid = await run_in_threadpool(verify_password, body.password, pw_hash)
    if not valid:
        rate_limiter.record_strike(get_client_ip(request))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Incorrect password.",
        )

    token = create_pad_token(
        pad_id=pad["id"],
        pw_version=int(pad["pw_version"]),
        expires_at_ts=expires_at.timestamp(),
        secret=settings.pad_token_secret,
    )
    return PadPasswordActionResponse(
        slug=pad["slug"],
        protected=True,
        unlocked=True,
        access_token=token,
        expires_at=expires_at,
    )


@router.post("/{slug}/password", response_model=PadPasswordActionResponse)
async def set_or_change_password(
    slug: str,
    body: PadPasswordSetRequest,
    request: Request,
    response: Response,
    repo: SupabasePadRepository = Depends(get_pad_repo),
    settings: Settings = Depends(get_settings),
) -> PadPasswordActionResponse:
    enforce_rate_limit(request, bucket="set_password", limit=15, window_seconds=60)
    pad = await run_in_threadpool(
        require_unlocked_active_pad, slug, request, repo, settings
    )

    if pad.get("password_hash"):
        if not body.current_password or not await run_in_threadpool(
            verify_password, body.current_password, pad["password_hash"]
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is required and must match.",
            )

    new_hash = await run_in_threadpool(hash_password, body.password)
    new_pw_version = int(pad["pw_version"]) + 1
    updated = await run_in_threadpool(
        repo.set_pad_password, pad["id"], new_hash, new_pw_version
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="This pad has expired.")

    expires_at = parse_iso(updated["expires_at"])
    token = create_pad_token(
        pad_id=updated["id"],
        pw_version=new_pw_version,
        expires_at_ts=expires_at.timestamp(),
        secret=settings.pad_token_secret,
    )
    await realtime_hub.broadcast(
        updated["slug"],
        {"type": "pad_locked", "pw_version": new_pw_version, "client_id": request.headers.get("x-client-id")},
    )
    return PadPasswordActionResponse(
        slug=updated["slug"],
        protected=True,
        unlocked=True,
        access_token=token,
        expires_at=expires_at,
    )


@router.delete("/{slug}/password", response_model=PadPasswordActionResponse)
async def remove_password(
    slug: str,
    body: PadPasswordRemoveRequest,
    request: Request,
    response: Response,
    repo: SupabasePadRepository = Depends(get_pad_repo),
    settings: Settings = Depends(get_settings),
) -> PadPasswordActionResponse:
    enforce_rate_limit(request, bucket="remove_password", limit=15, window_seconds=60)
    pad = await run_in_threadpool(
        require_unlocked_active_pad, slug, request, repo, settings
    )

    if pad.get("password_hash"):
        if not body.current_password or not await run_in_threadpool(
            verify_password, body.current_password, pad["password_hash"]
        ):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Current password is required to remove protection.",
            )

    new_pw_version = int(pad["pw_version"]) + 1
    updated = await run_in_threadpool(
        repo.set_pad_password, pad["id"], None, new_pw_version
    )
    if not updated:
        raise HTTPException(status_code=status.HTTP_410_GONE, detail="This pad has expired.")

    await realtime_hub.broadcast(
        updated["slug"],
        {"type": "pad_unlocked_open", "client_id": request.headers.get("x-client-id")},
    )
    return PadPasswordActionResponse(
        slug=updated["slug"],
        protected=False,
        unlocked=True,
        expires_at=parse_iso(updated["expires_at"]),
    )


@router.websocket("/{slug}/ws")
async def pad_websocket(
    websocket: WebSocket,
    slug: str,
    token: Optional[str] = Query(default=None),
    repo: SupabasePadRepository = Depends(get_pad_repo),
    settings: Settings = Depends(get_settings),
) -> None:
    try:
        clean_slug = validate_pad_slug(slug)
    except HTTPException:
        await websocket.close(code=1008)
        return

    pad = await run_in_threadpool(repo.get_active_pad_by_slug, clean_slug)
    if not pad:
        await websocket.close(code=1008)
        return

    if pad.get("password_hash"):
        if not verify_pad_token(
            token,
            pad_id=pad["id"],
            pw_version=int(pad["pw_version"]),
            secret=settings.pad_token_secret,
        ):
            await websocket.close(code=1008)
            return

    client_ip = get_client_ip(websocket)  # type: ignore[arg-type]
    accepted = await realtime_hub.connect(clean_slug, websocket, client_ip=client_ip)
    if not accepted:
        return
    try:
        await websocket.send_json({"type": "connected", "slug": clean_slug})
        while True:
            msg = await websocket.receive_text()
            if len(msg) > 1024:
                await websocket.close(code=1009)
                await realtime_hub.disconnect(clean_slug, websocket)
                return
            if msg == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        await realtime_hub.disconnect(clean_slug, websocket)
    except Exception:
        await realtime_hub.disconnect(clean_slug, websocket)
