from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings

logger = logging.getLogger(__name__)


class OpenRouterError(Exception):
    """Base error for the OpenRouter integration."""


class OpenRouterNotConfiguredError(OpenRouterError):
    """Raised when the provider credentials or model are missing."""


class OpenRouterProviderError(OpenRouterError):
    def __init__(
        self,
        message: str,
        *,
        retryable: bool = True,
        status_code: int | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.retryable = retryable
        self.status_code = status_code


class OpenRouterTimeoutError(OpenRouterProviderError):
    def __init__(self, message: str = "The AI provider timed out.") -> None:
        super().__init__(message, retryable=True)


@dataclass(frozen=True)
class StreamToken:
    delta: str


@dataclass(frozen=True)
class StreamDone:
    model: str
    finish_reason: str = "stop"


@dataclass(frozen=True)
class StreamFailure:
    code: str
    message: str
    retryable: bool = True


StreamEvent = StreamToken | StreamDone | StreamFailure


def zero_price_provider_preferences() -> dict[str, dict[str, float]]:
    """Restrict routing to endpoints that charge nothing for this request."""
    return {"max_price": {"prompt": 0, "completion": 0, "request": 0}}


async def _close_attempt(response: httpx.Response | None, client: httpx.AsyncClient) -> None:
    if response is not None and not response.is_closed:
        with contextlib.suppress(Exception):
            await response.aclose()
    if not client.is_closed:
        with contextlib.suppress(Exception):
            await client.aclose()


class OpenRouterStream:
    def __init__(
        self,
        *,
        model: str,
        response: httpx.Response,
        client: httpx.AsyncClient,
        deadline: float,
    ) -> None:
        self.model = model
        self.response = response
        self.client = client
        self._deadline = deadline
        self._closed = False

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        with contextlib.suppress(Exception):
            await self.response.aclose()
        with contextlib.suppress(Exception):
            await self.client.aclose()

    def _failure(self, code: str, message: str, *, retryable: bool = True) -> StreamFailure:
        return StreamFailure(code=code, message=message, retryable=retryable)

    async def events(self) -> AsyncIterator[StreamEvent]:
        finish_reason: str | None = None
        try:
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                yield self._failure("llm_timeout", "The AI provider timed out.")
                return
            async with asyncio.timeout(remaining):
                async for raw_line in self.response.aiter_lines():
                    line = raw_line.strip()
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        payload = json.loads(data)
                    except json.JSONDecodeError:
                        logger.warning(
                            "Ignoring malformed OpenRouter stream chunk",
                            extra={"event": "llm_malformed_chunk", "model": self.model},
                        )
                        continue
                    if not isinstance(payload, dict):
                        continue
                    if payload.get("error"):
                        yield self._failure("llm_unavailable", "The AI provider returned an error.")
                        return
                    used_model = payload.get("model")
                    if isinstance(used_model, str) and used_model:
                        self.model = used_model
                    choices = payload.get("choices")
                    if not isinstance(choices, list) or not choices:
                        continue
                    choice = choices[0]
                    if not isinstance(choice, dict):
                        continue
                    delta = choice.get("delta")
                    if isinstance(delta, dict):
                        content = delta.get("content")
                        if isinstance(content, str) and content:
                            yield StreamToken(content)
                    chunk_finish = choice.get("finish_reason")
                    if isinstance(chunk_finish, str) and chunk_finish:
                        finish_reason = chunk_finish
                        if chunk_finish == "error":
                            yield self._failure("llm_unavailable", "The AI provider stopped unexpectedly.")
                            return
            yield StreamDone(model=self.model, finish_reason=finish_reason or "stop")
        except (TimeoutError, httpx.TimeoutException):
            logger.warning(
                "OpenRouter stream timed out",
                extra={"event": "llm_stream_timeout", "model": self.model},
            )
            yield self._failure("llm_timeout", "The AI provider timed out.")
        except asyncio.CancelledError:
            raise
        except httpx.HTTPError:
            logger.warning(
                "OpenRouter stream failed",
                extra={"event": "llm_stream_error", "model": self.model},
            )
            yield self._failure("llm_unavailable", "The AI provider is temporarily unavailable.")
        finally:
            await self.aclose()


class OpenRouterService:
    def __init__(
        self,
        settings: Settings,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.settings = settings
        self._transport = transport

    def _timeout_for(self, remaining: float) -> httpx.Timeout:
        connect = min(self.settings.openrouter_connect_timeout, remaining)
        read = min(self.settings.openrouter_read_timeout, remaining)
        return httpx.Timeout(connect=connect, read=read, write=read, pool=connect)

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self.settings.api_key}",
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }

    def _payload(self, model: str, messages: list[dict[str, str]]) -> dict[str, Any]:
        return {
            "model": model,
            "messages": messages,
            "stream": True,
            "max_tokens": self.settings.openrouter_max_tokens,
            "temperature": self.settings.openrouter_temperature,
            "provider": zero_price_provider_preferences(),
        }

    def _status_error(self, status_code: int) -> OpenRouterProviderError:
        if status_code in {401, 403}:
            return OpenRouterProviderError(
                "The AI provider rejected the configured credentials.",
                retryable=False,
                status_code=status_code,
            )
        if status_code == 402:
            return OpenRouterProviderError(
                "The AI provider requires payment, but this service is free-only.",
                retryable=False,
                status_code=status_code,
            )
        if status_code == 429:
            return OpenRouterProviderError(
                "The AI provider rate limit was reached.",
                retryable=True,
                status_code=status_code,
            )
        if status_code >= 500:
            return OpenRouterProviderError(
                "The AI provider is temporarily unavailable.",
                retryable=True,
                status_code=status_code,
            )
        if status_code in {404, 408, 409, 425}:
            return OpenRouterProviderError(
                "The AI model is temporarily unavailable.",
                retryable=True,
                status_code=status_code,
            )
        return OpenRouterProviderError(
            "The AI provider rejected the request.",
            retryable=False,
            status_code=status_code,
        )

    async def open_stream(
        self,
        messages: list[dict[str, str]],
        *,
        on_attempt: Callable[[], Awaitable[None]] | None = None,
        total_timeout: float | None = None,
    ) -> OpenRouterStream:
        if not self.settings.llm_enabled:
            raise OpenRouterNotConfiguredError("OpenRouter is not configured.")
        chain = self.settings.model_chain
        if not chain:
            raise OpenRouterNotConfiguredError("No free OpenRouter model is configured.")

        if total_timeout is not None:
            if total_timeout <= 0:
                raise OpenRouterTimeoutError()
            budget = total_timeout
        else:
            budget = max(self.settings.openrouter_total_timeout, 0.1)
        deadline = time.monotonic() + budget
        url = f"{self.settings.openrouter_base_url.rstrip('/')}/chat/completions"
        last_error: OpenRouterProviderError | None = None

        for index, model in enumerate(chain):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise last_error or OpenRouterTimeoutError()

            client = httpx.AsyncClient(
                transport=self._transport,
                timeout=self._timeout_for(remaining),
            )
            response: httpx.Response | None = None
            try:
                request = client.build_request(
                    "POST",
                    url,
                    headers=self._headers(),
                    json=self._payload(model, messages),
                )
                if on_attempt is not None:
                    await on_attempt()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise last_error or OpenRouterTimeoutError()
                try:
                    async with asyncio.timeout(remaining):
                        response = await client.send(request, stream=True)
                except TimeoutError as exc:
                    last_error = OpenRouterTimeoutError()
                    logger.warning(
                        "OpenRouter request exceeded total timeout",
                        extra={"event": "llm_timeout", "model": model, "attempt": index + 1},
                    )
                    raise last_error from exc
                except httpx.TimeoutException as exc:
                    last_error = OpenRouterTimeoutError()
                    logger.warning(
                        "OpenRouter attempt timed out",
                        extra={"event": "llm_attempt_timeout", "model": model, "attempt": index + 1},
                    )
                    if deadline - time.monotonic() <= 0:
                        raise last_error from exc
                    await _close_attempt(response, client)
                    continue
                except httpx.HTTPError as exc:
                    last_error = OpenRouterProviderError("Could not reach the AI provider.")
                    logger.warning(
                        "OpenRouter request failed",
                        extra={"event": "llm_transport_error", "model": model, "attempt": index + 1},
                    )
                    if deadline - time.monotonic() <= 0:
                        raise last_error from exc
                    await _close_attempt(response, client)
                    continue

                if response.status_code != 200:
                    error = self._status_error(response.status_code)
                    last_error = error
                    logger.warning(
                        "OpenRouter returned an error status",
                        extra={
                            "event": "llm_http_error",
                            "model": model,
                            "attempt": index + 1,
                            "status_code": response.status_code,
                            "retryable": error.retryable,
                        },
                    )
                    if error.retryable and index + 1 < len(chain) and deadline - time.monotonic() > 0:
                        await _close_attempt(response, client)
                        continue
                    raise error

                logger.info(
                    "OpenRouter stream opened",
                    extra={"event": "llm_stream_opened", "model": model, "attempt": index + 1},
                )
                return OpenRouterStream(
                    model=model,
                    response=response,
                    client=client,
                    deadline=deadline,
                )
            except BaseException:
                await _close_attempt(response, client)
                raise

        raise last_error or OpenRouterProviderError("All free AI models failed.")


__all__ = [
    "OpenRouterError",
    "OpenRouterNotConfiguredError",
    "OpenRouterProviderError",
    "OpenRouterService",
    "OpenRouterStream",
    "OpenRouterTimeoutError",
    "StreamDone",
    "StreamEvent",
    "StreamFailure",
    "StreamToken",
    "zero_price_provider_preferences",
]
