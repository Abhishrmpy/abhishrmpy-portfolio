from __future__ import annotations

import asyncio
import logging
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable

from fastapi import APIRouter, Request
from sse_starlette.sse import EventSourceResponse
from starlette.background import BackgroundTask

from app.ai.openrouter import (
    OpenRouterNotConfiguredError,
    OpenRouterProviderError,
    OpenRouterService,
    OpenRouterStream,
    OpenRouterTimeoutError,
    StreamDone,
    StreamFailure,
    StreamToken,
)
from app.ai.prompt import build_chat_messages
from app.chat_protection import (
    ChatProtectionService,
    ChatProtectionUnavailableError,
    ChatRateLimitedError,
    StoredAnswer,
    client_key_from_request,
)
from app.config import Settings
from app.errors import AppError, format_retry_after
from app.models.chat import (
    ChatRequest,
    DoneEvent,
    ErrorDetail,
    ErrorEvent,
    KnowledgeStatus,
    LLMStatus,
    SystemStatus,
    TokenEvent,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["chat"])
_SSE_HEADERS = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
_REQUEST_BUDGET_SECONDS = 59.0


def _llm_timeout_budget(
    settings: Settings,
    elapsed_seconds: float,
    *,
    has_cache_write: bool,
) -> float:
    redis_operation_bound = 0.0
    if settings.is_production and settings.upstash_configured:
        redis_operation_bound = settings.upstash_redis_timeout_seconds * 2 + 0.5
    reserved = redis_operation_bound * (2 if has_cache_write else 1)
    remaining = _REQUEST_BUDGET_SECONDS - elapsed_seconds - reserved
    return max(0.0, min(settings.openrouter_total_timeout, remaining))


def _validate_chat_limits(body: ChatRequest, settings: Settings) -> None:
    if len(body.message) > settings.max_question_chars:
        raise AppError(
            422,
            "validation_error",
            f"Message must be at most {settings.max_question_chars} characters.",
        )
    if len(body.history) > settings.max_history_messages:
        raise AppError(
            422,
            "validation_error",
            f"History must contain at most {settings.max_history_messages} messages.",
        )
    history_chars = sum(len(item.content) for item in body.history)
    if history_chars > settings.max_history_chars:
        raise AppError(
            422,
            "validation_error",
            f"History must be at most {settings.max_history_chars} characters in total.",
        )


def _rate_limit_app_error(exc: ChatRateLimitedError) -> AppError:
    retry_in = format_retry_after(exc.retry_after)
    if exc.scope == "concurrency":
        prefix = "The AI assistant is busy right now."
    elif exc.scope == "client_day":
        prefix = "Daily AI request limit reached."
    elif exc.scope == "global_quota":
        prefix = "The AI assistant reached its daily request limit."
    else:
        prefix = "Too many requests."
    message = f"{prefix} Please try again in {retry_in}."
    return AppError(
        429,
        "rate_limited",
        message,
        retryable=True,
        headers={"Retry-After": str(exc.retry_after)},
    )


def _protection_unavailable_error() -> AppError:
    return AppError(
        503,
        "chat_unavailable",
        "The AI assistant is temporarily unavailable. Please try again.",
        retryable=True,
        headers={"Retry-After": "5"},
    )


def _protection_failure_fields(exc: ChatProtectionUnavailableError) -> dict[str, object]:
    cause = exc.__cause__
    root: BaseException | None = cause
    while root is not None and root.__cause__ is not None:
        root = root.__cause__
    upstream_status = getattr(cause, "upstream_status", None)
    if upstream_status is None:
        upstream_status = getattr(root, "upstream_status", None)
    redis_error_code = getattr(cause, "error_code", None) or getattr(root, "error_code", None)
    return {
        "error_type": type(exc).__name__,
        "cause_type": type(cause).__name__ if cause is not None else None,
        "root_cause_type": type(root).__name__ if root is not None else None,
        "upstream_status": upstream_status,
        "redis_error_code": redis_error_code,
    }


