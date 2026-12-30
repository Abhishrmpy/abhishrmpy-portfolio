from __future__ import annotations

import asyncio
import json
import logging
from pathlib import Path

import httpx
import pytest

from app.ai.openrouter import (
    OpenRouterNotConfiguredError,
    OpenRouterProviderError,
    OpenRouterService,
    OpenRouterTimeoutError,
    StreamDone,
    StreamFailure,
    StreamToken,
)
from app.config import Settings

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"
MESSAGES = [{"role": "user", "content": "What are your skills?"}]
ZERO_PRICE = {"max_price": {"prompt": 0, "completion": 0, "request": 0}}


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "knowledge_dir": KNOWLEDGE_DIR,
        "app_env": "test",
        "log_json": True,
        "openrouter_api_key": "test-secret-key",
        "openrouter_model": "openrouter/free",
        "openrouter_fallback_models": "",
        "openrouter_base_url": "https://openrouter.test/api/v1",
        "openrouter_connect_timeout": 0.5,
        "openrouter_read_timeout": 0.5,
        "openrouter_total_timeout": 2.0,
        "_env_file": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def sse_response(*chunks: str, status_code: int = 200) -> httpx.Response:
    body = "".join(f"data: {chunk}\n\n" for chunk in chunks).encode()
    return httpx.Response(
        status_code,
        content=body,
        headers={"Content-Type": "text/event-stream"},
    )


def token_chunk(content: str, *, model: str = "openrouter/free") -> str:
    return json.dumps(
        {
            "model": model,
            "choices": [{"delta": {"content": content}, "finish_reason": None}],
        }
    )


def done_chunk(*, model: str = "openrouter/free", reason: str = "stop") -> str:
    return json.dumps(
        {
            "model": model,
            "choices": [{"delta": {}, "finish_reason": reason}],
        }
    )


@pytest.mark.asyncio
async def test_stream_sends_free_zero_price_payload_and_parses_sse() -> None:
    requests: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        body = (
            ": OPENROUTER PROCESSING\n\n"
            "data: not-json\n\n"
            f"data: {token_chunk('Hello')}\n\n"
            f"data: {token_chunk(' world')}\n\n"
            f"data: {done_chunk()}\n\n"
            "data: [DONE]\n\n"
        )
        return httpx.Response(
            200,
            content=body.encode(),
            headers={"Content-Type": "text/event-stream"},
        )

    service = OpenRouterService(make_settings(), transport=httpx.MockTransport(handler))
    stream = await service.open_stream(MESSAGES)
    events = [event async for event in stream.events()]

    assert events == [
        StreamToken("Hello"),
        StreamToken(" world"),
        StreamDone(model="openrouter/free", finish_reason="stop"),
    ]
    assert stream.response.is_closed is True
    assert stream.client.is_closed is True

    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert str(request.url) == "https://openrouter.test/api/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer test-secret-key"
    assert request.headers["accept"] == "text/event-stream"
    payload = json.loads(request.content)
    assert payload == {
        "model": "openrouter/free",
        "messages": MESSAGES,
        "stream": True,
        "max_tokens": 1000,
        "temperature": 0.3,
        "provider": ZERO_PRICE,
    }


