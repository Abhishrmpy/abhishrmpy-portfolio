from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx
import pytest

from app.chat_protection import (
    AttemptDecision,
    ChatProtectionUnavailableError,
    LeaseDecision,
    LimitDecision,
    StoredAnswer,
    UpstashChatStore,
)
from app.config import Settings
from app.upstash import UpstashRedisClient, UpstashRedisError

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "knowledge_dir": KNOWLEDGE_DIR,
        "app_env": "test",
        "log_json": False,
        "_env_file": None,
        "upstash_redis_rest_url": "https://example.upstash.io/",
        "upstash_redis_rest_token": "test-upstash-token",
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def make_client(transport: httpx.AsyncBaseTransport) -> UpstashRedisClient:
    return UpstashRedisClient(
        "https://example.upstash.io/",
        "test-upstash-token",
        timeout=1.0,
        transport=transport,
    )


@pytest.mark.asyncio
async def test_upstash_client_sends_command_with_bearer_token_and_returns_result() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"result": "PONG"})

    client = make_client(httpx.MockTransport(handler))
    try:
        result = await client.command("PING")
    finally:
        await client.aclose()

    assert result == "PONG"
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://example.upstash.io"
    assert request.headers["authorization"] == "Bearer test-upstash-token"
    assert json.loads(request.content) == ["PING"]


@pytest.mark.asyncio
async def test_upstash_client_eval_builds_redis_eval_array() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"result": [1, 0, 1]})

    client = make_client(httpx.MockTransport(handler))
    try:
        result = await client.eval("return {1}", ["key-a", "key-b"], [42, "arg"])
    finally:
        await client.aclose()

    assert result == [1, 0, 1]
    assert json.loads(requests[0].content) == ["EVAL", "return {1}", 2, "key-a", "key-b", 42, "arg"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500, json={"error": "internal"}),
        httpx.Response(200, json={"error": "WRONGPASS"}),
        httpx.Response(200, json={"unexpected": True}),
        httpx.Response(200, content=b"not-json"),
    ],
)
async def test_upstash_client_maps_errors_without_leaking_token(response: httpx.Response) -> None:
    client = make_client(httpx.MockTransport(lambda request: response))
    try:
        with pytest.raises(UpstashRedisError) as exc_info:
            await client.command("GET", "key")
    finally:
        await client.aclose()

    assert "test-upstash-token" not in str(exc_info.value)
    assert "Bearer" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_upstash_client_maps_transport_errors() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise httpx.ConnectError("connection failed", request=request)

    client = make_client(httpx.MockTransport(handler))
    try:
        with pytest.raises(UpstashRedisError):
            await client.command("PING")
    finally:
        await client.aclose()

    assert calls == 2


@pytest.mark.asyncio
async def test_upstash_client_retries_safe_connect_failure_once() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            raise httpx.ConnectTimeout("connect timed out", request=request)
        return httpx.Response(200, json={"result": "PONG"})

    client = make_client(httpx.MockTransport(handler))
    try:
        assert await client.command("PING") == "PONG"
    finally:
        await client.aclose()

    assert len(requests) == 2
    assert [json.loads(request.content) for request in requests] == [["PING"], ["PING"]]


