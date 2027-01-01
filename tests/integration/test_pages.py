from __future__ import annotations

import html
import re
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.config import Settings
from app.knowledge.parsers import load_site_content
from app.main import create_app

KNOWLEDGE_DIR = Path(__file__).resolve().parents[2] / "knowledge"
CONTENT = load_site_content(KNOWLEDGE_DIR)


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


def _escaped(text: str) -> str:
    return html.escape(text, quote=False)


def test_home_renders_identity_intro_and_availability() -> None:
    with TestClient(make_app()) as client:
        response = client.get("/")

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/html")
    body = response.text

    assert CONTENT.name in body
    assert CONTENT.role in body
    assert CONTENT.location in body
    assert CONTENT.availability in body
    assert "B.Tech Computer Science and Engineering undergraduate" in body
    assert "backend engineering, AI integration" in body
    assert "To become a highly skilled backend engineer" in body
    assert '<html lang="en"' in body
    assert "Skip to content" in body
    assert body.count("<h1") == 1


def test_home_renders_all_required_sections() -> None:
    with TestClient(make_app()) as client:
        body = client.get("/").text

    for section_id in [
        "about",
        "work",
        "experience",
        "skills",
        "education",
        "problem-solving",
        "resume",
        "contact",
    ]:
        assert f'id="{section_id}"' in body

    assert "About me" in body
    assert "Selected work" in body
    assert "Leadership &amp; achievements" in body
    assert "Technical skills" in body
    assert "Problem solving" in body
    assert "Résumé" in body
    assert "Contact" in body


def test_home_profile_photo_is_optimized_and_local() -> None:
    with TestClient(make_app()) as client:
        body = client.get("/").text

    assert 'src="/media/profile.webp"' in body
    assert 'alt="Portrait of Abhishek Sharma"' in body
    assert 'width="460" height="460"' in body
    assert 'fetchpriority="high"' in body
    assert "profile.jpg" not in body


def test_home_resume_actions_and_download_attribute() -> None:
    with TestClient(make_app()) as client:
        body = client.get("/").text

    assert 'href="/resume/view"' in body
    assert "View Résumé" in body
    assert 'href="/resume/download"' in body
    assert 'download="abhishrmpy.pdf"' in body
    assert "Download Résumé" in body
    assert "icon-document" in body
    assert "icon-download" in body


def test_home_renders_projects_with_honest_proposed_status() -> None:
    with TestClient(make_app()) as client:
        body = client.get("/").text

    for project in CONTENT.projects:
        assert project.name in body
        assert f'href="/projects/{project.slug}"' in body
        assert _escaped(project.summary) in body
        for tech in project.stack:
            assert _escaped(tech) in body

    assert body.count("status-proposed") >= 3
    assert "status-implemented" not in body
    assert "Proposed" in body


def test_home_renders_experience_skills_education_and_problem_solving() -> None:
    with TestClient(make_app()) as client:
        body = client.get("/").text

    for entry in CONTENT.experience:
        assert _escaped(entry.name) in body
        for bullet in entry.bullets:
            assert _escaped(bullet) in body

    for category in CONTENT.skills:
        assert _escaped(category.name) in body
        for skill in category.items:
            assert _escaped(skill) in body

    education = CONTENT.education[0]
    assert _escaped(education.degree) in body
    assert _escaped(education.college) in body
    assert _escaped(education.university or "") in body
    assert _escaped(education.location or "") in body
    assert "2028" in body
    for course in education.coursework:
        assert _escaped(course) in body

    assert "Preferred language" in body
    assert "C++" in body
    assert CONTENT.leetcode_url is not None
    assert CONTENT.leetcode_url in body


def test_home_renders_all_social_links_from_knowledge() -> None:
    with TestClient(make_app()) as client:
        body = client.get("/").text

    for social in CONTENT.socials:
        assert _escaped(social.platform) in body
        assert f'href="{social.href}"' in body
        assert f'title="{_escaped(social.platform)}"' in body
        assert f"icon-{social.kind}" in body
        if social.external:
            anchor = re.search(
                rf'<a class="social-link" href="{re.escape(social.href)}"[^>]*>',
                body,
            )
            assert anchor is not None
            assert 'target="_blank"' in anchor.group(0)
            assert 'rel="noopener noreferrer"' in anchor.group(0)
        else:
            assert social.href.startswith(("mailto:", "tel:"))

    assert "LinkedIn" in body
    assert "YouTube" in body
    assert "Instagram" in body
    assert "Devpost" in body


