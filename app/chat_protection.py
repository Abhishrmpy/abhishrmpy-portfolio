from __future__ import annotations

import hashlib
import json
import logging
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpx
from fastapi import Request

from app.config import Settings
from app.models.chat import ChatRequest
from app.upstash import UpstashRedisClient, UpstashRedisError

logger = logging.getLogger(__name__)

MINUTE_MS = 60_000
DAY_MS = 86_400_000
KEY_PREFIX = "abhi:m5"

APPROVED_FAQ_QUESTIONS = (
    "What are your skills?",
    "Explore your projects",
    "Why should we hire you?",
    "Tell me about yourself",
)
_APPROVED_FAQ_SET = frozenset(APPROVED_FAQ_QUESTIONS)

_CLIENT_RATE_SCRIPT = """
local now = tonumber(ARGV[1])
local minute_window = tonumber(ARGV[2])
local day_window = tonumber(ARGV[3])
local minute_limit = tonumber(ARGV[4])
local day_limit = tonumber(ARGV[5])
local member = ARGV[6]
local minute_key = KEYS[1]
local day_key = KEYS[2]

redis.call('ZREMRANGEBYSCORE', minute_key, '-inf', now - minute_window)
redis.call('ZREMRANGEBYSCORE', day_key, '-inf', now - day_window)

local minute_count = redis.call('ZCARD', minute_key)
if minute_count >= minute_limit then
  local oldest = redis.call('ZRANGE', minute_key, 0, 0, 'WITHSCORES')
  local retry = minute_window
  if oldest[2] ~= nil then
    retry = tonumber(oldest[2]) + minute_window - now
  end
  if retry < 1 then
    retry = 1
  end
  return {0, 1, retry, minute_count}
end

local day_count = redis.call('ZCARD', day_key)
if day_count >= day_limit then
  local oldest = redis.call('ZRANGE', day_key, 0, 0, 'WITHSCORES')
  local retry = day_window
  if oldest[2] ~= nil then
    retry = tonumber(oldest[2]) + day_window - now
  end
  if retry < 1 then
    retry = 1
  end
  return {0, 2, retry, day_count}
end

redis.call('ZADD', minute_key, now, member)
redis.call('ZADD', day_key, now, member)
redis.call('PEXPIRE', minute_key, minute_window)
redis.call('PEXPIRE', day_key, day_window)
return {1, 0, 0, minute_count + 1, day_count + 1}
"""

_GLOBAL_ATTEMPT_SCRIPT = """
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local key = KEYS[1]

redis.call('ZREMRANGEBYSCORE', key, '-inf', now - window)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry = window
  if oldest[2] ~= nil then
    retry = tonumber(oldest[2]) + window - now
  end
  if retry < 1 then
    retry = 1
  end
  return {0, retry, count}
end

redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return {1, 0, count + 1}
"""

_ACQUIRE_LEASE_SCRIPT = """
local now = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local lease_id = ARGV[4]
local key = KEYS[1]

redis.call('ZREMRANGEBYSCORE', key, '-inf', now)
local count = redis.call('ZCARD', key)
if count >= limit then
  local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
  local retry = ttl
  if oldest[2] ~= nil then
    retry = tonumber(oldest[2]) - now
  end
  if retry < 1 then
    retry = 1
  end
  return {0, retry, count}
end

redis.call('ZADD', key, now + ttl, lease_id)
redis.call('PEXPIRE', key, ttl)
return {1, 0, count + 1}
"""

_RELEASE_LEASE_SCRIPT = """
local removed = redis.call('ZREM', KEYS[1], ARGV[1])
if redis.call('ZCARD', KEYS[1]) == 0 then
  redis.call('DEL', KEYS[1])
end
return removed
"""


class ChatProtectionError(Exception):
    pass


class ChatProtectionUnavailableError(ChatProtectionError):
    pass


class ChatRateLimitedError(ChatProtectionError):
    def __init__(self, *, retry_after: int, scope: str) -> None:
        super().__init__(scope)
        self.retry_after = max(1, int(retry_after))
        self.scope = scope


@dataclass(frozen=True)
class StoredAnswer:
    answer: str
    model: str
    finish_reason: str = "stop"


@dataclass(frozen=True)
class LimitDecision:
    allowed: bool
    retry_after_ms: int = 0
    reason: str = "ok"


@dataclass(frozen=True)
class LeaseDecision:
    acquired: bool
    retry_after_ms: int = 0


@dataclass(frozen=True)
class AttemptDecision:
    allowed: bool
    retry_after_ms: int = 0


