from __future__ import annotations

import contextlib
from typing import Any

import httpx


class UpstashRedisError(Exception):
    pass


class UpstashRedisClient:
    def __init__(
        self,
        url: str,
        token: str,
        *,
        timeout: float = 3.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        cleaned_url = url.strip().rstrip("/")
        cleaned_token = token.strip()
        if not cleaned_url or not cleaned_token:
            raise ValueError("Upstash Redis URL and token are required.")
        self._url = cleaned_url
        self._token = cleaned_token
        self._timeout = timeout
        self._transport = transport
        self._client: httpx.AsyncClient | None = None

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(self._timeout),
                transport=self._transport,
            )
        return self._client

    async def command(self, *args: object) -> Any:
        if not args:
            raise ValueError("At least one Redis command argument is required.")
        headers = {"Authorization": f"Bearer {self._token}"}
        try:
            response = await self._get_client().post(self._url, headers=headers, json=list(args))
        except httpx.HTTPError as exc:
            raise UpstashRedisError("Upstash Redis request failed.") from exc

        if response.status_code != 200:
            raise UpstashRedisError(f"Upstash Redis returned HTTP {response.status_code}.")

        try:
            payload = response.json()
        except ValueError as exc:
            raise UpstashRedisError("Upstash Redis returned an invalid response.") from exc

        if not isinstance(payload, dict):
            raise UpstashRedisError("Upstash Redis returned an invalid response.")
        if payload.get("error"):
            raise UpstashRedisError("Upstash Redis command failed.")
        if "result" not in payload:
            raise UpstashRedisError("Upstash Redis returned an invalid response.")
        return payload["result"]

    async def eval(self, script: str, keys: list[str], args: list[object]) -> Any:
        return await self.command("EVAL", script, len(keys), *keys, *args)

    async def aclose(self) -> None:
        client = self._client
        self._client = None
        if client is not None and not client.is_closed:
            with contextlib.suppress(Exception):
                await client.aclose()