@pytest.mark.asyncio
async def test_upstash_client_retries_connect_error_before_eval_is_sent() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            raise httpx.ConnectError("connection reset during handshake", request=request)
        return httpx.Response(200, json={"result": [1, 0, 0, 1]})

    client = make_client(httpx.MockTransport(handler))
    try:
        result = await client.eval("return {1}", ["key-a"], [7])
    finally:
        await client.aclose()

    assert result == [1, 0, 0, 1]
    assert len(requests) == 2
    assert [json.loads(request.content) for request in requests] == [
        ["EVAL", "return {1}", 1, "key-a", 7],
        ["EVAL", "return {1}", 1, "key-a", 7],
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize("error_type", [httpx.ReadTimeout, httpx.WriteTimeout])
async def test_upstash_client_does_not_retry_ambiguous_command_failures(
    error_type: type[httpx.TimeoutException],
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        raise error_type("ambiguous timeout", request=request)

    client = make_client(httpx.MockTransport(handler))
    try:
        with pytest.raises(UpstashRedisError):
            await client.command("EVAL", "return 1", 0)
    finally:
        await client.aclose()

    assert calls == 1


@pytest.mark.asyncio
async def test_upstash_store_executes_atomic_scripts_and_parses_results() -> None:
    requests: list[list[object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        command = json.loads(request.content)
        requests.append(command)
        assert command[0] == "EVAL"
        keys = command[3 : 3 + int(command[2])]
        if keys[0].endswith(":minute"):
            return httpx.Response(200, json={"result": [0, 1, 1500, 3]})
        if keys[0] == "abhi:m5:streams:active":
            if command[1].find("redis.call('ZREM',") >= 0:
                return httpx.Response(200, json={"result": 1})
            return httpx.Response(200, json={"result": [0, 3000, 2]})
        if keys[0] == "abhi:m5:quota:provider_attempts":
            return httpx.Response(200, json={"result": [0, 4000, 40]})
        raise AssertionError(f"Unexpected Redis keys: {keys}")

    settings = make_settings(
        rate_limit_per_minute=3,
        rate_limit_per_day=10,
        global_daily_call_limit=40,
        max_concurrent_generations=2,
    )
    store = UpstashChatStore(settings, transport=httpx.MockTransport(handler))

    assert await store.check_client_limit("client-hash", "member", 1000) == LimitDecision(
        False, 1500, "minute"
    )
    assert await store.acquire_lease("lease-1", 1000, 90000) == LeaseDecision(False, 3000)
    await store.release_lease("lease-1")
    assert await store.consume_attempt("attempt-1", 1000) == AttemptDecision(False, 4000)
    await store.aclose()

    client_command = requests[0]
    assert client_command[2] == 2
    assert client_command[3] == "abhi:m5:rl:{client-hash}:minute"
    assert client_command[4] == "abhi:m5:rl:{client-hash}:day"
    assert client_command[5:] == [1000, 60000, 86400000, 3, 10, "member"]

    lease_command = requests[1]
    assert lease_command[2] == 1
    assert lease_command[4:] == [1000, 90000, 2, "lease-1"]

    quota_command = requests[3]
    assert quota_command[2] == 1
    assert quota_command[4:] == [1000, 86400000, 40, "attempt-1"]


@pytest.mark.asyncio
async def test_upstash_store_cache_uses_expiring_json_value() -> None:
    commands: list[list[object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        command = json.loads(request.content)
        commands.append(command)
        if command[0] == "GET":
            return httpx.Response(
                200,
                json={
                    "result": json.dumps(
                        {"answer": "Cached answer.", "model": "openrouter/free", "finish_reason": "stop"}
                    )
                },
            )
        if command[0] == "SET":
            return httpx.Response(200, json={"result": "OK"})
        raise AssertionError(f"Unexpected command: {command}")

    store = UpstashChatStore(make_settings(), transport=httpx.MockTransport(handler))
    answer = StoredAnswer(answer="Cached answer.", model="openrouter/free")
    await store.set_cached_answer("cache-key", answer, ttl_seconds=3600, now_ms=1000)
    assert await store.get_cached_answer("cache-key", 1000) == answer
    await store.aclose()

    assert commands[0] == [
        "SET",
        "cache-key",
        '{"answer":"Cached answer.","model":"openrouter/free","finish_reason":"stop"}',
        "EX",
        3600,
    ]
    assert commands[1] == ["GET", "cache-key"]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "cached",
    [
        None,
        "not-json",
        json.dumps({"answer": "", "model": "m"}),
        json.dumps({"answer": "x", "model": "m", "finish_reason": "length"}),
    ],
)
async def test_upstash_store_rejects_missing_or_incomplete_cache_entries(cached: object) -> None:
    store = UpstashChatStore(
        make_settings(),
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json={"result": cached})),
    )
    assert await store.get_cached_answer("cache-key", 1000) is None
    await store.aclose()


@pytest.mark.asyncio
async def test_upstash_store_fails_closed_on_redis_error() -> None:
    store = UpstashChatStore(
        make_settings(),
        transport=httpx.MockTransport(lambda request: httpx.Response(503)),
    )
    with pytest.raises(ChatProtectionUnavailableError):
        await store.check_client_limit("client-hash", "member", 1000)
    await store.aclose()


@pytest.mark.asyncio
async def test_upstash_client_strips_quoted_credentials_before_request() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(200, json={"result": "PONG"})

    client = UpstashRedisClient(
        '"https://example.upstash.io/"',
        "'test-upstash-token'",
        timeout=1.0,
        transport=httpx.MockTransport(handler),
    )
    try:
        assert await client.command("PING") == "PONG"
    finally:
        await client.aclose()

    assert str(requests[0].url) == "https://example.upstash.io"
    assert requests[0].headers["authorization"] == "Bearer test-upstash-token"


@pytest.mark.asyncio
async def test_upstash_client_records_upstream_status_on_http_error() -> None:
    client = make_client(httpx.MockTransport(lambda request: httpx.Response(401, json={"error": "no"})))
    try:
        with pytest.raises(UpstashRedisError) as exc_info:
            await client.command("PING")
    finally:
        await client.aclose()

    assert exc_info.value.upstream_status == 401
    assert "test-upstash-token" not in str(exc_info.value)


@pytest.mark.asyncio
async def test_upstash_client_records_sanitized_redis_error_code() -> None:
    client = make_client(
        httpx.MockTransport(
            lambda request: httpx.Response(
                200,
                json={"error": "WRONGPASS invalid or missing auth token. test-upstash-token"},
            )
        )
    )
    try:
        with pytest.raises(UpstashRedisError) as exc_info:
            await client.command("EVAL", "return {1}", 0)
    finally:
        await client.aclose()

    assert exc_info.value.upstream_status == 200
    assert exc_info.value.error_code == "WRONGPASS"
    assert "test-upstash-token" not in str(exc_info.value)


def test_upstash_client_recreates_http_client_across_event_loops() -> None:
    requests: list[list[object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return httpx.Response(200, json={"result": "PONG"})

    client = make_client(httpx.MockTransport(handler))

    assert asyncio.run(client.command("PING")) == "PONG"
    assert asyncio.run(client.command("PING")) == "PONG"
    asyncio.run(client.aclose())

    assert requests == [["PING"], ["PING"]]