def _log_protection_unavailable(exc: ChatProtectionUnavailableError) -> None:
    logger.warning(
        "AI chat protection storage unavailable",
        extra={
            "event": "chat_protection_unavailable",
            **_protection_failure_fields(exc),
        },
    )


def _error_event(code: str, message: str, *, retryable: bool) -> dict[str, str]:
    payload = ErrorEvent(error=ErrorDetail(code=code, message=message, retryable=retryable))
    return {"event": "error", "data": payload.model_dump_json()}


async def _cached_sse_generator(cached: StoredAnswer) -> AsyncIterator[dict[str, str]]:
    yield {
        "event": "token",
        "data": TokenEvent(delta=cached.answer).model_dump_json(),
    }
    yield {
        "event": "done",
        "data": DoneEvent(model=cached.model, finish_reason=cached.finish_reason).model_dump_json(),
    }


async def _sse_event_generator(
    stream: OpenRouterStream,
    *,
    protection: ChatProtectionService | None = None,
    lease_id: str | None = None,
    cache_key: str | None = None,
    release_lease: Callable[[], Awaitable[None]] | None = None,
) -> AsyncIterator[dict[str, str]]:
    chunks: list[str] = []
    try:
        async for event in stream.events():
            if isinstance(event, StreamToken):
                if cache_key is not None:
                    chunks.append(event.delta)
                yield {
                    "event": "token",
                    "data": TokenEvent(delta=event.delta).model_dump_json(),
                }
            elif isinstance(event, StreamDone):
                if (
                    cache_key is not None
                    and protection is not None
                    and chunks
                    and event.finish_reason == "stop"
                ):
                    await protection.save_cached_faq(
                        cache_key,
                        "".join(chunks),
                        event.model,
                        event.finish_reason,
                    )
                yield {
                    "event": "done",
                    "data": DoneEvent(model=event.model, finish_reason=event.finish_reason).model_dump_json(),
                }
                return
            elif isinstance(event, StreamFailure):
                yield _error_event(event.code, event.message, retryable=event.retryable)
                return
    except asyncio.CancelledError:
        raise
    except Exception:
        logger.exception(
            "Unexpected error while streaming AI response",
            extra={"event": "llm_stream_unhandled_error"},
        )
        yield _error_event(
            "llm_unavailable",
            "The AI assistant was interrupted. Please try again.",
            retryable=True,
        )
    finally:
        try:
            await stream.aclose()
        finally:
            if release_lease is not None:
                await release_lease()
            elif protection is not None and lease_id is not None:
                await protection.release_stream_lease(lease_id)


