from __future__ import annotations

import json
import logging
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest

from app.config import Settings
from app.github import (
    GITHUB_GRAPHQL_URL,
    GitHubActivityService,
    GitHubNotConfiguredError,
    GitHubProviderError,
)

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"
NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
LEVELS = ["NONE", "FIRST_QUARTILE", "SECOND_QUARTILE", "THIRD_QUARTILE", "FOURTH_QUARTILE"]


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "knowledge_dir": KNOWLEDGE_DIR,
        "app_env": "test",
        "github_token": "test-token",
        "github_cache_ttl": 1800,
        "_env_file": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def make_payload(
    days: list[tuple[date, int, int]],
    *,
    total: int = 42,
    repositories: int = 7,
    login: str = "Abhishrmpy",
) -> dict[str, Any]:
    contribution_days = [
        {
            "date": day.isoformat(),
            "contributionCount": count,
            "contributionLevel": LEVELS[level],
        }
        for day, count, level in days
    ]
    return {
        "data": {
            "user": {
                "login": login,
                "repositories": {"totalCount": repositories},
                "contributionsCollection": {
                    "contributionCalendar": {
                        "totalContributions": total,
                        "weeks": [{"contributionDays": contribution_days}],
                    }
                },
            }
        }
    }


@pytest.mark.asyncio
async def test_fetch_maps_dates_validates_and_calculates_streaks() -> None:
    days = [
        (date(2026, 12, 29), 5, 4),
        (date(2026, 12, 28), 0, 0),
        (date(2026, 12, 27), 2, 1),
        (date(2026, 12, 26), 1, 1),
        (date(2026, 12, 25), 0, 0),
        (date(2026, 12, 12), 1, 1),
        (date(2026, 12, 11), 4, 2),
        (date(2026, 12, 10), 2, 1),
        (date(2026, 7, 4), 3, 1),
    ]
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json=make_payload(days))

    service = GitHubActivityService(
        make_settings(),
        transport=httpx.MockTransport(handler),
        now=lambda: NOW,
    )
    activity = await service.get_activity()

    assert activity.username == "Abhishrmpy"
    assert activity.total_contributions == 42
    assert activity.repositories == 7
    assert activity.period_start == date(2026, 7, 5)
    assert activity.period_end == date(2026, 12, 28)
    assert activity.updated_at == NOW
    assert activity.stale is False
    assert activity.current_streak == 2
    assert activity.longest_streak == 3
    assert [day.date for day in activity.contributions] == [
        date(2026, 12, 10),
        date(2026, 12, 11),
        date(2026, 12, 12),
        date(2026, 12, 25),
        date(2026, 12, 26),
        date(2026, 12, 27),
        date(2026, 12, 28),
    ]
    assert [day.count for day in activity.contributions] == [2, 4, 1, 0, 1, 2, 0]
    assert [day.level for day in activity.contributions] == [1, 2, 1, 0, 1, 1, 0]

    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == GITHUB_GRAPHQL_URL
    assert request.headers["authorization"] == "Bearer test-token"
    body = json.loads(request.content)
    assert body["variables"] == {
        "login": "Abhishrmpy",
        "from": "2026-07-05T00:00:00Z",
        "to": "2026-12-28T23:59:59Z",
    }
    assert "repositories(privacy: PUBLIC, ownerAffiliations: OWNER)" in body["query"]
    assert "contributionsCollection(from: $from, to: $to)" in body["query"]


@pytest.mark.asyncio
async def test_unconfigured_service_does_not_call_github() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=make_payload([]))

    service = GitHubActivityService(
        make_settings(github_token=None),
        transport=httpx.MockTransport(handler),
        now=lambda: NOW,
    )
    with pytest.raises(GitHubNotConfiguredError):
        await service.get_activity()
    assert calls == 0


@pytest.mark.asyncio
async def test_cache_reuses_fresh_snapshot_and_refreshes_after_ttl() -> None:
    clock = [NOW]
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            json=make_payload([(date(2026, 12, 28), 1, 1)], total=calls),
        )

    service = GitHubActivityService(
        make_settings(github_cache_ttl=1800),
        transport=httpx.MockTransport(handler),
        now=lambda: clock[0],
    )

    first = await service.get_activity()
    second = await service.get_activity()
    clock[0] = NOW + timedelta(seconds=1801)
    third = await service.get_activity()

    assert first.total_contributions == 1
    assert second.total_contributions == 1
    assert third.total_contributions == 2
    assert calls == 2


@pytest.mark.asyncio
async def test_zero_ttl_disables_fresh_snapshot_reuse() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json=make_payload([], total=calls))

    service = GitHubActivityService(
        make_settings(github_cache_ttl=0),
        transport=httpx.MockTransport(handler),
        now=lambda: NOW,
    )

    assert (await service.get_activity()).total_contributions == 1
    assert (await service.get_activity()).total_contributions == 2
    assert calls == 2