def test_home_hides_commented_internal_content() -> None:
    with TestClient(make_app()) as client:
        body = client.get("/").text

    for hidden in [
        "FUTURE SKILL CATEGORIES",
        "FUTURE PROFILES",
        "INTERNAL GUIDANCE",
        "PROJECT TEMPLATE",
        "Codeforces",
        "HackerRank",
        "JWT",
        "Kubernetes",
        "Alembic",
        "Pisoft",
        "OpenRouter",
    ]:
        assert hidden not in body


def test_home_has_no_inline_scripts_or_event_handlers() -> None:
    with TestClient(make_app()) as client:
        body = client.get("/").text

    assert "<script>" not in body
    assert "onclick=" not in body
    assert "onload=" not in body
    assert 'src="/static/js/theme-init.js"' in body
    assert 'src="/static/js/main.js"' in body
    assert "data-theme-toggle" in body
    assert 'href="/static/css/styles.css"' in body


def test_home_links_and_local_assets_resolve() -> None:
    with TestClient(make_app()) as client:
        home = client.get("/")
        body = home.text

        internal_paths = set(re.findall(r'href="(/[^"#]*)"', body))
        assert "/" in internal_paths
        assert "/chat" in internal_paths
        for path in sorted(internal_paths):
            assert client.get(path).status_code == 200, path

        anchors = set(re.findall(r'href="/#([^"]+)"', body))
        assert {"about", "work", "experience", "skills", "contact"} <= anchors
        for anchor in anchors:
            assert f'id="{anchor}"' in body, anchor

        assets = set(re.findall(r'(?:src|href)="(/static/[^"]+)"', body))
        assert {"/static/css/styles.css", "/static/js/theme-init.js", "/static/js/main.js"} <= assets
        for asset in sorted(assets):
            response = client.get(asset)
            assert response.status_code == 200, asset
            assert response.content, asset


def test_static_css_assets_exist() -> None:
    with TestClient(make_app()) as client:
        css = client.get("/static/css/styles.css")
        assert css.status_code == 200
        assert css.headers["Content-Type"].startswith("text/css")
        for asset in set(re.findall(r'url\("?(/static/[^")]+)"?\)', css.text)):
            assert client.get(asset).status_code == 200, asset


def test_fonts_and_mermaid_are_self_hosted_assets() -> None:
    with TestClient(make_app()) as client:
        serif = client.get("/static/fonts/instrument-serif-latin.woff2")
        serif_italic = client.get("/static/fonts/instrument-serif-italic-latin.woff2")
        sans = client.get("/static/fonts/instrument-sans-latin.woff2")
        mermaid = client.get("/static/js/vendor/mermaid.min.js")
        favicon = client.get("/static/favicon.svg")

    assert serif.status_code == 200
    assert serif_italic.status_code == 200
    assert sans.status_code == 200
    assert len(serif.content) > 10_000
    assert len(sans.content) > 10_000
    assert mermaid.status_code == 200
    assert len(mermaid.content) > 1_000_000
    assert favicon.status_code == 200
    assert favicon.headers["Content-Type"].startswith("image/svg+xml")


def test_theme_assets_include_dark_mode_support() -> None:
    with TestClient(make_app()) as client:
        css = client.get("/static/css/styles.css").text
        theme_init = client.get("/static/js/theme-init.js").text
        main_js = client.get("/static/js/main.js").text

    assert '[data-theme="dark"]' in css
    assert "prefers-color-scheme: dark" in theme_init
    assert "matchMedia" in main_js
    assert "localStorage" in theme_init
    assert "portfolio:themechange" in main_js
    assert "aria-pressed" in main_js


