from __future__ import annotations

import logging
import re
from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"
REQUEST_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def make_settings(**overrides: object) -> Settings:
    defaults: dict[str, object] = {
        "knowledge_dir": KNOWLEDGE_DIR,
        "app_env": "test",
        "log_json": True,
        "github_token": None,
        "openrouter_api_key": None,
        "_env_file": None,
    }
    defaults.update(overrides)
    return Settings(**defaults)  # type: ignore[arg-type]


def make_app(**overrides: object) -> FastAPI:
    return create_app(make_settings(**overrides))


def test_health_endpoints() -> None:
    app = make_app()
    with TestClient(app) as client:
        live = client.get("/api/health")
        ready = client.get("/api/health/ready")

    assert live.status_code == 200
    assert live.json() == {"status": "ok", "version": "1.0.0"}

    assert ready.status_code == 200
    assert ready.json() == {
        "status": "ready",
        "checks": {"knowledge": "ok", "llm": "not_configured"},
    }


def test_health_reports_llm_configured_without_calling_it() -> None:
    app = make_app(openrouter_api_key="test-key")
    with TestClient(app) as client:
        ready = client.get("/api/health/ready")

    assert ready.status_code == 200
    assert ready.json()["checks"]["llm"] == "configured"
    assert ready.json()["checks"]["knowledge"] == "ok"


def test_security_headers_and_request_id_on_html_and_api() -> None:
    app = make_app()
    with TestClient(app) as client:
        api = client.get("/api/health")
        page = client.get("/does-not-exist")

    for response in (api, page):
        assert response.headers["X-Content-Type-Options"] == "nosniff"
        assert response.headers["X-Frame-Options"] == "DENY"
        assert response.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
        assert response.headers["Cross-Origin-Opener-Policy"] == "same-origin"
        assert response.headers["Cross-Origin-Resource-Policy"] == "same-origin"
        assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
        assert "script-src 'self'" in response.headers["Content-Security-Policy"]
        assert REQUEST_ID_RE.match(response.headers["X-Request-ID"])
        assert "Strict-Transport-Security" not in response.headers

        if response.request.url.path.startswith("/api/"):
            assert response.headers["Content-Type"].startswith("application/json")
        else:
            assert response.headers["Content-Type"].startswith("text/html")


def test_microphone_permissions_policy_is_scoped_to_chat_page() -> None:
    app = make_app()
    with TestClient(app) as client:
        chat = client.get("/chat")
        home = client.get("/")
        project = client.get("/projects/internsetu")

    assert chat.headers["Permissions-Policy"] == "camera=(), microphone=(self), geolocation=()"
    assert home.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"
    assert project.headers["Permissions-Policy"] == "camera=(), microphone=(), geolocation=()"


def test_request_id_is_generated_not_accepted_from_client() -> None:
    app = make_app()
    with TestClient(app) as client:
        response = client.get("/api/health", headers={"X-Request-ID": "attacker-supplied"})

    assert response.headers["X-Request-ID"] != "attacker-supplied"
    assert REQUEST_ID_RE.match(response.headers["X-Request-ID"])


def test_production_adds_hsts() -> None:
    app = make_app(app_env="production")
    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.headers["Strict-Transport-Security"] == "max-age=31536000; includeSubDomains"


def test_docs_enabled_by_default_outside_production() -> None:
    app = make_app(app_env="development")
    with TestClient(app) as client:
        docs = client.get("/docs")
        redoc = client.get("/redoc")
        schema = client.get("/openapi.json")

    assert docs.status_code == 200
    assert redoc.status_code == 200
    assert schema.status_code == 200
    assert schema.json()["info"]["title"] == "Abhishek Sharma — AI Portfolio"


