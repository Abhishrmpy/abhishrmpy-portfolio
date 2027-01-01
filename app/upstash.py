from __future__ import annotations

import asyncio
import contextlib
import re
from typing import Any

import httpx

from app.config import strip_wrapping_quotes

_SAFE_CONNECT_ERRORS = (httpx.ConnectTimeout, httpx.ConnectError, httpx.PoolTimeout)
_SAFE_ERROR_CODE_PATTERN = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,39}")


def _extract_error_code(raw_error: object) -> str | None:
    if not isinstance(raw_error, str):
        return None
    token = raw_error.strip().split(maxsplit=1)[0] if raw_error.strip() else ""
    if token and _SAFE_ERROR_CODE_PATTERN.fullmatch(token):
        return token
    return None


class UpstashRedisError(Exception):
    def __init__(
        self,
        message: str,
        *,
        upstream_status: int | None = None,
        error_code: str | None = None,
    ) -> None:
        super().__init__(message)
        self.upstream_status = upstream_status
        self.error_code = error_code


class UpstashRedisClient:
    _MAX_CONNECT_ATTEMPTS = 2
    _CONNECT_RETRY_DELAY_SECONDS = 0.1

    def __init__(
        self,
        url: str,
        token: str,
        *,
        timeout: float = 5.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        cleaned_url = strip_wrapping_quotes(url).rstrip("/")
        cleaned_token = strip_wrapping_quotes(token)
        if not cleaned_url or not cleaned_token:
            raise ValueError("Upstash Redis URL and token are required.")
        self._url = cleaned_url
        self._token = cleaned_token
        self._timeout = timeout
        self._transport = transport
        self._client: httpx.AsyncClient | None = None
        self._client_loop: asyncio.AbstractEventLoop | None = None

    def _get_client(self) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        if self._client is not None and (self._client.is_closed or self._client_loop is not loop):
            self._client = None
            self._client_loop = None
        if self._client is None:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout),
                transport=self._transport,
                limits=httpx.Limits(
                    max_connections=10,
                    max_keepalive_connections=5,
                    keepalive_expiry=30.0,
                ),
            )
            self._client_loop = loop
        return self._client

    async def command(self, *args: object) -> Any:
        if not args:
            raise ValueError("At least one Redis command argument is required.")
        headers = {"Authorization": f"Bearer {self._token}"}
        payload = list(args)
        response: httpx.Response | None = None
        last_error: httpx.HTTPError | None = None
        for attempt in range(self._MAX_CONNECT_ATTEMPTS):
            try:
                response = await self._get_client().post(
                    self._url,
                    headers=headers,
                    json=payload,
                )
                break
            except _SAFE_CONNECT_ERRORS as exc:
                last_error = exc
                if attempt + 1 >= self._MAX_CONNECT_ATTEMPTS:
                    raise UpstashRedisError("Upstash Redis request failed.") from exc
                await asyncio.sleep(self._CONNECT_RETRY_DELAY_SECONDS)
            except httpx.HTTPError as exc:
                raise UpstashRedisError("Upstash Redis request failed.") from exc
        if response is None:
            raise UpstashRedisError("Upstash Redis request failed.") from last_error

        if response.status_code != 200:
            raise UpstashRedisError(
                f"Upstash Redis returned HTTP {response.status_code}.",
                upstream_status=response.status_code,
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise UpstashRedisError(
                "Upstash Redis returned an invalid response.",
                upstream_status=response.status_code,
            ) from exc

        if not isinstance(payload, dict):
            raise UpstashRedisError(
                "Upstash Redis returned an invalid response.",
                upstream_status=response.status_code,
            )
        if payload.get("error"):
            raise UpstashRedisError(
                "Upstash Redis command failed.",
                upstream_status=response.status_code,
                error_code=_extract_error_code(payload.get("error")),
            )
        if "result" not in payload:
            raise UpstashRedisError(
                "Upstash Redis returned an invalid response.",
                upstream_status=response.status_code,
            )
        return payload["result"]

    async def eval(self, script: str, keys: list[str], args: list[object]) -> Any:
        return await self.command("EVAL", script, len(keys), *keys, *args)

    async def aclose(self) -> None:
        client = self._client
        self._client = None
        self._client_loop = None
        if client is not None and not client.is_closed:
            with contextlib.suppress(Exception):
                await client.aclose()
