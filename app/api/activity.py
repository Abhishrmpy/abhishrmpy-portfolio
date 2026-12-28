from __future__ import annotations

from fastapi import APIRouter, Request

from app.errors import AppError
from app.github import GitHubActivityService, GitHubNotConfiguredError, GitHubProviderError
from app.models.activity import GitHubActivity

router = APIRouter(prefix="/api/activity", tags=["activity"])


@router.get("/github", response_model=GitHubActivity)
async def get_github_activity(request: Request) -> GitHubActivity:
    service: GitHubActivityService = request.app.state.github_activity
    try:
        return await service.get_activity()
    except GitHubNotConfiguredError as exc:
        raise AppError(
            503,
            "github_not_configured",
            "GitHub activity is not configured yet.",
            retryable=False,
        ) from exc
    except GitHubProviderError as exc:
        raise AppError(
            502,
            "github_unavailable",
            "Live GitHub activity is temporarily unavailable.",
            retryable=True,
        ) from exc
