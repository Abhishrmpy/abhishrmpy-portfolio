from __future__ import annotations

import asyncio
import json
import logging
import time
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai.openrouter import OpenRouterService
from app.api.chat import _llm_timeout_budget, _rate_limit_app_error
from app.chat_protection import (
    ChatProtectionService,
    ChatRateLimitedError,
    InMemoryChatStore,
    UpstashChatStore,
)
from app.config import Settings
from app.main import create_app

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "knowledge_dir": KNOWLEDGE_DIR,
        "app_env": "test",
        "log_json": False,
        "openrouter_api_key": "test-secret",
        "chat_api_enabled": True,
        "_env_file": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def parse_sse(body: str) -> list[tuple[str, dict[str, object]]]:
    events: list[tuple[str, dict[str, object]]] = []
    for block in body.replace("\r\n", "\n").split("\n\n"):
        if not block.strip():
            continue
        event_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith(":"):
                continue
            if line.startswith("event:"):
                event_name = line[6:].strip()
            elif line.startswith("data:"):
                data_lines.append(line[5:].lstrip())
        if data_lines:
            events.append((event_name, json.loads("\n".join(data_lines))))
    return events


def sse_response(
    text: str = "Approved answer.",
    *,
    model: str = "openrouter/free",
    finish_reason: str = "stop",
) -> httpx.Response:
    body = (
        f'data: {{"model":{json.dumps(model)},"choices":[{{"delta":{{"content":{json.dumps(text)}}},'
        '"finish_reason":null}]}\n\n'
        f'data: {{"model":{json.dumps(model)},"choices":[{{"delta":{{}},"finish_reason":'
        f"{json.dumps(finish_reason)}}}]}}\n\n"
        "data: [DONE]\n\n"
    )
    return httpx.Response(200, content=body.encode(), headers={"Content-Type": "text/event-stream"})


def make_app(settings: Settings, handler: httpx.MockTransport) -> object:
    app = create_app(settings)
    app.state.openrouter = OpenRouterService(settings, transport=handler)
    return app


def test_client_rate_limit_returns_429_with_retry_after_and_does_not_call_provider() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return sse_response("Limited answer.")

    settings = make_settings(
        development_rate_limit_per_minute=3,
        development_rate_limit_per_day=10,
        cache_enabled=False,
    )
    app = make_app(settings, httpx.MockTransport(handler))
    with TestClient(app) as client:
        for _ in range(3):
            response = client.post("/api/chat", json={"message": "Hello"})
            assert response.status_code == 200
        denied = client.post("/api/chat", json={"message": "Hello"})

    assert denied.status_code == 429
    error = denied.json()["error"]
    assert error["code"] == "rate_limited"
    assert error["retryable"] is True
    assert "Too many requests" in error["message"]
    assert "try again in" in error["message"]
    assert "shortly" not in error["message"]
    assert int(denied.headers["Retry-After"]) >= 1
    assert len(calls) == 3


def test_trusted_proxy_headers_identify_clients_for_rate_limits() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return sse_response("Proxy answer.")

    settings = make_settings(
        trust_proxy_headers=True,
        development_rate_limit_per_minute=1,
        development_rate_limit_per_day=10,
        cache_enabled=False,
    )
    app = make_app(settings, httpx.MockTransport(handler))
    with TestClient(app) as client:
        first = client.post(
            "/api/chat", json={"message": "Hello"}, headers={"X-Forwarded-For": "203.0.113.1"}
        )
        second = client.post(
            "/api/chat", json={"message": "Hello"}, headers={"X-Forwarded-For": "203.0.113.1"}
        )
        third = client.post(
            "/api/chat", json={"message": "Hello"}, headers={"X-Forwarded-For": "203.0.113.2"}
        )

    assert first.status_code == 200
    assert second.status_code == 429
    assert third.status_code == 200
    assert len(calls) == 2


def test_global_quota_counts_fallback_attempts_and_returns_429() -> None:
    attempts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        attempts.append(model)
        if len(attempts) == 1:
            return httpx.Response(503, json={"error": {"message": "primary unavailable"}})
        return sse_response("Fallback answer.", model=model)

    settings = make_settings(
        openrouter_fallback_models="google/gemma-4-31b-it:free",
        development_global_daily_call_limit=2,
        development_rate_limit_per_minute=10,
        development_rate_limit_per_day=10,
        cache_enabled=False,
    )
    app = make_app(settings, httpx.MockTransport(handler))
    store = app.state.chat_protection.store

    with TestClient(app) as client:
        first = client.post("/api/chat", json={"message": "Hello"})
        second = client.post("/api/chat", json={"message": "Hello"})

    assert first.status_code == 200
    assert parse_sse(first.text)[-1][0] == "done"
    assert attempts == ["particle-ai/particle-1:free", "google/gemma-4-31b-it:free"]
    assert second.status_code == 429
    error = second.json()["error"]
    assert error["code"] == "rate_limited"
    assert int(second.headers["Retry-After"]) >= 1
    assert len(attempts) == 2
    assert store._leases == {}


