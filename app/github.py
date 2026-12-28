from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx

from app.config import Settings
from app.models.activity import ContributionDay, GitHubActivity

logger = logging.getLogger(__name__)

GITHUB_GRAPHQL_URL = "https://api.github.com/graphql"
WINDOW_WEEKS = 26
FAILURE_COOLDOWN_SECONDS = 60.0
REQUEST_TIMEOUT = httpx.Timeout(12.0, connect=5.0)

CONTRIBUTIONS_QUERY = """
query PortfolioContributions($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    login
    repositories(privacy: PUBLIC, ownerAffiliations: OWNER) {
      totalCount
    }
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar {
        totalContributions
        weeks {
          contributionDays {
            date
            contributionCount
            contributionLevel
          }
        }
      }
    }
  }
}
"""

_LEVEL_MAP = {
    "NONE": 0,
    "FIRST_QUARTILE": 1,
    "SECOND_QUARTILE": 2,
    "THIRD_QUARTILE": 3,
    "FOURTH_QUARTILE": 4,
}


class GitHubActivityError(Exception):
    pass


class GitHubNotConfiguredError(GitHubActivityError):
    pass


class GitHubProviderError(GitHubActivityError):
    pass


def _period_window(now: datetime) -> tuple[date, date]:
    today = now.astimezone(UTC).date()
    days_since_sunday = (today.weekday() + 1) % 7
    current_week_sunday = today - timedelta(days=days_since_sunday)
    return current_week_sunday - timedelta(weeks=WINDOW_WEEKS - 1), today


def _current_streak(counts: dict[date, int], start: date, end: date) -> int:
    cursor = end
    if counts.get(cursor, 0) <= 0:
        cursor -= timedelta(days=1)
    streak = 0
    while cursor >= start and counts.get(cursor, 0) > 0:
        streak += 1
        cursor -= timedelta(days=1)
    return streak


def _longest_streak(counts: dict[date, int], start: date, end: date) -> int:
    longest = 0
    current = 0
    cursor = start
    while cursor <= end:
        if counts.get(cursor, 0) > 0:
            current += 1
            longest = max(longest, current)
        else:
            current = 0
        cursor += timedelta(days=1)
    return longest