@pytest.mark.parametrize("project", CONTENT.projects, ids=lambda project: project.slug)
def test_project_pages_render_stack_features_and_architecture(project) -> None:
    with TestClient(make_app()) as client:
        response = client.get(f"/projects/{project.slug}")

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/html")
    body = response.text

    assert _escaped(project.name) in body
    assert "Proposed" in body
    assert _escaped(project.status_note) in body
    assert _escaped(project.summary) in body
    for tech in project.stack:
        assert _escaped(tech) in body
    for feature in project.features:
        assert _escaped(feature) in body

    assert project.has_diagram is True
    assert '<pre class="mermaid">' in body
    assert "flowchart LR" in body
    assert 'src="/static/js/vendor/mermaid.min.js"' in body
    assert 'src="/static/js/mermaid-init.js"' in body

    csp = response.headers["Content-Security-Policy"]
    assert "style-src 'self' 'unsafe-inline'" in csp
    assert "script-src 'self'" in csp

    assert "INTERNAL GUIDANCE" not in body
    assert "PROJECT TEMPLATE" not in body
    assert "<h2>Links</h2>" not in body
    assert "Live demo" not in body
    assert "API docs" not in body

    other_projects = [p for p in CONTENT.projects if p.slug != project.slug]
    for other in other_projects:
        assert f'href="/projects/{other.slug}"' in body


def test_home_and_non_project_pages_keep_strict_style_csp() -> None:
    with TestClient(make_app()) as client:
        home = client.get("/")
        project = client.get("/projects/internsetu")
        chat = client.get("/chat")

    assert "style-src 'self';" in home.headers["Content-Security-Policy"]
    assert "unsafe-inline" not in home.headers["Content-Security-Policy"]
    assert "unsafe-inline" not in chat.headers["Content-Security-Policy"]
    assert "unsafe-inline" not in project.headers["Content-Security-Policy"].replace(
        "style-src 'self' 'unsafe-inline'", ""
    )


def test_unknown_project_returns_styled_404_page() -> None:
    with TestClient(make_app()) as client:
        response = client.get("/projects/not-a-project")

    assert response.status_code == 404
    assert response.headers["Content-Type"].startswith("text/html")
    body = response.text
    assert "Page not found" in body
    assert "That project could not be found." in body
    assert 'href="/"' in body
    assert CONTENT.name in body
    assert "not-a-project" not in body


def test_terminal_logo_branding_and_favicon() -> None:
    with TestClient(make_app()) as client:
        home = client.get("/")
        chat = client.get("/chat")
        favicon = client.get("/static/favicon.svg")
        css = client.get("/static/css/m2.css").text

    assert 'href="/static/favicon.svg?v=2"' in home.text
    assert 'class="topbar-mark"' in home.text
    assert 'class="terminal-logo"' in home.text
    assert ">AS<" not in home.text
    assert "M30 35 L47 50 L30 65" in home.text
    assert "M54 65 H71" in home.text
    assert 'class="terminal-cursor"' in home.text
    assert 'class="ai-brand-logo"' in chat.text
    assert 'class="terminal-logo"' in chat.text
    assert "M30 35 L47 50 L30 65" in chat.text
    assert favicon.status_code == 200
    assert "M30 35 L47 50 L30 65" in favicon.text
    assert "M54 65 H71" in favicon.text
    assert 'stroke="#59644E"' in favicon.text
    assert "currentColor" not in favicon.text
    assert "#59644e" in css.lower()
    assert "#b7d0b1" in css.lower()
    assert "terminal-cursor-blink" in css
    assert 'html[data-motion="paused"] .terminal-cursor' in css


def test_chat_preview_page_and_mode_switch() -> None:
    with TestClient(make_app()) as client:
        response = client.get("/chat")
        home = client.get("/")

    assert response.status_code == 200
    assert "Ask AI" in response.text
    assert "Back to the portfolio" not in response.text
    assert 'class="ai-back"' not in response.text
    assert 'aria-current="page"' in response.text
    assert 'href="/chat"' in home.text
    assert "data-verified-links=" in response.text
    for social in CONTENT.socials:
        assert social.href in response.text
    assert "https://leetcode.com/u/pkfTbSuB4Z/" in response.text