class ChatStore(Protocol):
    async def check_client_limit(self, client_key: str, member: str, now_ms: int) -> LimitDecision: ...

    async def get_cached_answer(self, cache_key: str, now_ms: int) -> StoredAnswer | None: ...

    async def set_cached_answer(
        self, cache_key: str, answer: StoredAnswer, *, ttl_seconds: int, now_ms: int
    ) -> None: ...

    async def acquire_lease(self, lease_id: str, now_ms: int, ttl_ms: int) -> LeaseDecision: ...

    async def release_lease(self, lease_id: str) -> None: ...

    async def consume_attempt(self, member: str, now_ms: int) -> AttemptDecision: ...

    async def aclose(self) -> None: ...


def _retry_after_seconds(retry_after_ms: int) -> int:
    return max(1, (max(0, retry_after_ms) + 999) // 1000)


def _client_hash(host: str) -> str:
    return hashlib.sha256(host.encode("utf-8")).hexdigest()


def client_key_from_request(request: Request, *, trust_proxy_headers: bool) -> str:
    host = ""
    if trust_proxy_headers:
        for header in ("x-vercel-forwarded-for", "x-forwarded-for", "x-real-ip"):
            value = request.headers.get(header, "")
            if value:
                host = value.split(",", 1)[0].strip()
                if host:
                    break
    if not host and request.client is not None:
        host = request.client.host
    return _client_hash(host or "unknown")


def _faq_cache_key(messages: list[dict[str, str]], settings: Settings) -> str:
    payload = {
        "version": 1,
        "messages": messages,
        "model_chain": settings.model_chain,
        "max_tokens": settings.openrouter_max_tokens,
        "temperature": settings.openrouter_temperature,
    }
    serialized = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
    digest = hashlib.sha256(serialized).hexdigest()
    return f"{KEY_PREFIX}:cache:faq:{digest}"


class InMemoryChatStore:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._client_windows: dict[str, tuple[list[int], list[int]]] = {}
        self._global_attempts: list[tuple[int, str]] = []
        self._leases: dict[str, int] = {}
        self._cache: dict[str, tuple[int, StoredAnswer]] = {}

    def clear(self) -> None:
        self._client_windows.clear()
        self._global_attempts.clear()
        self._leases.clear()
        self._cache.clear()

    async def check_client_limit(self, client_key: str, member: str, now_ms: int) -> LimitDecision:
        minute_entries, day_entries = self._client_windows.get(client_key, ([], []))
        minute_entries = [stamp for stamp in minute_entries if stamp > now_ms - MINUTE_MS]
        day_entries = [stamp for stamp in day_entries if stamp > now_ms - DAY_MS]

        if len(minute_entries) >= self.settings.development_rate_limit_per_minute:
            self._client_windows[client_key] = (minute_entries, day_entries)
            retry = minute_entries[0] + MINUTE_MS - now_ms if minute_entries else MINUTE_MS
            return LimitDecision(False, max(1, retry), "minute")
        if len(day_entries) >= self.settings.development_rate_limit_per_day:
            self._client_windows[client_key] = (minute_entries, day_entries)
            retry = day_entries[0] + DAY_MS - now_ms if day_entries else DAY_MS
            return LimitDecision(False, max(1, retry), "day")

        minute_entries.append(now_ms)
        day_entries.append(now_ms)
        self._client_windows[client_key] = (minute_entries, day_entries)
        return LimitDecision(True)

    async def get_cached_answer(self, cache_key: str, now_ms: int) -> StoredAnswer | None:
        entry = self._cache.get(cache_key)
        if entry is None:
            return None
        expires_at, answer = entry
        if expires_at <= now_ms:
            self._cache.pop(cache_key, None)
            return None
        return answer

    async def set_cached_answer(
        self, cache_key: str, answer: StoredAnswer, *, ttl_seconds: int, now_ms: int
    ) -> None:
        self._cache[cache_key] = (now_ms + ttl_seconds * 1000, answer)

    async def acquire_lease(self, lease_id: str, now_ms: int, ttl_ms: int) -> LeaseDecision:
        self._leases = {key: expiry for key, expiry in self._leases.items() if expiry > now_ms}
        if len(self._leases) >= self.settings.max_concurrent_generations:
            retry = min(self._leases.values()) - now_ms if self._leases else ttl_ms
            return LeaseDecision(False, max(1, retry))
        self._leases[lease_id] = now_ms + ttl_ms
        return LeaseDecision(True)

    async def release_lease(self, lease_id: str) -> None:
        self._leases.pop(lease_id, None)

    async def consume_attempt(self, member: str, now_ms: int) -> AttemptDecision:
        self._global_attempts = [
            (stamp, attempt) for stamp, attempt in self._global_attempts if stamp > now_ms - DAY_MS
        ]
        if len(self._global_attempts) >= self.settings.development_global_daily_call_limit:
            retry = self._global_attempts[0][0] + DAY_MS - now_ms if self._global_attempts else DAY_MS
            return AttemptDecision(False, max(1, retry))
        self._global_attempts.append((now_ms, member))
        return AttemptDecision(True)

    async def aclose(self) -> None:
        return None


class UpstashChatStore:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._client = UpstashRedisClient(
            settings.upstash_url,
            settings.upstash_token,
            timeout=settings.upstash_redis_timeout_seconds,
            transport=transport,
        )

    def _client_key(self, client_key: str) -> str:
        return f"{KEY_PREFIX}:rl:{{{client_key}}}"

    def _lease_key(self) -> str:
        return f"{KEY_PREFIX}:streams:active"

    def _quota_key(self) -> str:
        return f"{KEY_PREFIX}:quota:provider_attempts"

    @staticmethod
    def _as_int_list(result: object, length: int) -> list[int]:
        if not isinstance(result, list) or len(result) < length:
            raise ChatProtectionUnavailableError("Invalid Redis response.")
        try:
            return [int(value) for value in result[:length]]
        except (TypeError, ValueError) as exc:
            raise ChatProtectionUnavailableError("Invalid Redis response.") from exc

    async def check_client_limit(self, client_key: str, member: str, now_ms: int) -> LimitDecision:
        key_base = self._client_key(client_key)
        try:
            result = await self._client.eval(
                _CLIENT_RATE_SCRIPT,
                [f"{key_base}:minute", f"{key_base}:day"],
                [
                    now_ms,
                    MINUTE_MS,
                    DAY_MS,
                    self.settings.rate_limit_per_minute,
                    self.settings.rate_limit_per_day,
                    member,
                ],
            )
        except UpstashRedisError as exc:
            raise ChatProtectionUnavailableError("Quota storage is unavailable.") from exc
        values = self._as_int_list(result, 3)
        allowed = values[0] == 1
        reason = "minute" if values[1] == 1 else "day"
        return LimitDecision(allowed, values[2], reason if not allowed else "ok")

    async def get_cached_answer(self, cache_key: str, now_ms: int) -> StoredAnswer | None:
        try:
            result = await self._client.command("GET", cache_key)
        except UpstashRedisError as exc:
            raise ChatProtectionUnavailableError("Quota storage is unavailable.") from exc
        if result is None:
            return None
        if not isinstance(result, str):
            return None
        try:
            payload = json.loads(result)
        except ValueError:
            return None
        if not isinstance(payload, dict):
            return None
        answer = payload.get("answer")
        model = payload.get("model")
        finish_reason = payload.get("finish_reason", "stop")
        if (
            not isinstance(answer, str)
            or not answer.strip()
            or not isinstance(model, str)
            or not model.strip()
            or finish_reason != "stop"
        ):
            return None
        return StoredAnswer(answer=answer, model=model, finish_reason=finish_reason)

    async def set_cached_answer(
        self, cache_key: str, answer: StoredAnswer, *, ttl_seconds: int, now_ms: int
    ) -> None:
        payload = json.dumps(
            {
                "answer": answer.answer,
                "model": answer.model,
                "finish_reason": answer.finish_reason,
            },
            separators=(",", ":"),
        )
        try:
            await self._client.command("SET", cache_key, payload, "EX", max(1, ttl_seconds))
        except UpstashRedisError as exc:
            raise ChatProtectionUnavailableError("Quota storage is unavailable.") from exc

    async def acquire_lease(self, lease_id: str, now_ms: int, ttl_ms: int) -> LeaseDecision:
        try:
            result = await self._client.eval(
                _ACQUIRE_LEASE_SCRIPT,
                [self._lease_key()],
                [now_ms, ttl_ms, self.settings.max_concurrent_generations, lease_id],
            )
        except UpstashRedisError as exc:
            raise ChatProtectionUnavailableError("Quota storage is unavailable.") from exc
        values = self._as_int_list(result, 2)
        return LeaseDecision(values[0] == 1, values[1])

    async def release_lease(self, lease_id: str) -> None:
        try:
            await self._client.eval(_RELEASE_LEASE_SCRIPT, [self._lease_key()], [lease_id])
        except UpstashRedisError as exc:
            raise ChatProtectionUnavailableError("Quota storage is unavailable.") from exc

    async def consume_attempt(self, member: str, now_ms: int) -> AttemptDecision:
        try:
            result = await self._client.eval(
                _GLOBAL_ATTEMPT_SCRIPT,
                [self._quota_key()],
                [now_ms, DAY_MS, self.settings.global_daily_call_limit, member],
            )
        except UpstashRedisError as exc:
            raise ChatProtectionUnavailableError("Quota storage is unavailable.") from exc
        values = self._as_int_list(result, 2)
        return AttemptDecision(values[0] == 1, values[1])

    async def aclose(self) -> None:
        await self._client.aclose()


class ChatProtectionService:
    def __init__(
        self,
        settings: Settings,
        store: ChatStore | None,
        *,
        now_ms: Callable[[], int] | None = None,
    ) -> None:
        self.settings = settings
        self.store = store
        self._now_ms = now_ms or (lambda: int(time.time() * 1000))

    def _require_store(self) -> ChatStore:
        if self.store is None:
            raise ChatProtectionUnavailableError("Quota storage is unavailable.")
        return self.store

    def cache_key_for(self, body: ChatRequest, messages: list[dict[str, str]]) -> str | None:
        if not self.settings.cache_enabled or body.history:
            return None
        if body.message not in _APPROVED_FAQ_SET:
            return None
        return _faq_cache_key(messages, self.settings)

    async def check_client_limit(self, client_key: str, request_id: str) -> None:
        store = self._require_store()
        decision = await store.check_client_limit(
            client_key,
            f"{request_id}:request",
            self._now_ms(),
        )
        if not decision.allowed:
            raise ChatRateLimitedError(
                retry_after=_retry_after_seconds(decision.retry_after_ms),
                scope=f"client_{decision.reason}",
            )

    async def get_cached_faq(self, cache_key: str) -> StoredAnswer | None:
        store = self._require_store()
        return await store.get_cached_answer(cache_key, self._now_ms())

    async def save_cached_faq(
        self, cache_key: str | None, answer: str, model: str, finish_reason: str
    ) -> None:
        if (
            cache_key is None
            or not self.settings.cache_enabled
            or not answer.strip()
            or finish_reason != "stop"
        ):
            return
        store = self.store
        if store is None:
            logger.warning(
                "Skipping FAQ cache write because quota storage is unavailable",
                extra={"event": "chat_cache_write_skipped"},
            )
            return
        try:
            await store.set_cached_answer(
                cache_key,
                StoredAnswer(answer=answer, model=model, finish_reason=finish_reason),
                ttl_seconds=self.settings.cache_ttl_seconds,
                now_ms=self._now_ms(),
            )
        except ChatProtectionUnavailableError:
            logger.warning(
                "Failed to write FAQ cache",
                extra={"event": "chat_cache_write_failed"},
            )

    async def acquire_stream_lease(self, request_id: str) -> str:
        store = self._require_store()
        lease_id = f"{request_id}:{uuid.uuid4().hex}"
        decision = await store.acquire_lease(
            lease_id,
            self._now_ms(),
            self.settings.concurrency_lease_seconds * 1000,
        )
        if not decision.acquired:
            raise ChatRateLimitedError(
                retry_after=_retry_after_seconds(decision.retry_after_ms),
                scope="concurrency",
            )
        return lease_id

    async def consume_provider_attempt(self, request_id: str) -> None:
        store = self._require_store()
        decision = await store.consume_attempt(
            f"{request_id}:{uuid.uuid4().hex}",
            self._now_ms(),
        )
        if not decision.allowed:
            raise ChatRateLimitedError(
                retry_after=_retry_after_seconds(decision.retry_after_ms),
                scope="global_quota",
            )

    async def release_stream_lease(self, lease_id: str) -> None:
        if self.store is None:
            return
        try:
            await self.store.release_lease(lease_id)
        except ChatProtectionUnavailableError:
            logger.warning(
                "Failed to release provider stream lease",
                extra={"event": "chat_lease_release_failed"},
            )

    async def aclose(self) -> None:
        if self.store is not None:
            await self.store.aclose()


def build_chat_protection(
    settings: Settings,
    *,
    transport: httpx.AsyncBaseTransport | None = None,
) -> ChatProtectionService:
    if settings.is_production:
        store: ChatStore | None = (
            UpstashChatStore(settings, transport=transport) if settings.upstash_configured else None
        )
    else:
        store = InMemoryChatStore(settings)
    return ChatProtectionService(settings, store)