@pytest.mark.asyncio
async def test_failed_refresh_returns_stale_snapshot_during_cooldown() -> None:
    clock = [NOW]
    calls = 0
    fail = [False]

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if fail[0]:
            return httpx.Response(503, json={"message": "provider down"})
        return httpx.Response(200, json=make_payload([(date(2026, 12, 28), 1, 1)], total=11))

    service = GitHubActivityService(
        make_settings(github_cache_ttl=1800),
        transport=httpx.MockTransport(handler),
        now=lambda: clock[0],
        failure_cooldown_seconds=60,
    )

    fresh = await service.get_activity()
    assert fresh.stale is False
    assert fresh.total_contributions == 11

    clock[0] = NOW + timedelta(seconds=1801)
    fail[0] = True
    stale = await service.get_activity()
    again = await service.get_activity()

    assert stale.stale is True
    assert stale.total_contributions == 11
    assert again.stale is True
    assert calls == 2

    clock[0] = NOW + timedelta(seconds=1801 + 61)
    after_cooldown = await service.get_activity()
    assert after_cooldown.stale is True
    assert calls == 3


@pytest.mark.asyncio
async def test_failure_cooldown_applies_without_a_snapshot() -> None:
    clock = [NOW]
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(500, json={"message": "provider down"})

    service = GitHubActivityService(
        make_settings(),
        transport=httpx.MockTransport(handler),
        now=lambda: clock[0],
        failure_cooldown_seconds=60,
    )

    with pytest.raises(GitHubProviderError, match="HTTP 500"):
        await service.get_activity()
    clock[0] = NOW + timedelta(seconds=30)
    with pytest.raises(GitHubProviderError, match="cooling down"):
        await service.get_activity()
    assert calls == 1

    clock[0] = NOW + timedelta(seconds=61)
    with pytest.raises(GitHubProviderError, match="HTTP 500"):
        await service.get_activity()
    assert calls == 2


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "phrase"),
    [
        (401, "credentials"),
        (429, "rate limit"),
        (503, "temporarily unavailable"),
    ],
)
async def test_non_200_response_is_rejected_without_leaking_token(status: int, phrase: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"message": "provider echoed test-token"})

    service = GitHubActivityService(
        make_settings(),
        transport=httpx.MockTransport(handler),
        now=lambda: NOW,
        failure_cooldown_seconds=0,
    )
    with pytest.raises(GitHubProviderError, match=phrase) as exc_info:
        await service.get_activity()
    assert "test-token" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_failure_log_does_not_include_credentials(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"message": "provider echoed test-token"})

    service = GitHubActivityService(
        make_settings(),
        transport=httpx.MockTransport(handler),
        now=lambda: NOW,
        failure_cooldown_seconds=0,
    )
    with caplog.at_level(logging.WARNING, logger="app.github"):
        with pytest.raises(GitHubProviderError):
            await service.get_activity()

    logged = " ".join(
        record.getMessage() + " " + " ".join(f"{k}={v!r}" for k, v in record.__dict__.items())
        for record in caplog.records
    )
    assert "test-token" not in logged
    assert any(
        getattr(record, "event", None) == "github_activity_refresh_failed" for record in caplog.records
    )


@pytest.mark.asyncio
async def test_invalid_json_is_rejected() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"not-json", headers={"Content-Type": "application/json"})

    service = GitHubActivityService(
        make_settings(),
        transport=httpx.MockTransport(handler),
        now=lambda: NOW,
        failure_cooldown_seconds=0,
    )
    with pytest.raises(GitHubProviderError, match="invalid JSON"):
        await service.get_activity()


@pytest.mark.asyncio
async def test_malformed_provider_payloads_are_rejected() -> None:
    valid_day = {"date": "2026-12-28", "contributionCount": 1, "contributionLevel": "FIRST_QUARTILE"}
    invalid_level = make_payload([])
    invalid_level["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"] = [
        {"contributionDays": [{**valid_day, "contributionLevel": "FIFTH"}]}
    ]
    duplicate = make_payload([(date(2026, 12, 28), 1, 1), (date(2026, 12, 28), 2, 2)])
    invalid_date = make_payload([])
    invalid_date["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"] = [
        {"contributionDays": [{**valid_day, "date": "2026-02-30"}]}
    ]

    cases = [
        ({"errors": [{"message": "provider failed"}]}, "GraphQL"),
        ({"data": {"user": None}}, "user"),
        ({"data": {"user": {"login": "Abhishrmpy"}}}, "repositories"),
        (invalid_level, "contribution level"),
        (duplicate, "duplicate"),
        (invalid_date, "contribution date"),
    ]
    for payload, message in cases:

        def handler(request: httpx.Request, body: object = payload) -> httpx.Response:
            return httpx.Response(200, json=body)

        service = GitHubActivityService(
            make_settings(),
            transport=httpx.MockTransport(handler),
            now=lambda: NOW,
            failure_cooldown_seconds=0,
        )
        with pytest.raises(GitHubProviderError, match=message):
            await service.get_activity()
