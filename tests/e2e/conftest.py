from __future__ import annotations

import asyncio
import socket
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import pytest
import uvicorn
from playwright.sync_api import Browser, Page, sync_playwright

from app.ai.openrouter import StreamDone, StreamFailure, StreamToken
from app.config import Settings
from app.main import create_app

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"


class FakeStream:
    def __init__(self, behavior: dict[str, Any]) -> None:
        self.behavior = behavior
        self.closed = False

    async def events(self) -> AsyncIterator[StreamToken | StreamDone | StreamFailure]:
        initial_delay = float(self.behavior.get("initial_delay", 0))
        if initial_delay:
            await asyncio.sleep(initial_delay)
        delay = float(self.behavior.get("delay", 0))
        tokens = self.behavior.get("tokens", [])
        for index, token in enumerate(tokens):
            if delay and index:
                await asyncio.sleep(delay)
            yield StreamToken(token)
        error = self.behavior.get("error")
        if error:
            error_delay = float(self.behavior.get("error_delay", 0))
            if error_delay:
                await asyncio.sleep(error_delay)
            yield StreamFailure(
                code=error.get("code", "llm_unavailable"),
                message=error.get("message", "Mock provider failure."),
                retryable=error.get("retryable", True),
            )
            return
        done_delay = float(self.behavior.get("done_delay", 0))
        if done_delay:
            await asyncio.sleep(done_delay)
        yield StreamDone(
            model=self.behavior.get("model", "mock/portfolio-free"),
            finish_reason=self.behavior.get("finish_reason", "stop"),
        )

    async def aclose(self) -> None:
        self.closed = True


class FakeOpenRouter:
    def __init__(self) -> None:
        self.behaviors: list[dict[str, Any]] = []
        self.requests: list[list[dict[str, str]]] = []
        self.streams: list[FakeStream] = []

    def reset(self) -> None:
        self.behaviors = []
        self.requests = []
        self.streams = []

    def enqueue(self, **behavior: Any) -> None:
        self.behaviors.append(behavior)

    async def open_stream(
        self,
        messages: list[dict[str, str]],
        *,
        on_attempt: Any = None,
        total_timeout: float | None = None,
    ) -> FakeStream:
        self.requests.append([dict(message) for message in messages])
        if on_attempt is not None:
            await on_attempt()
        behavior = self.behaviors.pop(0) if self.behaviors else {"tokens": ["Mock response."]}
        if "http_error" in behavior:
            raise behavior["http_error"]
        stream = FakeStream(behavior)
        self.streams.append(stream)
        return stream


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _wait_for_server(url: str, timeout: float = 10.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", int(url.rsplit(":", 1)[1])), timeout=0.25):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError(f"Test server did not start at {url}")


@pytest.fixture(scope="session")
def chat_server() -> Any:
    settings = Settings(
        knowledge_dir=KNOWLEDGE_DIR,
        app_env="test",
        log_json=False,
        github_token=None,
        openrouter_api_key="test-key",
        chat_api_enabled=True,
        upstash_redis_rest_url="",
        upstash_redis_rest_token=None,
        _env_file=None,
    )
    app = create_app(settings)
    fake = FakeOpenRouter()
    app.state.openrouter = fake
    port = _free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning", access_log=False)
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    base_url = f"http://127.0.0.1:{port}"
    _wait_for_server(base_url)
    try:
        yield base_url, fake, app
    finally:
        server.should_exit = True
        thread.join(timeout=5)


@pytest.fixture
def browser() -> Any:
    with sync_playwright() as playwright:
        instance = playwright.chromium.launch(headless=True)
        try:
            yield instance
        finally:
            instance.close()


@pytest.fixture
def context(browser: Browser) -> Any:
    instance = browser.new_context(viewport={"width": 1280, "height": 900})
    try:
        yield instance
    finally:
        instance.close()


@pytest.fixture
def page(context: Any) -> Page:
    return context.new_page()


@pytest.fixture(autouse=True)
def reset_chat_protection(chat_server: Any) -> None:
    _, _, app = chat_server
    store = app.state.chat_protection.store
    clear = getattr(store, "clear", None)
    if clear is not None:
        clear()


@pytest.fixture
def provider(chat_server: Any) -> FakeOpenRouter:
    _, fake, _ = chat_server
    fake.reset()
    return fake


@pytest.fixture
def base_url(chat_server: Any) -> str:
    return chat_server[0]
