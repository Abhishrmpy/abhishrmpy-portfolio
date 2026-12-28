from __future__ import annotations

import mimetypes

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, PlainTextResponse

from app.errors import AppError
from app.models.content import SiteContent
from app.templating import render_template

router = APIRouter(include_in_schema=False)


@router.get("/")
async def home(request: Request):
    return render_template(request, "index.html")


@router.get("/chat")
async def chat_preview(request: Request):
    return render_template(request, "chat.html")


@router.get("/projects/{slug}")
async def project_detail(request: Request, slug: str):
    content: SiteContent = request.app.state.knowledge.get()
    projects = content.projects
    index = next((position for position, project in enumerate(projects) if project.slug == slug), None)
    if index is None:
        raise AppError(404, "project_not_found", "That project could not be found.")

    project = projects[index]
    previous_project = projects[(index - 1) % len(projects)] if len(projects) > 1 else None
    next_project = projects[(index + 1) % len(projects)] if len(projects) > 1 else None
    return render_template(
        request,
        "project.html",
        {
            "project": project,
            "previous_project": previous_project,
            "next_project": next_project,
        },
    )


@router.get("/media/{filename}")
async def media(request: Request, filename: str):
    photo = request.app.state.knowledge.get().photo
    if photo is None or filename != photo.filename:
        raise AppError(404, "not_found", "The requested file could not be found.")
    media_type = mimetypes.guess_type(photo.filename)[0] or "application/octet-stream"
    return FileResponse(
        photo.path,
        media_type=media_type,
        headers={"Cache-Control": "public, max-age=3600"},
    )


def _resume_response(request: Request, disposition: str) -> FileResponse:
    resume = request.app.state.knowledge.get().resume
    if resume is None:
        raise AppError(404, "resume_not_found", "The résumé is not available right now.")
    return FileResponse(
        resume.path,
        media_type="application/pdf",
        filename=resume.filename,
        content_disposition_type=disposition,
        headers={"Cache-Control": "public, max-age=600"},
    )


@router.get("/resume/view")
async def resume_view(request: Request):
    return _resume_response(request, "inline")


@router.get("/resume/download")
async def resume_download(request: Request):
    return _resume_response(request, "attachment")


@router.get("/robots.txt")
async def robots() -> PlainTextResponse:
    return PlainTextResponse("User-agent: *\nAllow: /\nDisallow: /api/\n")