def test_chat_preview_preserves_composer_and_safe_visual_markup() -> None:
    with TestClient(make_app()) as client:
        response = client.get("/chat")
        script = client.get("/static/js/chat.js")
        markdown = client.get("/static/js/ai-markdown.js")

    assert response.status_code == 200
    body = response.text
    for phrase in [
        "What are your skills?",
        "Explore your projects",
        "Why should we hire you?",
        "Tell me about yourself",
        "Ask anything about Abhishek...",
        "data-glyph-canvas",
        'class="ai-ambient-gradient" aria-hidden="true"',
        "data-clear-chat",
        "data-stop",
        'id="ai-voice-disclosure"',
        "browser's speech-recognition service",
        "does not record or store audio",
        'aria-label="Start voice input"',
        'aria-describedby="ai-voice-disclosure"',
        "/static/js/ai-markdown.js",
        "Answers are grounded in Abhishek's portfolio knowledge.",
    ]:
        assert phrase in body

    assert 'id="particle-canvas"' not in body
    assert 'class="ai-visual"' not in body
    assert "ai-gradient-core" not in body
    assert "ai-gradient-ring" not in body
    assert "data-theme-toggle" not in body
    assert "Preview interface" not in body
    assert "not available yet" not in body
    assert script.status_code == 200
    assert markdown.status_code == 200
    assert "AbhiGlyph" in script.text
    assert "SpeechRecognition" in script.text
    assert "webkitSpeechRecognition" in script.text
    assert "formatRetryAfter" in script.text
    assert "Retry-After" in script.text
    assert "getUserMedia" not in script.text
    assert "innerHTML" not in script.text
    assert "AbhiMarkdown" in markdown.text
    assert "innerHTML" not in markdown.text
    assert "insertAdjacentHTML" not in markdown.text


def test_ambient_gradient_matches_approved_visual_contract() -> None:
    with TestClient(make_app()) as client:
        chat = client.get("/chat")
        css = client.get("/static/css/m2.css").text
        theme_init = client.get("/static/js/theme-init.js").text

    body = chat.text
    assert chat.status_code == 200
    assert '<div class="ai-ambient-gradient" aria-hidden="true"></div>' in body
    assert body.index('class="ai-ambient-gradient"') < body.index("data-conversation")
    assert "ai-visual" not in body
    assert "particle-canvas" not in body
    assert "data-theme-toggle" not in body

    lowered = css.lower()
    for token in ("#0d100e", "#67301c", "#b84b17", "#ff9b43", "#ffe0b9"):
        assert token in lowered
    assert ".ai-ambient-gradient {" in css
    assert "linear-gradient(transparent, black 24%, black 68%, transparent)" in css
    assert "linear-gradient(90deg, transparent, black 18%, black 82%, transparent)" in css
    assert "mask-composite: intersect;" in css
    assert "-webkit-mask-composite: source-in;" in css
    assert "inset: -15%;" in css
    assert "filter: blur(30px);" in css
    assert "animation: abhi-ambient-drift 9s ease-in-out infinite alternate;" in css
    assert "animation: abhi-ambient-drift 12s ease-in-out infinite alternate-reverse;" in css
    assert "@keyframes abhi-ambient-drift" in css
    assert "background: transparent;" in css
    assert "background-image: none;" in css
    assert "border-color: transparent;" in css
    assert "box-shadow: none;" in css
    assert 'html[data-motion="paused"] .ai-ambient-gradient::before' in css
    assert 'html[data-motion="paused"] .ai-ambient-gradient::after' in css
    assert "ai-gradient-core" not in css
    assert "ai-gradient-ring" not in css
    assert "dataset.theme" in theme_init
    assert "portfolio:themechange" in client_main_js()


def client_main_js() -> str:
    with TestClient(make_app()) as client:
        return client.get("/static/js/main.js").text