def test_global_concurrency_limit_rejects_third_stream_and_cleans_up_lease() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return sse_response("Concurrent answer.")

    settings = make_settings(
        max_concurrent_generations=2,
        development_rate_limit_per_minute=10,
        development_rate_limit_per_day=10,
        cache_enabled=False,
    )
    app = make_app(settings, httpx.MockTransport(handler))
    store = app.state.chat_protection.store
    now_ms = int(time.time() * 1000)
    assert asyncio.run(store.acquire_lease("held-1", now_ms, 90_000)).acquired is True
    assert asyncio.run(store.acquire_lease("held-2", now_ms, 90_000)).acquired is True

    with TestClient(app) as client:
        busy = client.post("/api/chat", json={"message": "Hello"})
        assert busy.status_code == 429
        assert "busy" in busy.json()["error"]["message"]
        assert int(busy.headers["Retry-After"]) >= 1
        assert calls == []

        asyncio.run(store.release_lease("held-1"))
        ok = client.post("/api/chat", json={"message": "Hello"})

    assert ok.status_code == 200
    assert len(calls) == 1
    assert set(store._leases) == {"held-2"}
    asyncio.run(store.release_lease("held-2"))


def test_approved_faq_without_history_is_cached_and_provider_is_skipped() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return sse_response(f"Answer {len(calls)}.")

    settings = make_settings(
        development_rate_limit_per_minute=10,
        development_rate_limit_per_day=10,
        cache_enabled=True,
        cache_ttl_seconds=3600,
    )
    app = make_app(settings, httpx.MockTransport(handler))
    store = app.state.chat_protection.store
    message = "What are your skills?"

    with TestClient(app) as client:
        first = client.post("/api/chat", json={"message": message})
        second = client.post("/api/chat", json={"message": message})
        with_history = client.post(
            "/api/chat",
            json={
                "message": message,
                "history": [
                    {"role": "user", "content": "Hello"},
                    {"role": "assistant", "content": "Hi"},
                ],
            },
        )
        unapproved = client.post("/api/chat", json={"message": "A non-FAQ question"})

    assert first.status_code == second.status_code == 200
    assert parse_sse(first.text) == parse_sse(second.text)
    assert parse_sse(second.text) == [
        ("token", {"delta": "Answer 1."}),
        ("done", {"model": "openrouter/free", "finish_reason": "stop"}),
    ]
    assert with_history.status_code == 200
    assert "Answer 2." in with_history.text
    assert unapproved.status_code == 200
    assert "Answer 3." in unapproved.text
    assert len(calls) == 3
    assert len(store._cache) == 1


def test_cache_skips_truncated_failed_and_aborted_responses() -> None:
    responses = [
        sse_response("Truncated answer.", finish_reason="length"),
        httpx.Response(
            200,
            content=b'data: {"error":{"message":"provider-secret-failure"}}\n\n',
            headers={"Content-Type": "text/event-stream"},
        ),
        sse_response("Complete answer."),
        sse_response("Should not be requested."),
    ]
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return responses.pop(0)

    settings = make_settings(development_rate_limit_per_minute=10, development_rate_limit_per_day=10)
    app = make_app(settings, httpx.MockTransport(handler))
    store = app.state.chat_protection.store
    payload = {"message": "What are your skills?"}

    with TestClient(app) as client:
        first = client.post("/api/chat", json=payload)
        second = client.post("/api/chat", json=payload)
        third = client.post("/api/chat", json=payload)
        fourth = client.post("/api/chat", json=payload)

    assert first.status_code == second.status_code == 200
    assert parse_sse(first.text)[-1] == ("done", {"model": "openrouter/free", "finish_reason": "length"})
    assert parse_sse(second.text)[0][0] == "error"
    assert "provider-secret-failure" not in second.text
    assert len(store._cache) == 1
    assert third.status_code == fourth.status_code == 200
    assert parse_sse(third.text) == parse_sse(fourth.text)
    assert parse_sse(fourth.text) == [
        ("token", {"delta": "Complete answer."}),
        ("done", {"model": "openrouter/free", "finish_reason": "stop"}),
    ]
    assert calls == 3


def test_knowledge_change_invalidates_faq_cache(knowledge_copy: Path) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return sse_response(f"Answer {len(calls)}.")

    settings = make_settings(
        knowledge_dir=knowledge_copy,
        development_rate_limit_per_minute=3,
        development_rate_limit_per_day=10,
    )
    app = make_app(settings, httpx.MockTransport(handler))
    payload = {"message": "Tell me about yourself"}

    with TestClient(app) as client:
        first = client.post("/api/chat", json=payload)
        cached = client.post("/api/chat", json=payload)
        about_me = knowledge_copy / "about-me.md"
        content = about_me.read_text(encoding="utf-8")
        about_me.write_text(
            content.replace("- Name: Abhishek Sharma", "- Name: Abhishek Sharma Updated", 1),
            encoding="utf-8",
        )
        changed = client.post("/api/chat", json=payload)

    assert first.status_code == cached.status_code == changed.status_code == 200
    assert parse_sse(first.text) == parse_sse(cached.text)
    assert "Answer 1." in first.text
    assert "Answer 2." in changed.text
    assert len(calls) == 2


