from __future__ import annotations

import html
import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.logging_config import request_id_var

logger = logging.getLogger(__name__)


class AppError(Exception):
    def __init__(
        self,
        status_code: int,
        code: str,
        message: str,
        *,
        retryable: bool = False,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.retryable = retryable
        self.headers = headers or {}


def error_payload(
    code: str,
    message: str,
    request_id: str | None = None,
    *,
    retryable: bool | None = None,
    details: list[dict[str, str]] | None = None,
) -> dict[str, Any]:
    error: dict[str, Any] = {"code": code, "message": message}
    if request_id:
        error["request_id"] = request_id
    if retryable is not None:
        error["retryable"] = retryable
    if details:
        error["details"] = details
    return {"error": error}


def format_retry_after(seconds: int) -> str:
    total_seconds = max(1, int(seconds))
    days, remainder = divmod(total_seconds, 86_400)
    hours, remainder = divmod(remainder, 3_600)
    minutes, secs = divmod(remainder, 60)
    parts: list[str] = []
    for amount, label in (
        (days, "day"),
        (hours, "hour"),
        (minutes, "minute"),
        (secs, "second"),
    ):
        if amount:
            parts.append(f"{amount} {label}{'' if amount == 1 else 's'}")
    return " ".join(parts)


def _request_id(request: Request) -> str:
    state_id = getattr(request.state, "request_id", None)
    if state_id:
        return str(state_id)
    return request_id_var.get()


def _is_api_request(request: Request) -> bool:
    path = request.url.path
    return path.startswith("/api/") or path in {"/api", "/openapi.json"}


def _error_page(status_code: int, title: str, message: str) -> str:
    safe_title = html.escape(title)
    safe_message = html.escape(message)
    return (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{status_code} — {safe_title}</title>"
        "<style>body{margin:0;min-height:100dvh;display:grid;place-items:center;background:#0d1210;"
        "color:#eef2ea;font-family:system-ui,sans-serif;padding:24px}main{max-width:520px}"
        "p{color:#9aa79d;line-height:1.6}a{color:#c8f09c}</style></head><body><main>"
        f"<p>{status_code}</p><h1>{safe_title}</h1><p>{safe_message}</p>"
        '<p><a href="/">Back to the portfolio</a></p></main></body></html>'
    )


async def _render_error(request: Request, status_code: int, title: str, message: str) -> HTMLResponse:
    templates = getattr(request.app.state, "templates", None)
    if templates is not None:
        try:
            from app.templating import render_template

            return render_template(
                request,
                "error.html",
                {"status_code": status_code, "title": title, "message": message},
                status_code=status_code,
            )
        except Exception:
            logger.exception("Failed to render error template")
    return HTMLResponse(_error_page(status_code, title, message), status_code=status_code)


async def app_error_handler(request: Request, exc: AppError) -> JSONResponse | HTMLResponse:
    request_id = _request_id(request)
    if _is_api_request(request):
        response = JSONResponse(
            error_payload(exc.code, exc.message, request_id, retryable=exc.retryable),
            status_code=exc.status_code,
            headers=exc.headers,
        )
        return response
    if exc.status_code == 404:
        return await _render_error(request, 404, "Page not found", exc.message)
    return await _render_error(request, exc.status_code, "Something went wrong", exc.message)


async def http_exception_handler(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse | HTMLResponse:
    request_id = _request_id(request)
    status_code = exc.status_code
    headers = dict(exc.headers or {})
    if status_code == 404:
        code, title, message = "not_found", "Page not found", "The page you requested could not be found."
    elif status_code == 405:
        code, title, message = "method_not_allowed", "Method not allowed", "That method is not allowed here."
    elif status_code == 413:
        code, title, message = "payload_too_large", "Request too large", "The request body is too large."
    elif status_code == 429:
        code, title = "rate_limited", "Slow down"
        message = "Too many requests. Please try again later."
        retry_header = headers.get("Retry-After") or headers.get("retry-after")
        if retry_header:
            try:
                retry_seconds = int(retry_header)
            except ValueError:
                retry_seconds = 0
            if retry_seconds > 0:
                message = f"Too many requests. Please try again in {format_retry_after(retry_seconds)}."
    elif status_code >= 500:
        code, title, message = "server_error", "Something went wrong", "An unexpected error occurred."
    else:
        code, title, message = "request_error", "Request error", "The request could not be completed."

    if _is_api_request(request):
        return JSONResponse(
            error_payload(code, message, request_id),
            status_code=status_code,
            headers=headers,
        )
    return await _render_error(request, status_code, title, message)


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    request_id = _request_id(request)
    details: list[dict[str, str]] = []
    for error in exc.errors()[:8]:
        location = [str(part) for part in error.get("loc", ()) if part not in {"body", "query", "path"}]
        details.append(
            {"field": ".".join(location) or "request", "message": str(error.get("msg", "Invalid value"))}
        )
    return JSONResponse(
        error_payload("validation_error", "Request validation failed.", request_id, details=details),
        status_code=422,
    )


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse | HTMLResponse:
    request_id = _request_id(request)
    logger.exception(
        "Unhandled application error",
        extra={
            "event": "unhandled_error",
            "method": request.method,
            "path": request.url.path,
        },
    )
    if _is_api_request(request):
        return JSONResponse(
            error_payload("internal_error", "An unexpected error occurred.", request_id),
            status_code=500,
        )
    return await _render_error(request, 500, "Something went wrong", "An unexpected error occurred.")


def register_exception_handlers(app: FastAPI) -> None:
    app.add_exception_handler(AppError, app_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
