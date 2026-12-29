from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.ai.openrouter import OpenRouterService
from app.api import activity as activity_api
from app.api import chat as chat_api
from app.api import health as health_api
from app.chat_protection import build_chat_protection
from app.config import Settings
from app.errors import register_exception_handlers
from app.github import GitHubActivityService
from app.knowledge import KnowledgeRepository
from app.logging_config import configure_logging
from app.middleware import (
    BodySizeLimitMiddleware,
    ErrorBoundaryMiddleware,
    RequestContextMiddleware,
    SecurityHeadersMiddleware,
)
from app.templating import create_templates
from app.web import routes as web_routes

logger = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings()
    configure_logging(settings.log_level, settings.log_json)
    repository = KnowledgeRepository(settings.knowledge_dir)
    github_activity = GitHubActivityService(settings)
    openrouter = OpenRouterService(settings)
    chat_protection = build_chat_protection(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        logger.info(
            "Application started",
            extra={
                "event": "app_started",
                "env": settings.app_env,
                "version": settings.app_version,
                "docs_enabled": settings.docs_enabled,
                "llm_enabled": settings.llm_enabled,
                "chat_api_enabled": settings.chat_api_enabled,
                "github_configured": settings.github_configured,
            },
        )
        try:
            yield
        finally:
            close_protection = getattr(app.state.chat_protection, "aclose", None)
            if close_protection is not None:
                try:
                    await close_protection()
                except Exception:
                    logger.warning(
                        "Failed to close chat protection store",
                        extra={"event": "chat_protection_close_failed"},
                    )
            logger.info("Application stopped", extra={"event": "app_stopped"})

    docs_enabled = settings.docs_enabled
    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        docs_url="/docs" if docs_enabled else None,
        redoc_url="/redoc" if docs_enabled else None,
        openapi_url="/openapi.json" if docs_enabled else None,
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.knowledge = repository
    app.state.github_activity = github_activity
    app.state.openrouter = openrouter
    app.state.chat_protection = chat_protection
    app.state.templates = create_templates(settings.templates_dir)

    register_exception_handlers(app)

    app.add_middleware(ErrorBoundaryMiddleware)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_hosts_list)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_body_bytes)
    app.add_middleware(SecurityHeadersMiddleware, production=settings.is_production)
    app.add_middleware(RequestContextMiddleware)

    app.mount("/static", StaticFiles(directory=settings.static_dir), name="static")
    app.include_router(health_api.router)
    app.include_router(activity_api.router)
    app.include_router(chat_api.router)
    app.include_router(web_routes.router)

    return app


app = create_app()
