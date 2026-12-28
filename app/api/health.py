from __future__ import annotations

from fastapi import APIRouter, Request

router = APIRouter(prefix="/api", tags=["health"])


@router.get("/health", summary="Liveness check")
async def health(request: Request) -> dict[str, str]:
    settings = request.app.state.settings
    return {"status": "ok", "version": settings.app_version}


@router.get("/health/ready", summary="Readiness check")
async def readiness(request: Request) -> dict[str, object]:
    settings = request.app.state.settings
    repository = request.app.state.knowledge
    repository.get()
    return {
        "status": "ready",
        "checks": {
            "knowledge": "ok" if repository.last_reload_ok else "reload_error_using_last_valid",
            "llm": "configured" if settings.llm_enabled else "not_configured",
        },
    }