def test_skills_orbit_auto_rotates_with_static_python_core_and_no_toggle_button() -> None:
    with TestClient(make_app()) as client:
        home = client.get("/")
        css = client.get("/static/css/m2.css").text
        script = client.get("/static/js/orbit.js").text

    assert home.status_code == 200
    body = home.text
    assert 'id="skills-orbit"' in body
    orbit_wrap = re.search(r'<div class="orbit-wrap">.*?<div class="skills-index"', body, re.S)
    assert orbit_wrap is not None
    orbit_html = orbit_wrap.group(0)
    assert 'class="orbit-center orbit-core"' in orbit_html
    assert "<button" not in orbit_html
    assert 'type="button"' not in orbit_html
    assert "data-orbit-toggle" not in body
    assert "aria-expanded" not in orbit_html
    assert "aria-controls" not in orbit_html
    assert "Expand technology skills" not in body
    assert "Always in orbit" in orbit_html
    assert "Stacked by default" not in body
    assert "expands into orbit" not in body
    assert "Click, tap, or press Enter or Space" not in body
    assert "orbit automatically; hover to pause" in orbit_html
    assert 'class="orbit-toggle"' not in body
    assert "orbit-toggle-open" not in body
    assert ".orbit-toggle" not in css
    assert "data-expanded" not in css
    orbit_stage = re.search(r"\.orbit-stage \{[^}]*\}", css)
    assert orbit_stage is not None
    orbit_stage_rule = orbit_stage.group(0)
    assert "background: transparent;" in orbit_stage_rule
    assert "background-image: none;" in orbit_stage_rule
    assert "border-color: transparent;" in orbit_stage_rule
    assert "box-shadow: none;" in orbit_stage_rule
    assert "radial-gradient" not in orbit_stage_rule
    assert "var(--paper-raised)" not in orbit_stage_rule
    assert ".orbit-ring--inner .orbit-item:nth-child(1)" in css
    assert ".orbit-ring--outer .orbit-item:nth-child(10)" in css
    assert re.search(
        r"\.orbit-ring--inner \.orbit-items \{\s*animation: orbit-spin 34s linear infinite;", css
    )
    assert re.search(
        r"\.orbit-ring--outer \.orbit-items \{\s*animation: orbit-spin-reverse 52s linear infinite;", css
    )
    assert re.search(
        r"\.orbit-ring--inner \.orbit-node \{\s*animation: orbit-counter 34s linear infinite;", css
    )
    assert re.search(
        r"\.orbit-ring--outer \.orbit-node \{\s*animation: orbit-counter-reverse 52s linear infinite;", css
    )
    assert re.search(
        r"\.orbit-stage:hover \.orbit-items,\s*\.orbit-stage:hover \.orbit-node \{\s*"
        r"animation-play-state: paused;",
        css,
    )
    assert "@keyframes orbit-spin-reverse" in css
    assert "@keyframes orbit-counter-reverse" in css
    reduced_motion = css.split("@media (prefers-reduced-motion: reduce)")[1]
    assert ".orbit-items" in reduced_motion
    assert ".orbit-node" in reduced_motion
    assert "animation: none !important;" in reduced_motion
    center_rule = re.search(r"\.orbit-center \{[^}]*\}", css)
    assert center_rule is not None
    assert "cursor: default;" in center_rule.group(0)
    assert "cursor: pointer;" not in center_rule.group(0)
    assert "pointerenter" not in script
    assert "pointerleave" not in script
    assert "mouseenter" not in script
    assert "focusin" not in script
    assert 'orbit.classList.toggle("is-expanded", expanded);' not in script
    assert "setExpanded" not in script
    assert "data-orbit-toggle" not in script
    assert "aria-expanded" not in script
    assert 'toggle.addEventListener("click"' not in script
    assert 'item.style.setProperty("--i", String(index));' in script
    assert 'document.addEventListener("DOMContentLoaded"' in script
    assert "AbhiAI" in client_chat_js()


def client_chat_js() -> str:
    with TestClient(make_app()) as client:
        return client.get("/static/js/chat.js").text


def test_theme_specific_monochrome_icon_variants_and_pairs() -> None:
    root = Path(__file__).resolve().parents[2]
    source_dir = root / "static" / "icons"
    monochrome = [
        "cplusplus.svg",
        "fastapi.svg",
        "git.svg",
        "github.svg",
        "json.svg",
        "linux.svg",
        "openapi.svg",
        "postgresql.svg",
        "postman.svg",
        "pydantic.svg",
        "sqlalchemy.svg",
        "swagger.svg",
        "vscode.svg",
        "windows.svg",
    ]
    used_in_orbit = [
        "fastapi",
        "postgresql",
        "sqlalchemy",
        "pydantic",
        "cplusplus",
        "git",
        "github",
        "postman",
        "swagger",
        "openapi",
        "linux",
        "vscode",
        "json",
    ]

    with TestClient(make_app()) as client:
        home = client.get("/")
        css = client.get("/static/css/m2.css").text
        theme_init = client.get("/static/js/theme-init.js").text
        for filename in monochrome:
            source = (source_dir / filename).read_text(encoding="utf-8")
            for theme, color in (("light", "#171717"), ("dark", "#FFFFFF")):
                response = client.get(f"/static/icons/{theme}/{filename}")
                assert response.status_code == 200
                assert response.headers["Content-Type"].startswith("image/svg+xml")
                generated = response.text
                assert f'viewBox="{source_viewbox(source)}"' in generated
                assert color in generated
                assert "#000000" not in generated
                assert "url(" not in generated

        for slug in used_in_orbit:
            light = client.get(f"/static/icons/light/{slug}.svg")
            dark = client.get(f"/static/icons/dark/{slug}.svg")
            assert light.status_code == 200
            assert dark.status_code == 200
            assert f"/static/icons/light/{slug}.svg" in home.text
            assert f"/static/icons/dark/{slug}.svg" in home.text

        python = client.get("/static/icons/python.svg")
        assert python.status_code == 200
        assert "#387EB8" in python.text
        assert "#FFE052" in python.text
        assert client.get("/static/icons/light/python.svg").status_code == 404
        assert client.get("/static/icons/dark/python.svg").status_code == 404

    assert 'class="skill-logo-pair"' in home.text
    assert 'class="skill-logo-light"' in home.text
    assert 'class="skill-logo-dark"' in home.text
    assert 'src="/static/icons/python.svg"' in home.text
    assert 'role="img" aria-label="GitHub"' in home.text
    assert ".skill-logo-pair" in css
    assert ".skill-logo-light {" in css
    assert ".skill-logo-dark {" in css
    assert '[data-theme="dark"] .skill-logo-light' in css
    assert '[data-theme="dark"] .skill-logo-dark' in css
    assert ".skill-logo-pair .skill-logo-light {" in css
    assert ".skill-logo-pair .skill-logo-dark {" in css
    assert ".tech-icon" not in css
    assert "mask: url(" not in css
    assert "dataset.theme" in theme_init
    assert "localStorage" in theme_init