@router.post("/chat", summary="Stream a portfolio-grounded chat response")
async def chat(request: Request, body: ChatRequest) -> EventSourceResponse:
    request_started = time.monotonic()
    settings: Settings = request.app.state.settings
    if not settings.chat_api_enabled:
        raise AppError(
            503,
            "chat_not_enabled",
            "The live AI assistant is not enabled right now.",
            retryable=False,
        )
    if not settings.llm_enabled:
        raise AppError(
            503,
            "llm_not_configured",
            "The AI assistant is not configured yet.",
            retryable=False,
        )

    _validate_chat_limits(body, settings)
    protection: ChatProtectionService = request.app.state.chat_protection
    request_id = getattr(request.state, "request_id", "") or uuid.uuid4().hex
    client_key = client_key_from_request(
        request,
        trust_proxy_headers=settings.trust_proxy_headers,
    )

    try:
        await protection.check_client_limit(client_key, request_id)
    except ChatRateLimitedError as exc:
        logger.info(
            "AI chat client rate limit reached",
            extra={"event": "chat_rate_limited", "scope": exc.scope, "retry_after": exc.retry_after},
        )
        raise _rate_limit_app_error(exc) from exc
    except ChatProtectionUnavailableError as exc:
        _log_protection_unavailable(exc)
        raise _protection_unavailable_error() from exc

    knowledge = request.app.state.knowledge.get()
    messages = build_chat_messages(body, knowledge)
    cache_key = protection.cache_key_for(body, messages)

    try:
        if cache_key is not None:
            cached = await protection.get_cached_faq(cache_key)
            if cached is not None:
                logger.info("AI chat cache hit", extra={"event": "llm_chat_cache_hit"})
                return EventSourceResponse(_cached_sse_generator(cached), headers=_SSE_HEADERS)
        lease_id = await protection.acquire_stream_lease(request_id)
    except ChatRateLimitedError as exc:
        logger.info(
            "AI chat capacity limit reached",
            extra={"event": "chat_rate_limited", "scope": exc.scope, "retry_after": exc.retry_after},
        )
        raise _rate_limit_app_error(exc) from exc
    except ChatProtectionUnavailableError as exc:
        _log_protection_unavailable(exc)
        raise _protection_unavailable_error() from exc

    service: OpenRouterService = request.app.state.openrouter
    lease_released = False

    async def release_lease_once() -> None:
        nonlocal lease_released
        if lease_released:
            return
        lease_released = True
        await protection.release_stream_lease(lease_id)

    async def on_attempt() -> None:
        await protection.consume_provider_attempt(request_id)

    llm_budget = _llm_timeout_budget(
        settings,
        time.monotonic() - request_started,
        has_cache_write=cache_key is not None,
    )

    lease_handed_off = False
    try:
        try:
            stream = await service.open_stream(
                messages,
                on_attempt=on_attempt,
                total_timeout=llm_budget,
            )
        except OpenRouterNotConfiguredError as exc:
            raise AppError(
                503,
                "llm_not_configured",
                "The AI assistant is not configured yet.",
                retryable=False,
            ) from exc
        except OpenRouterTimeoutError as exc:
            raise AppError(
                504,
                "llm_timeout",
                "The AI provider timed out. Please try again.",
                retryable=True,
            ) from exc
        except OpenRouterProviderError as exc:
            logger.warning(
                "AI chat request failed before streaming",
                extra={
                    "event": "llm_chat_failed",
                    "status_code": exc.status_code,
                    "retryable": exc.retryable,
                },
            )
            raise AppError(
                502,
                "llm_unavailable",
                "The AI assistant is temporarily unavailable. Please try again.",
                retryable=exc.retryable,
            ) from exc
        except (ChatRateLimitedError, ChatProtectionUnavailableError):
            raise

        logger.info("AI chat stream starting", extra={"event": "llm_chat_start"})
        response = EventSourceResponse(
            _sse_event_generator(
                stream,
                protection=protection,
                lease_id=lease_id,
                cache_key=cache_key,
                release_lease=release_lease_once,
            ),
            headers=_SSE_HEADERS,
            background=BackgroundTask(release_lease_once),
        )
        lease_handed_off = True
        return response
    except ChatRateLimitedError as exc:
        logger.info(
            "AI chat provider quota or capacity limit reached",
            extra={"event": "chat_rate_limited", "scope": exc.scope, "retry_after": exc.retry_after},
        )
        raise _rate_limit_app_error(exc) from exc
    except ChatProtectionUnavailableError as exc:
        _log_protection_unavailable(exc)
        raise _protection_unavailable_error() from exc
    finally:
        if not lease_handed_off:
            await release_lease_once()


@router.get("/status", response_model=SystemStatus, summary="Public application status")
async def status(request: Request) -> SystemStatus:
    settings: Settings = request.app.state.settings
    repository = request.app.state.knowledge
    return SystemStatus(
        status="ok" if repository.last_reload_ok else "degraded",
        version=settings.app_version,
        llm=LLMStatus(
            configured=settings.llm_enabled,
            enabled=settings.chat_api_enabled and settings.llm_enabled,
            model=settings.openrouter_model,
            fallback_models=settings.fallback_models,
        ),
        knowledge=KnowledgeStatus(
            loaded=True,
            last_reload_ok=repository.last_reload_ok,
        ),
    )
