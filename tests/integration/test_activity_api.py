from __future__ import annotations

from datetime import UTC, date, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.github import GitHubProviderError
from app.main import create_app
from app.models.activity import ContributionDay, GitHubActivity

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "knowledge_dir": KNOWLEDGE_DIR,
        "app_env": "test",
        "log_json": True,
        "github_token": None,
        "openrouter_api_key": None,
        "_env_file": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


class FakeGitHubService:
    def __init__(self, activity: GitHubActivity | None = None, error: Exception | None = None) -> None:
        self.activity = activity
        self.error = error

    async def get_activity(self) -> GitHubActivity:
        if self.error is not None:
            raise self.error
        assert self.activity is not None
        return self.activity


def test_activity_endpoint_is_unavailable_until_configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GITHUB_TOKEN", "leaked-environment-token")
    settings = make_settings()
    assert settings.github_configured is False
    app = create_app(settings)
    with TestClient(app) as client:
        response = client.get("/api/activity/github")

    assert response.status_code == 503
    assert response.headers["Content-Type"].startswith("application/json")
    error = response.json()["error"]
    assert error["code"] == "github_not_configured"
    assert error["retryable"] is False
    assert error["request_id"] == response.headers["X-Request-ID"]


def test_activity_endpoint_returns_safe_provider_error() -> None:
    app = create_app(make_settings(github_token="test-token"))
    app.state.github_activity = FakeGitHubService(error=GitHubProviderError("secret provider detail"))
    with TestClient(app) as client:
        response = client.get("/api/activity/github")

    assert response.status_code == 502
    error = response.json()["error"]
    assert error["code"] == "github_unavailable"
    assert error["retryable"] is True
    assert "secret provider detail" not in response.text
    assert "test-token" not in response.text


def test_activity_endpoint_serializes_public_activity_payload() -> None:
    activity = GitHubActivity(
        username="Abhishrmpy",
        total_contributions=9,
        current_streak=2,
        longest_streak=3,
        repositories=4,
        contributions=[
            ContributionDay(date=date(2026, 12, 27), count=2, level=1),
            ContributionDay(date=date(2026, 12, 28), count=0, level=0),
        ],
        period_start=date(2026, 7, 5),
        period_end=date(2026, 12, 28),
        updated_at=NOW,
        stale=False,
    )
    app = create_app(make_settings(github_token="test-token"))
    app.state.github_activity = FakeGitHubService(activity=activity)
    with TestClient(app) as client:
        response = client.get("/api/activity/github")

    assert response.status_code == 200
    payload = response.json()
    assert payload["username"] == "Abhishrmpy"
    assert payload["total_contributions"] == 9
    assert payload["current_streak"] == 2
    assert payload["longest_streak"] == 3
    assert payload["repositories"] == 4
    assert payload["period_start"] == "2026-07-05"
    assert payload["period_end"] == "2026-12-28"
    assert payload["stale"] is False
    assert payload["contributions"] == [
        {"date": "2026-12-27", "count": 2, "level": 1},
        {"date": "2026-12-28", "count": 0, "level": 0},
    ]
