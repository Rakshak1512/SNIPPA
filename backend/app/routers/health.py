from fastapi import APIRouter

router = APIRouter(tags=["health"])


@router.get("/")
async def root_status() -> dict[str, str]:
    return {"status": "ok", "service": "snippa-api", "health": "/health"}


@router.get("/health")
async def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "snippa"}
