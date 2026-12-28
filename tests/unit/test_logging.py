from __future__ import annotations

import json
import logging

import pytest

from app.logging_config import JsonFormatter, TextFormatter, request_id_var


def _record() -> logging.LogRecord:
    record = logging.LogRecord(
        name="app.test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Hello %s",
        args=("world",),
        exc_info=None,
    )
    record.event = "demo_event"
    record.count = 3
    return record


def test_json_formatter_emits_structured_fields() -> None:
    token = request_id_var.set("req-123")
    try:
        line = JsonFormatter().format(_record())
    finally:
        request_id_var.reset(token)

    payload = json.loads(line)
    assert payload["message"] == "Hello world"
    assert payload["level"] == "INFO"
    assert payload["logger"] == "app.test"
    assert payload["request_id"] == "req-123"
    assert payload["event"] == "demo_event"
    assert payload["count"] == 3
    assert "timestamp" in payload


def test_json_formatter_includes_exception_text() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record = _record()
        record.exc_info = sys.exc_info()

    payload = json.loads(JsonFormatter().format(record))
    assert "ValueError: boom" in payload["exception"]


@pytest.mark.parametrize("json_logs", [True, False])
def test_configure_logging_replaces_own_handler(caplog: pytest.LogCaptureFixture, json_logs: bool) -> None:
    from app.logging_config import configure_logging

    configure_logging("INFO", json_logs)
    configure_logging("INFO", json_logs)

    own_handlers = [
        handler for handler in logging.getLogger().handlers if getattr(handler, "_portfolio_handler", False)
    ]
    assert len(own_handlers) == 1

    with caplog.at_level(logging.INFO):
        logging.getLogger("app.test").info("captured")
    assert any(record.message == "captured" for record in caplog.records)


def test_text_formatter_contains_request_id() -> None:
    token = request_id_var.set("req-text")
    try:
        line = TextFormatter().format(_record())
    finally:
        request_id_var.reset(token)

    assert "[req-text]" in line
    assert "Hello world" in line
