from __future__ import annotations

from pathlib import Path

import httpx
import pytest

from app.chat_protection import (
    APPROVED_FAQ_QUESTIONS,
    DAY_MS,
    ChatProtectionService,
    ChatProtectionUnavailableError,
    ChatRateLimitedError,
    InMemoryChatStore,
    LimitDecision,
    StoredAnswer,
    UpstashChatStore,
    build_chat_protection,
)
from app.config import Settings
from app.errors import format_retry_after
from app.models.chat import ChatRequest

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "knowledge_dir": KNOWLEDGE_DIR,
        "app_env": "test",
        "log_json": False,
        "_env_file": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


@pytest.mark.asyncio
async def test_in_memory_rate_limit_enforces_minute_and_day_windows_atomically() -> None:
    settings = make_settings(
        development_rate_limit_per_minute=2,
        development_rate_limit_per_day=3,
        development_global_daily_call_limit=10,
    )
    store = InMemoryChatStore(settings)

    assert (await store.check_client_limit("client", "1", 0)).allowed is True
    assert (await store.check_client_limit("client", "2", 0)).allowed is True
    minute_denied = await store.check_client_limit("client", "3", 0)
    assert minute_denied == LimitDecision(False, 60000, "minute")

    assert (await store.check_client_limit("client", "3", 60001)).allowed is True
    day_denied = await store.check_client_limit("client", "4", 60002)
    assert day_denied.allowed is False
    assert day_denied.reason == "day"
    assert day_denied.retry_after_ms == DAY_MS - 60002

    assert (await store.check_client_limit("client", "4", DAY_MS)).allowed is True
    assert (await store.check_client_limit("other-client", "1", 0)).allowed is True


@pytest.mark.asyncio
async def test_in_memory_global_quota_counts_attempts_and_rolls_after_day() -> None:
    settings = make_settings(development_global_daily_call_limit=2)
    store = InMemoryChatStore(settings)

    assert (await store.consume_attempt("attempt-1", 0)).allowed is True
    assert (await store.consume_attempt("attempt-2", 0)).allowed is True
    denied = await store.consume_attempt("attempt-3", 0)
    assert denied.allowed is False
    assert denied.retry_after_ms == DAY_MS

    assert (await store.consume_attempt("attempt-3", DAY_MS)).allowed is True


@pytest.mark.asyncio
async def test_in_memory_concurrency_leases_are_bounded_expire_and_release() -> None:
    settings = make_settings(max_concurrent_generations=2)
    store = InMemoryChatStore(settings)

    assert (await store.acquire_lease("lease-1", 1000, 5000)).acquired is True
    assert (await store.acquire_lease("lease-2", 1000, 5000)).acquired is True
    denied = await store.acquire_lease("lease-3", 2000, 5000)
    assert denied.acquired is False
    assert denied.retry_after_ms == 4000

    await store.release_lease("lease-1")
    assert (await store.acquire_lease("lease-3", 2000, 5000)).acquired is True

    await store.release_lease("lease-2")
    await store.release_lease("lease-3")
    assert (await store.acquire_lease("lease-4", 2000, 5000)).acquired is True
    expired_at = 2000 + 5000
    assert (await store.acquire_lease("lease-5", expired_at, 5000)).acquired is True


@pytest.mark.asyncio
async def test_in_memory_cache_expires_after_ttl() -> None:
    store = InMemoryChatStore(make_settings(cache_ttl_seconds=3600))
    answer = StoredAnswer(answer="Approved answer.", model="openrouter/free")
    await store.set_cached_answer("cache-key", answer, ttl_seconds=3600, now_ms=1000)

    assert await store.get_cached_answer("cache-key", 1000) == answer
    assert await store.get_cached_answer("cache-key", 1000 + 3_600_000 - 1) == answer
    assert await store.get_cached_answer("cache-key", 1000 + 3_600_000) is None


def test_cache_key_is_only_for_approved_faq_without_history() -> None:
    settings = make_settings()
    service = ChatProtectionService(settings, InMemoryChatStore(settings))
    messages = [
        {"role": "system", "content": "system"},
        {"role": "user", "content": APPROVED_FAQ_QUESTIONS[0]},
    ]

    key = service.cache_key_for(ChatRequest(message=APPROVED_FAQ_QUESTIONS[0]), messages)
    assert key is not None and key.startswith("abhi:m5:cache:faq:")

    assert service.cache_key_for(ChatRequest(message="Unapproved question"), messages) is None
    assert (
        service.cache_key_for(
            ChatRequest(
                message=APPROVED_FAQ_QUESTIONS[0],
                history=[{"role": "user", "content": "Earlier"}],
            ),
            messages,
        )
        is None
    )
    assert (
        ChatProtectionService(
            make_settings(cache_enabled=False),
            InMemoryChatStore(make_settings(cache_enabled=False)),
        ).cache_key_for(ChatRequest(message=APPROVED_FAQ_QUESTIONS[0]), messages)
        is None
    )

    changed_knowledge_messages = [
        {"role": "system", "content": "system changed"},
        {"role": "user", "content": APPROVED_FAQ_QUESTIONS[0]},
    ]
    assert (
        service.cache_key_for(ChatRequest(message=APPROVED_FAQ_QUESTIONS[0]), changed_knowledge_messages)
        != key
    )

    changed_settings = make_settings(openrouter_model="google/gemma-4-31b-it:free")
    changed_service = ChatProtectionService(changed_settings, InMemoryChatStore(changed_settings))
    assert changed_service.cache_key_for(ChatRequest(message=APPROVED_FAQ_QUESTIONS[0]), messages) != key