@pytest.mark.asyncio
async def test_unconfigured_service_makes_no_request() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return sse_response(token_chunk("unused"), done_chunk())

    service = OpenRouterService(
        make_settings(openrouter_api_key=None),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(OpenRouterNotConfiguredError):
        await service.open_stream(MESSAGES)
    assert calls == 0


@pytest.mark.asyncio
async def test_retryable_failure_falls_back_to_next_free_model() -> None:
    requests: list[httpx.Request] = []
    responses: list[httpx.Response] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if len(requests) == 1:
            response = httpx.Response(
                429,
                json={"error": {"message": "provider-secret-rate-detail"}},
            )
        else:
            response = sse_response(
                token_chunk("fallback answer", model="google/gemma-4-31b-it:free"),
                done_chunk(model="google/gemma-4-31b-it:free"),
            )
        responses.append(response)
        return response

    service = OpenRouterService(
        make_settings(openrouter_fallback_models="google/gemma-4-31b-it:free, z-ai/glm-5.3:free"),
        transport=httpx.MockTransport(handler),
    )
    stream = await service.open_stream(MESSAGES)
    events = [event async for event in stream.events()]

    assert [json.loads(request.content)["model"] for request in requests] == [
        "openrouter/free",
        "google/gemma-4-31b-it:free",
    ]
    assert responses[0].is_closed is True
    assert events == [
        StreamToken("fallback answer"),
        StreamDone(model="google/gemma-4-31b-it:free", finish_reason="stop"),
    ]


@pytest.mark.asyncio
async def test_non_retryable_payment_error_does_not_try_fallback() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(402, json={"error": {"message": "credits required"}})

    service = OpenRouterService(
        make_settings(openrouter_fallback_models="google/gemma-4-31b-it:free"),
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(OpenRouterProviderError) as exc_info:
        await service.open_stream(MESSAGES)

    assert exc_info.value.status_code == 402
    assert exc_info.value.retryable is False
    assert "free-only" in str(exc_info.value)
    assert calls == 1


@pytest.mark.asyncio
async def test_connect_timeout_falls_back_within_budget() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectTimeout("timed out", request=request)
        return sse_response(token_chunk("ok"), done_chunk())

    service = OpenRouterService(
        make_settings(openrouter_fallback_models="google/gemma-4-31b-it:free"),
        transport=httpx.MockTransport(handler),
    )
    stream = await service.open_stream(MESSAGES)
    events = [event async for event in stream.events()]

    assert calls == 2
    assert events[0] == StreamToken("ok")
    assert isinstance(events[-1], StreamDone)


@pytest.mark.asyncio
async def test_total_timeout_cancels_pending_open() -> None:
    class SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(10)
            return sse_response(done_chunk())

    service = OpenRouterService(
        make_settings(
            openrouter_total_timeout=0.05,
            openrouter_connect_timeout=0.05,
            openrouter_read_timeout=0.05,
        ),
        transport=SlowTransport(),
    )
    with pytest.raises(OpenRouterTimeoutError):
        await asyncio.wait_for(service.open_stream(MESSAGES), timeout=1.0)


@pytest.mark.asyncio
async def test_external_total_timeout_override_is_enforced() -> None:
    class SlowTransport(httpx.AsyncBaseTransport):
        async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
            await asyncio.sleep(10)
            return sse_response(done_chunk())

    service = OpenRouterService(
        make_settings(openrouter_total_timeout=10.0),
        transport=SlowTransport(),
    )
    with pytest.raises(OpenRouterTimeoutError):
        await asyncio.wait_for(service.open_stream(MESSAGES, total_timeout=0.05), timeout=1.0)


@pytest.mark.asyncio
async def test_nonpositive_total_timeout_fails_before_provider_request() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return sse_response(done_chunk())

    service = OpenRouterService(make_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(OpenRouterTimeoutError):
        await service.open_stream(MESSAGES, total_timeout=0)
    assert calls == 0


@pytest.mark.asyncio
async def test_stream_timeout_emits_failure_and_closes_provider() -> None:
    class SlowStream(httpx.AsyncByteStream):
        def __init__(self) -> None:
            self.closed = False

        async def __aiter__(self):
            yield f"data: {token_chunk('Hi')}\n\n".encode()
            await asyncio.sleep(10)

        async def aclose(self) -> None:
            self.closed = True

    provider_stream = SlowStream()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            stream=provider_stream,
            headers={"Content-Type": "text/event-stream"},
        )

    service = OpenRouterService(
        make_settings(
            openrouter_total_timeout=0.1,
            openrouter_connect_timeout=0.1,
            openrouter_read_timeout=0.1,
        ),
        transport=httpx.MockTransport(handler),
    )
    stream = await service.open_stream(MESSAGES)
    events = [event async for event in stream.events()]

    assert events[0] == StreamToken("Hi")
    assert isinstance(events[1], StreamFailure)
    assert events[1].code == "llm_timeout"
    assert provider_stream.closed is True
    assert stream.response.is_closed is True
    assert stream.client.is_closed is True


@pytest.mark.asyncio
async def test_stream_error_event_and_malformed_chunks_are_safe() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            content=(b'data: not-json\n\ndata: {"error":{"message":"provider-secret-error"}}\n\n'),
            headers={"Content-Type": "text/event-stream"},
        )

    service = OpenRouterService(make_settings(), transport=httpx.MockTransport(handler))
    stream = await service.open_stream(MESSAGES)
    events = [event async for event in stream.events()]

    assert len(events) == 1
    assert isinstance(events[0], StreamFailure)
    assert events[0].code == "llm_unavailable"
    assert "provider-secret-error" not in events[0].message


@pytest.mark.asyncio
async def test_consumer_cancellation_closes_provider_response_and_client() -> None:
    class BlockingStream(httpx.AsyncByteStream):
        def __init__(self) -> None:
            self.closed = False

        async def __aiter__(self):
            yield f"data: {token_chunk('First')}\n\n".encode()
            await asyncio.Event().wait()

        async def aclose(self) -> None:
            self.closed = True
            self.closed_count += 1

        closed_count = 0

    provider_stream = BlockingStream()

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            stream=provider_stream,
            headers={"Content-Type": "text/event-stream"},
        )

    service = OpenRouterService(make_settings(), transport=httpx.MockTransport(handler))
    stream = await service.open_stream(MESSAGES)
    events = stream.events()
    first = await anext(events)
    assert first == StreamToken("First")
    assert provider_stream.closed is False

    await events.aclose()

    assert provider_stream.closed is True
    assert provider_stream.closed_count == 1
    assert stream.response.is_closed is True
    assert stream.client.is_closed is True
    await stream.aclose()
    assert provider_stream.closed_count == 1


@pytest.mark.asyncio
async def test_failure_logs_do_not_include_credentials(
    caplog: pytest.LogCaptureFixture,
) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            401,
            json={"error": {"message": "provider echoed test-secret-key"}},
        )

    service = OpenRouterService(make_settings(), transport=httpx.MockTransport(handler))
    with caplog.at_level(logging.WARNING, logger="app.ai.openrouter"):
        with pytest.raises(OpenRouterProviderError) as exc_info:
            await service.open_stream(MESSAGES)

    assert "test-secret-key" not in str(exc_info.value)
    logged = " ".join(
        record.getMessage() + " " + " ".join(f"{k}={v!r}" for k, v in record.__dict__.items())
        for record in caplog.records
    )
    assert "test-secret-key" not in logged
    assert any(getattr(record, "event", None) == "llm_http_error" for record in caplog.records)