def source_viewbox(source: str) -> str:
    match = re.search(r'viewBox="([^"]+)"', source)
    assert match is not None
    return match.group(1)


def test_profile_photo_served_with_right_headers() -> None:
    with TestClient(make_app()) as client:
        response = client.get("/media/profile.webp")
        missing = client.get("/media/profile.jpg")

    assert response.status_code == 200
    assert response.headers["Content-Type"] == "image/webp"
    assert response.headers["Cache-Control"] == "public, max-age=3600"
    assert response.content.startswith(b"RIFF")
    assert 5_000 < len(response.content) < 100_000
    assert missing.status_code == 404
    assert missing.headers["Content-Type"].startswith("text/html")


@pytest.mark.parametrize(
    "filename", ["about-me.md", "profile.jpg", "..%2Fabout-me.md", "my-resume%2Fabhishrmpy.pdf"]
)
def test_media_route_does_not_expose_other_knowledge_files(filename: str) -> None:
    with TestClient(make_app()) as client:
        response = client.get(f"/media/{filename}")

    assert response.status_code == 404
    assert "Professional Summary" not in response.text
    assert "Objective" not in response.text
    assert "%PDF" not in response.text


def test_resume_view_is_inline_pdf() -> None:
    with TestClient(make_app()) as client:
        response = client.get("/resume/view")

    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.headers["Content-Disposition"].startswith('inline; filename="abhishrmpy.pdf"')
    assert response.headers["Cache-Control"] == "public, max-age=600"
    assert response.content.startswith(b"%PDF")


def test_resume_download_is_attachment() -> None:
    with TestClient(make_app()) as client:
        response = client.get("/resume/download")

    assert response.status_code == 200
    assert response.headers["Content-Type"] == "application/pdf"
    assert response.headers["Content-Disposition"].startswith('attachment; filename="abhishrmpy.pdf"')
    assert response.content.startswith(b"%PDF")


def test_robots_txt() -> None:
    with TestClient(make_app()) as client:
        response = client.get("/robots.txt")

    assert response.status_code == 200
    assert response.headers["Content-Type"].startswith("text/plain")
    assert "Disallow: /api/" in response.text


def test_missing_resume_or_photo_is_handled_without_crashing(tmp_path: Path) -> None:
    knowledge = tmp_path / "knowledge"
    knowledge.mkdir()
    for name in [
        "about-me.md",
        "skills.md",
        "education.md",
        "experience.md",
        "projects.md",
        "social-links.md",
        "problem-solving.md",
    ]:
        (knowledge / name).write_text((KNOWLEDGE_DIR / name).read_text(encoding="utf-8"), encoding="utf-8")

    app = make_app(knowledge_dir=knowledge)
    with TestClient(app) as client:
        home = client.get("/")
        resume_view = client.get("/resume/view")
        resume_download = client.get("/resume/download")
        media = client.get("/media/profile.webp")

    assert home.status_code == 200
    assert "/resume/view" not in home.text
    assert "/media/profile.webp" not in home.text
    assert "View Résumé" not in home.text
    assert resume_view.status_code == 404
    assert resume_download.status_code == 404
    assert media.status_code == 404