@pytest.mark.asyncio
async def test_service_maps_limits_to_retry_after_and_scopes() -> None:
    settings = make_settings(
        development_rate_limit_per_minute=1,
        development_rate_limit_per_day=1,
        development_global_daily_call_limit=1,
        max_concurrent_generations=1,
        concurrency_lease_seconds=30,
    )
    store = InMemoryChatStore(settings)
    service = ChatProtectionService(settings, store, now_ms=lambda: 1000)

    await service.check_client_limit("client", "request-1")
    with pytest.raises(ChatRateLimitedError) as client_exc:
        await service.check_client_limit("client", "request-2")
    assert client_exc.value.scope == "client_minute"
    assert client_exc.value.retry_after == 60

    lease_id = await service.acquire_stream_lease("request-1")
    with pytest.raises(ChatRateLimitedError) as lease_exc:
        await service.acquire_stream_lease("request-2")
    assert lease_exc.value.scope == "concurrency"
    assert lease_exc.value.retry_after == 30
    await service.release_stream_lease(lease_id)

    await service.consume_provider_attempt("request-1")
    with pytest.raises(ChatRateLimitedError) as quota_exc:
        await service.consume_provider_attempt("request-2")
    assert quota_exc.value.scope == "global_quota"
    assert quota_exc.value.retry_after == DAY_MS // 1000


@pytest.mark.asyncio
async def test_service_fails_closed_without_store() -> None:
    settings = make_settings()
    service = ChatProtectionService(settings, None)

    with pytest.raises(ChatProtectionUnavailableError):
        await service.check_client_limit("client", "request")
    with pytest.raises(ChatProtectionUnavailableError):
        await service.acquire_stream_lease("request")
    with pytest.raises(ChatProtectionUnavailableError):
        await service.consume_provider_attempt("request")
    with pytest.raises(ChatProtectionUnavailableError):
        await service.get_cached_faq("cache-key")


@pytest.mark.asyncio
@pytest.mark.parametrize("app_env", ["development", "test"])
async def test_non_production_uses_isolated_in_memory_store_even_with_upstash_configured(
    app_env: str,
) -> None:
    settings = make_settings(
        app_env=app_env,
        upstash_redis_rest_url="https://example.upstash.io",
        upstash_redis_rest_token="test-token",
    )
    service = build_chat_protection(settings)

    assert isinstance(service.store, InMemoryChatStore)
    await service.aclose()


@pytest.mark.asyncio
async def test_production_uses_upstash_and_fails_closed_without_it() -> None:
    configured = make_settings(
        app_env="production",
        enable_docs=False,
        upstash_redis_rest_url="https://example.upstash.io",
        upstash_redis_rest_token="test-token",
    )
    service = build_chat_protection(configured)
    assert isinstance(service.store, UpstashChatStore)
    await service.aclose()

    missing = make_settings(
        app_env="production",
        enable_docs=False,
        upstash_redis_rest_url="",
        upstash_redis_rest_token=None,
    )
    unavailable_service = build_chat_protection(missing)
    assert unavailable_service.store is None
    await unavailable_service.aclose()


@pytest.mark.asyncio
async def test_in_memory_uses_separate_development_quotas() -> None:
    settings = make_settings(
        rate_limit_per_minute=1,
        rate_limit_per_day=1,
        global_daily_call_limit=1,
        development_rate_limit_per_minute=2,
        development_rate_limit_per_day=3,
        development_global_daily_call_limit=2,
    )
    store = InMemoryChatStore(settings)

    assert (await store.check_client_limit("client", "1", 0)).allowed is True
    assert (await store.check_client_limit("client", "2", 0)).allowed is True
    assert (await store.check_client_limit("client", "3", 0)).reason == "minute"
    assert (await store.check_client_limit("client", "3", 60001)).allowed is True
    day_denied = await store.check_client_limit("client", "4", 60001)
    assert day_denied.reason == "day"
    assert day_denied.retry_after_ms == DAY_MS - 60001

    assert (await store.consume_attempt("attempt-1", 0)).allowed is True
    assert (await store.consume_attempt("attempt-2", 0)).allowed is True
    assert (await store.consume_attempt("attempt-3", 0)).allowed is False


@pytest.mark.parametrize(
    ("seconds", "expected"),
    [
        (1, "1 second"),
        (60, "1 minute"),
        (90, "1 minute 30 seconds"),
        (3600, "1 hour"),
        (78581, "21 hours 49 minutes 41 seconds"),
        (86400, "1 day"),
        (90061, "1 day 1 hour 1 minute 1 second"),
    ],
)
def test_format_retry_after_uses_actual_remaining_duration(seconds: int, expected: str) -> None:
    assert format_retry_after(seconds) == expected


@pytest.mark.asyncio
async def test_cache_write_failure_does_not_raise() -> None:
    settings = make_settings(
        upstash_redis_rest_url="https://example.upstash.io",
        upstash_redis_rest_token="test-token",
    )
    store = UpstashChatStore(
        settings,
        transport=httpx.MockTransport(lambda request: httpx.Response(503)),
    )
    service = ChatProtectionService(settings, store)

    await service.save_cached_faq("cache-key", "answer", "openrouter/free", "stop")
    await service.aclose()