def test_docs_disabled_in_production() -> None:
    app = make_app(app_env="production")
    with TestClient(app) as client:
        docs = client.get("/docs")
        redoc = client.get("/redoc")
        schema = client.get("/openapi.json")

    assert docs.status_code == 404
    assert redoc.status_code == 404
    assert schema.status_code == 404
    assert schema.json()["error"]["code"] == "not_found"
    assert schema.json()["error"]["request_id"] == schema.headers["X-Request-ID"]
    assert "<html" in docs.text.lower()


def test_docs_can_be_forced_on_or_off() -> None:
    forced_on = make_app(app_env="production", enable_docs=True)
    forced_off = make_app(app_env="development", enable_docs=False)
    with TestClient(forced_on) as on_client, TestClient(forced_off) as off_client:
        assert on_client.get("/docs").status_code == 200
        assert off_client.get("/docs").status_code == 404


def test_unknown_api_route_returns_json_envelope() -> None:
    app = make_app()
    with TestClient(app) as client:
        response = client.get("/api/missing")

    assert response.status_code == 404
    error = response.json()["error"]
    assert error["code"] == "not_found"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert "requested could not be found" in error["message"]


def test_wrong_method_returns_json_envelope_for_api() -> None:
    app = make_app()
    with TestClient(app) as client:
        response = client.post("/api/health", content=b"{}")

    assert response.status_code == 405
    assert response.json()["error"]["code"] == "method_not_allowed"


def test_oversized_body_is_rejected_before_routing() -> None:
    app = make_app(max_request_body_bytes=1024)
    with TestClient(app) as client:
        response = client.post(
            "/api/anything",
            content=b"x" * 4096,
            headers={"Content-Type": "application/json"},
        )

    assert response.status_code == 413
    error = response.json()["error"]
    assert error["code"] == "payload_too_large"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"


def test_untrusted_host_is_rejected() -> None:
    app = make_app(allowed_hosts="localhost,testserver")
    with TestClient(app, base_url="http://evil.example") as client:
        response = client.get("/api/health")

    assert response.status_code == 400
    assert "Invalid host header" in response.text


def test_unhandled_errors_return_safe_envelope_and_log_traceback(
    caplog: logging.LogCaptureFixture,
) -> None:
    app = make_app()

    @app.get("/api/_boom")
    async def boom() -> None:
        raise RuntimeError("super-secret-debug-detail")

    with caplog.at_level(logging.ERROR, logger="app.errors"):
        with TestClient(app, raise_server_exceptions=False) as client:
            response = client.get("/api/_boom")

    assert response.status_code == 500
    assert "super-secret-debug-detail" not in response.text
    error = response.json()["error"]
    assert error["code"] == "internal_error"
    assert error["message"] == "An unexpected error occurred."
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert any("super-secret-debug-detail" in str(record.exc_info) for record in caplog.records)


def test_unhandled_errors_render_html_page_for_pages() -> None:
    app = make_app()

    @app.get("/_boom")
    async def boom() -> None:
        raise RuntimeError("super-secret-debug-detail")

    with TestClient(app, raise_server_exceptions=False) as client:
        response = client.get("/_boom")

    assert response.status_code == 500
    assert response.headers["Content-Type"].startswith("text/html")
    assert "super-secret-debug-detail" not in response.text
    assert "Something went wrong" in response.text


def test_request_completion_is_logged_with_request_id_and_hashed_client(
    caplog: logging.LogCaptureFixture,
) -> None:
    app = make_app()
    with caplog.at_level(logging.INFO, logger="app.middleware"):
        with TestClient(app, client=("203.0.113.9", 4321)) as client:
            response = client.get("/api/health")

    request_id = response.headers["X-Request-ID"]
    completion = next(
        record for record in caplog.records if getattr(record, "event", None) == "request_completed"
    )
    assert completion.request_id == request_id
    assert completion.method == "GET"
    assert completion.path == "/api/health"
    assert completion.status == 200
    assert isinstance(completion.duration_ms, float)
    assert completion.client != "203.0.113.9"
    assert len(completion.client) == 12
