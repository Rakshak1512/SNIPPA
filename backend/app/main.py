import asyncio
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse
from postgrest.exceptions import APIError as PostgrestAPIError
from starlette.concurrency import run_in_threadpool
from starlette.middleware.base import BaseHTTPMiddleware

from app.config import get_settings
from app.dependencies import get_drive_repo, get_pad_repo, get_storage_service
from app.rate_limit import get_client_ip, rate_limiter
from app.routers import auth, drive, files, health, internal, pads, shares
from app.services.cleanup import run_cleanup_cycle

MAX_JSON_BODY_BYTES = 2 * 1024 * 1024      # 2 MB cap for non-file API requests
MAX_UPLOAD_BODY_BYTES = 55 * 1024 * 1024   # 55 MB cap for multipart uploads


class GlobalProtectionMiddleware(BaseHTTPMiddleware):
    """
    Global DoS protection:
    - Enforces request body size bounds before reading memory
    - Applies per-IP burst & sustained rate limits across every route
    - Caps simultaneous in-flight requests per IP
    """

    async def dispatch(self, request: Request, call_next) -> Response:
        if request.method == "OPTIONS":
            return await call_next(request)

        content_length_raw = request.headers.get("content-length")
        if content_length_raw:
            try:
                content_length = int(content_length_raw)
            except ValueError:
                return JSONResponse(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    content={"detail": "Invalid Content-Length header."},
                )
            content_type = (request.headers.get("content-type") or "").lower()
            limit = MAX_UPLOAD_BODY_BYTES if "multipart/form-data" in content_type else MAX_JSON_BODY_BYTES
            if content_length > limit:
                return JSONResponse(
                    status_code=status.HTTP_413_CONTENT_TOO_LARGE,
                    content={"detail": "Request payload exceeds maximum allowed size."},
                )

        ip = get_client_ip(request)
        try:
            rate_limiter.check(f"global_burst:{ip}", limit=80, window_seconds=10, ip_for_ban=ip)
            rate_limiter.check(f"global_min:{ip}", limit=300, window_seconds=60, ip_for_ban=ip)
            with rate_limiter.limit_concurrency("global_inflight", ip, max_concurrent=16):
                return await call_next(request)
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"detail": exc.detail},
                headers=dict(exc.headers or {}),
            )


class SecurityHeadersMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: FastAPI, is_production: bool) -> None:
        super().__init__(app)
        self.is_production = is_production

    async def dispatch(self, request: Request, call_next) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        response.headers.setdefault(
            "Permissions-Policy",
            "geolocation=(), microphone=(), camera=()",
        )
        if not request.url.path.startswith("/api/files/"):
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'none'; frame-ancestors 'none'",
            )
        if request.url.path.startswith(("/api/drive/", "/api/auth/", "/api/shares/")):
            response.headers.setdefault("Cache-Control", "no-store")
        if self.is_production:
            response.headers.setdefault(
                "Strict-Transport-Security",
                "max-age=31536000; includeSubDomains",
            )
        return response


def create_app() -> FastAPI:
    settings = get_settings()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        cleanup_task = None
        is_serverless = os.environ.get("VERCEL") == "1"
        is_test_env = settings.environment.lower() == "test"

        async def _background_cleanup_loop() -> None:
            await asyncio.sleep(10)
            while True:
                try:
                    repo = get_pad_repo(settings)
                    storage = get_storage_service(settings)
                    drive_repo = get_drive_repo(settings) if hasattr(repo, "client") else None
                    await run_in_threadpool(run_cleanup_cycle, repo, storage, drive_repo)
                except Exception:
                    pass
                await asyncio.sleep(300)

        if not is_test_env and settings.supabase_url and settings.supabase_service_role_key:
            try:
                repo = get_pad_repo(settings)
                if hasattr(repo, "client"):
                    await run_in_threadpool(
                        lambda: repo.client.table("pads").select("id").limit(1).execute()
                    )
            except Exception:
                pass

        if not is_serverless and not is_test_env:
            cleanup_task = asyncio.create_task(_background_cleanup_loop())
        try:
            yield
        finally:
            if cleanup_task is not None:
                cleanup_task.cancel()
                try:
                    await cleanup_task
                except asyncio.CancelledError:
                    pass

    app = FastAPI(
        title="SNIPPA API",
        version="1.0.0",
        lifespan=lifespan,
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None,
        openapi_url=None if settings.is_production else "/openapi.json",
    )

    @app.exception_handler(PostgrestAPIError)
    async def handle_postgrest_error(request: Request, exc: PostgrestAPIError) -> JSONResponse:
        msg = str(exc)
        if "PGRST205" in msg or "Could not find the table" in msg:
            return JSONResponse(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                content={
                    "detail": "Supabase tables are not created yet. Run supabase/schema.sql in your Supabase SQL Editor, then retry."
                },
            )
        if "pads_slug_format_chk" in msg:
            return JSONResponse(
                status_code=status.HTTP_400_BAD_REQUEST,
                content={
                    "detail": "Database constraint still requires lowercase pad names. Run supabase/migrate_exact_case.sql in Supabase SQL Editor."
                },
            )
        if "23505" in msg or "duplicate key" in msg.lower():
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={"detail": "A duplicate item with that name already exists."},
            )
        return JSONResponse(
            status_code=status.HTTP_502_BAD_GATEWAY,
            content={"detail": "Database request failed. Check Supabase configuration and schema."},
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={"detail": "Internal server error."},
        )

    # Order: GZip + SecurityHeaders + GlobalProtection inside, CORSMiddleware outermost so CORS headers apply to 413/429/500 responses too
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(SecurityHeadersMiddleware, is_production=settings.is_production)
    app.add_middleware(GlobalProtectionMiddleware)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Content-Type",
            "Authorization",
            "X-Pad-Token",
            "X-Client-Id",
            "X-Cleanup-Secret",
        ],
        expose_headers=["Content-Disposition", "Retry-After"],
        max_age=600,
    )

    app.include_router(health.router)
    app.include_router(auth.router)
    app.include_router(drive.router)
    app.include_router(shares.router)
    app.include_router(pads.router)
    app.include_router(files.router)
    app.include_router(internal.router)

    return app


app = create_app()
