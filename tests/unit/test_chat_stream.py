from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator

import pytest

from app.ai.openrouter import StreamDone, StreamFailure, StreamToken
from app.api.chat import _sse_event_generator


class FakeStream:
    def __init__(self, events: list[object] | None = None, *, block: bool = False) -> None:
        self._events = events or []
        self._block = block
        self.closed = 0

    async def events(self) -> AsyncIterator[object]:
        for event in self._events:
            yield event
        if self._block:
            await asyncio.Event().wait()

    async def aclose(self) -> None:
        self.closed += 1


@pytest.mark.asyncio
async def test_sse_generator_emits_expected_event_envelopes() -> None:
    stream = FakeStream([StreamToken("Hello"), StreamToken(" world"), StreamDone(model="openrouter/free")])
    generator = _sse_event_generator(stream)  # type: ignore[arg-type]

    events = [event async for event in generator]

    assert events == [
        {"event": "token", "data": '{"delta":"Hello"}'},
        {"event": "token", "data": '{"delta":" world"}'},
        {"event": "done", "data": '{"model":"openrouter/free","finish_reason":"stop"}'},
    ]
    assert stream.closed == 1


@pytest.mark.asyncio
async def test_sse_generator_maps_stream_failure_and_closes() -> None:
    stream = FakeStream(
        [
            StreamFailure(
                code="llm_unavailable",
                message="The AI provider returned an error.",
                retryable=True,
            )
        ]
    )
    generator = _sse_event_generator(stream)  # type: ignore[arg-type]

    events = [event async for event in generator]

    assert events == [
        {
            "event": "error",
            "data": (
                '{"error":{"code":"llm_unavailable",'
                '"message":"The AI provider returned an error.",'
                '"retryable":true}}'
            ),
        }
    ]
    assert stream.closed == 1


@pytest.mark.asyncio
async def test_sse_generator_closes_stream_when_consumer_cancels() -> None:
    stream = FakeStream([StreamToken("First")], block=True)
    generator = _sse_event_generator(stream)  # type: ignore[arg-type]

    first = await anext(generator)
    assert first == {"event": "token", "data": '{"delta":"First"}'}

    await generator.aclose()

    assert stream.closed == 1
    await generator.aclose()
    assert stream.closed == 1