def _require_mapping(value: object, label: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise GitHubProviderError(f"GitHub response is malformed: {label}")
    return value


def _require_list(value: object, label: str) -> list[Any]:
    if not isinstance(value, list):
        raise GitHubProviderError(f"GitHub response is malformed: {label}")
    return value


def _require_int(value: object, label: str, *, minimum: int = 0) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise GitHubProviderError(f"GitHub response is malformed: {label}")
    return value


def _parse_day(raw_day: object, start: date, end: date) -> ContributionDay | None:
    day = _require_mapping(raw_day, "contribution day")
    raw_date = day.get("date")
    if not isinstance(raw_date, str):
        raise GitHubProviderError("GitHub response is malformed: contribution date")
    try:
        parsed_date = date.fromisoformat(raw_date)
    except ValueError as exc:
        raise GitHubProviderError("GitHub response is malformed: contribution date") from exc
    if parsed_date.isoformat() != raw_date:
        raise GitHubProviderError("GitHub response is malformed: contribution date")
    if parsed_date < start or parsed_date > end:
        return None
    count = _require_int(day.get("contributionCount"), "contribution count")
    raw_level = day.get("contributionLevel")
    if not isinstance(raw_level, str) or raw_level not in _LEVEL_MAP:
        raise GitHubProviderError("GitHub response is malformed: contribution level")
    return ContributionDay(date=parsed_date, count=count, level=_LEVEL_MAP[raw_level])


def _parse_activity(payload: object, now: datetime) -> GitHubActivity:
    body = _require_mapping(payload, "response body")
    errors = body.get("errors")
    if errors:
        raise GitHubProviderError("GitHub GraphQL returned errors")
    data = _require_mapping(body.get("data"), "data")
    user = _require_mapping(data.get("user"), "user")

    login = user.get("login")
    if not isinstance(login, str) or not login.strip():
        raise GitHubProviderError("GitHub response is malformed: login")

    repositories = _require_mapping(user.get("repositories"), "repositories")
    repository_count = _require_int(repositories.get("totalCount"), "repository count")

    collection = _require_mapping(user.get("contributionsCollection"), "contributions collection")
    calendar = _require_mapping(collection.get("contributionCalendar"), "contribution calendar")
    total_contributions = _require_int(calendar.get("totalContributions"), "total contributions")

    period_start, period_end = _period_window(now)
    seen: dict[date, ContributionDay] = {}
    for raw_week in _require_list(calendar.get("weeks"), "weeks"):
        week = _require_mapping(raw_week, "week")
        for raw_day in _require_list(week.get("contributionDays"), "contribution days"):
            parsed = _parse_day(raw_day, period_start, period_end)
            if parsed is None:
                continue
            if parsed.date in seen:
                raise GitHubProviderError("GitHub response is malformed: duplicate contribution date")
            seen[parsed.date] = parsed

    contributions = sorted(seen.values(), key=lambda item: item.date)
    counts = {item.date: item.count for item in contributions}
    return GitHubActivity(
        username=login.strip(),
        total_contributions=total_contributions,
        current_streak=_current_streak(counts, period_start, period_end),
        longest_streak=_longest_streak(counts, period_start, period_end),
        repositories=repository_count,
        contributions=contributions,
        period_start=period_start,
        period_end=period_end,
        updated_at=now,
        stale=False,
    )


class GitHubActivityService:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        now: Callable[[], datetime] | None = None,
        failure_cooldown_seconds: float = FAILURE_COOLDOWN_SECONDS,
    ) -> None:
        self.settings = settings
        self._transport = transport
        self._now = now or (lambda: datetime.now(UTC))
        self._failure_cooldown = max(0.0, failure_cooldown_seconds)
        self._lock = asyncio.Lock()
        self._snapshot: GitHubActivity | None = None
        self._expires_at: datetime | None = None
        self._failure_until: datetime | None = None

    def _now_utc(self) -> datetime:
        value = self._now()
        if value.tzinfo is None:
            value = value.replace(tzinfo=UTC)
        return value.astimezone(UTC)

    def _fresh_snapshot(self, now: datetime) -> GitHubActivity | None:
        if self._snapshot is not None and self._expires_at is not None and now < self._expires_at:
            return self._snapshot.model_copy(update={"stale": False})
        return None

    def _stale_snapshot(self, now: datetime) -> GitHubActivity | None:
        if self._snapshot is not None and self._failure_until is not None and now < self._failure_until:
            return self._snapshot.model_copy(update={"stale": True})
        return None

    def _in_failure_cooldown(self, now: datetime) -> bool:
        return self._failure_until is not None and now < self._failure_until

    def _raise_if_cooling_down(self, now: datetime) -> None:
        if self._in_failure_cooldown(now):
            raise GitHubProviderError("GitHub activity refresh is cooling down after a failure")

    async def get_activity(self) -> GitHubActivity:
        if not self.settings.github_configured:
            raise GitHubNotConfiguredError("GitHub activity is not configured")

        now = self._now_utc()
        cached = self._fresh_snapshot(now)
        if cached is not None:
            return cached
        stale = self._stale_snapshot(now)
        if stale is not None:
            return stale
        self._raise_if_cooling_down(now)

        async with self._lock:
            now = self._now_utc()
            cached = self._fresh_snapshot(now)
            if cached is not None:
                return cached
            stale = self._stale_snapshot(now)
            if stale is not None:
                return stale
            self._raise_if_cooling_down(now)

            try:
                activity = await self._fetch_activity(now)
            except GitHubProviderError as exc:
                self._failure_until = now + timedelta(seconds=self._failure_cooldown)
                logger.warning(
                    "GitHub activity refresh failed",
                    extra={
                        "event": "github_activity_refresh_failed",
                        "reason": str(exc),
                    },
                )
                if self._snapshot is not None:
                    return self._snapshot.model_copy(update={"stale": True})
                raise

            self._snapshot = activity
            self._expires_at = now + timedelta(seconds=self.settings.github_cache_ttl)
            self._failure_until = None
            logger.info(
                "GitHub activity refreshed",
                extra={
                    "event": "github_activity_refreshed",
                    "contributions": len(activity.contributions),
                },
            )
            return activity

    async def _fetch_activity(self, now: datetime) -> GitHubActivity:
        period_start, period_end = _period_window(now)
        variables = {
            "login": self.settings.github_username,
            "from": f"{period_start.isoformat()}T00:00:00Z",
            "to": f"{period_end.isoformat()}T23:59:59Z",
        }
        headers = {
            "Authorization": f"Bearer {self.settings.github_token_value}",
            "Accept": "application/json",
            "User-Agent": f"abhi-portfolio/{self.settings.app_version}",
        }
        try:
            async with httpx.AsyncClient(
                transport=self._transport,
                timeout=REQUEST_TIMEOUT,
            ) as client:
                response = await client.post(
                    GITHUB_GRAPHQL_URL,
                    headers=headers,
                    json={"query": CONTRIBUTIONS_QUERY, "variables": variables},
                )
        except httpx.HTTPError as exc:
            raise GitHubProviderError("GitHub request failed") from exc

        if response.status_code != 200:
            reason = "GitHub rejected the configured credentials or permissions"
            if response.status_code == 429:
                reason = "GitHub rate limit reached"
            elif response.status_code >= 500:
                reason = "GitHub is temporarily unavailable"
            raise GitHubProviderError(f"{reason} (HTTP {response.status_code})")

        try:
            payload = response.json()
        except ValueError as exc:
            raise GitHubProviderError("GitHub returned invalid JSON") from exc
        return _parse_activity(payload, now)
