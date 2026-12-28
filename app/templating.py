from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi import Request
from fastapi.templating import Jinja2Templates
from starlette.responses import HTMLResponse


def create_templates(directory: object) -> Jinja2Templates:
    return Jinja2Templates(directory=str(directory))


def render_template(
    request: Request,
    name: str,
    context: dict[str, Any] | None = None,
    *,
    status_code: int = 200,
) -> HTMLResponse:
    templates = request.app.state.templates
    repository = request.app.state.knowledge
    page_context: dict[str, Any] = {
        "content": repository.get(),
        "current_path": request.url.path,
        "year": datetime.now(UTC).year,
    }
    if context:
        page_context.update(context)
    return templates.TemplateResponse(request, name, page_context, status_code=status_code)