def test_production_fails_closed_without_quota_storage() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return sse_response("Should not be called.")

    settings = make_settings(
        app_env="production",
        enable_docs=False,
        openrouter_api_key="test-secret",
        chat_api_enabled=True,
    )
    app = make_app(settings, httpx.MockTransport(handler))
    assert app.state.chat_protection.store is None

    with TestClient(app) as client:
        response = client.post("/api/chat", json={"message": "Hello"})

    assert response.status_code == 503
    error = response.json()["error"]
    assert error["code"] == "chat_unavailable"
    assert error["retryable"] is True
    assert response.headers["Retry-After"] == "5"
    assert calls == []
    assert "test-secret" not in response.text


def test_rate_limit_message_uses_actual_retry_duration() -> None:
    daily = _rate_limit_app_error(ChatRateLimitedError(retry_after=78581, scope="client_day"))
    assert daily.status_code == 429
    assert daily.headers == {"Retry-After": "78581"}
    assert daily.message == (
        "Daily AI request limit reached. Please try again in 21 hours 49 minutes 41 seconds."
    )

    busy = _rate_limit_app_error(ChatRateLimitedError(retry_after=30, scope="concurrency"))
    assert busy.message == "The AI assistant is busy right now. Please try again in 30 seconds."


def test_llm_timeout_budget_reserves_redis_retries_cache_and_cleanup() -> None:
    settings = make_settings(
        app_env="production",
        upstash_redis_rest_url="https://example.upstash.io",
        upstash_redis_rest_token="test-token",
        upstash_redis_timeout_seconds=5.0,
        openrouter_total_timeout=45.0,
    )

    assert _llm_timeout_budget(settings, 0.0, has_cache_write=False) == 45.0
    assert _llm_timeout_budget(settings, 10.0, has_cache_write=False) == 38.5
    assert _llm_timeout_budget(settings, 10.0, has_cache_write=True) == 28.0
    assert _llm_timeout_budget(settings, 60.0, has_cache_write=False) == 0.0
    local_settings = make_settings(
        app_env="development",
        upstash_redis_rest_url="https://example.upstash.io",
        upstash_redis_rest_token="test-token",
    )
    assert _llm_timeout_budget(local_settings, 10.0, has_cache_write=False) == 45.0
    assert _llm_timeout_budget(local_settings, 20.0, has_cache_write=True) == 39.0


def test_stream_releases_redis_lease_only_once() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return sse_response("Answer.")

    class CountingStore(InMemoryChatStore):
        releases = 0

        async def release_lease(self, lease_id: str) -> None:
            self.releases += 1
            await super().release_lease(lease_id)

    settings = make_settings(
        openrouter_api_key="test-secret",
        development_rate_limit_per_minute=10,
        development_rate_limit_per_day=10,
        cache_enabled=False,
    )
    app = create_app(settings)
    app.state.openrouter = OpenRouterService(settings, transport=httpx.MockTransport(handler))
    store = CountingStore(settings)
    app.state.chat_protection.store = store

    with TestClient(app) as client:
        response = client.post("/api/chat", json={"message": "Hello"})

    assert response.status_code == 200
    assert len(calls) == 1
    assert store.releases == 1


def test_production_fails_closed_when_redis_is_unavailable(
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(json.loads(request.content)["model"])
        return sse_response("Should not be called.")

    settings = make_settings(
        app_env="production",
        enable_docs=False,
        openrouter_api_key="test-secret",
        chat_api_enabled=True,
        upstash_redis_rest_url="https://example.upstash.io",
        upstash_redis_rest_token="upstash-secret-token",
    )
    app = create_app(settings)
    app.state.openrouter = OpenRouterService(settings, transport=httpx.MockTransport(handler))
    unavailable_store = UpstashChatStore(
        settings,
        transport=httpx.MockTransport(lambda request: httpx.Response(503, json={"error": "down"})),
    )
    app.state.chat_protection = ChatProtectionService(settings, unavailable_store)

    with caplog.at_level(logging.WARNING):
        with TestClient(app) as client:
            response = client.post("/api/chat", json={"message": "Hello"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "chat_unavailable"
    assert response.headers["Retry-After"] == "5"
    assert calls == []
    assert "test-secret" not in response.text
    assert "upstash-secret-token" not in response.text
    assert "upstash-secret-token" not in caplog.text
    failure_records = [
        record for record in caplog.records if getattr(record, "event", None) == "chat_protection_unavailable"
    ]
    assert len(failure_records) == 1
    record = failure_records[0]
    assert record.error_type == "ChatProtectionUnavailableError"
    assert record.cause_type == "UpstashRedisError"
    assert record.root_cause_type == "UpstashRedisError"
    assert record.upstream_status == 503
    assert record.redis_error_code is None
