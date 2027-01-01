from __future__ import annotations

import re
from pathlib import Path
from urllib.parse import quote, unquote, urlparse

from app.knowledge.markdown import (
    inline_to_plain,
    markdown_to_plain,
    render_markdown,
    split_sections,
    strip_html_comments,
)
from app.models.content import (
    ContentSection,
    EducationEntry,
    ExperienceEntry,
    LinkItem,
    MetaItem,
    PhotoInfo,
    ProblemSolving,
    Project,
    ProjectStatus,
    ResumeInfo,
    SiteContent,
    SkillCategory,
    SocialLink,
)

_BOLD_META_RE = re.compile(r"^\s*(?:[-*]\s+)?\*\*(?P<label>[^*]+?):\*\*\s*(?P<value>.*?)\s*$")
_SIMPLE_KV_RE = re.compile(r"^\s*[-*]\s+(?P<key>[^:]+?):\s*(?P<value>.*?)\s*$")
_BULLET_RE = re.compile(r"^\s*[-*]\s+(?P<item>.+?)\s*$")
_TITLE_SPLIT_RE = re.compile(r"\s+[—–]\s+")
_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PHONE_ALLOWED_RE = re.compile(r"^[+\d\s().-]+$")


class KnowledgeError(Exception):
    def __init__(self, source: str, message: str) -> None:
        super().__init__(f"{source}: {message}")
        self.source = source
        self.message = message


def _read_text(path: Path, source: str) -> str:
    if not path.is_file():
        raise KnowledgeError(source, "required knowledge file is missing")
    try:
        return path.read_text(encoding="utf-8")
    except OSError as exc:
        raise KnowledgeError(source, f"could not read file: {exc}") from exc


def _parse_bold_meta(text: str) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for line in text.splitlines():
        match = _BOLD_META_RE.match(line)
        if match:
            label = match.group("label").strip()
            value = match.group("value").strip()
            if label:
                items.append((label, value))
    return items


def _parse_simple_kv(text: str) -> list[tuple[str, str]]:
    items: list[tuple[str, str]] = []
    for line in text.splitlines():
        match = _SIMPLE_KV_RE.match(line)
        if match:
            key = match.group("key").strip()
            value = match.group("value").strip()
            if key:
                items.append((key, value))
    return items


def _parse_bullets(text: str, *, skip_meta: bool = False) -> list[str]:
    items: list[str] = []
    for line in text.splitlines():
        if skip_meta and _BOLD_META_RE.match(line):
            continue
        match = _BULLET_RE.match(line)
        if match:
            item = match.group("item").strip()
            if item:
                items.append(item)
    return items


def _plain_bullets(text: str, *, skip_meta: bool = False) -> list[str]:
    return [
        inline_to_plain(item) for item in _parse_bullets(text, skip_meta=skip_meta) if inline_to_plain(item)
    ]


def _meta_dict(items: list[tuple[str, str]]) -> dict[str, str]:
    result: dict[str, str] = {}
    for label, value in items:
        result[label.strip().lower()] = value.strip()
    return result


def _validate_http_url(value: str, source: str, field: str) -> str:
    url = value.strip()
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc or any(ch.isspace() for ch in url):
        raise KnowledgeError(source, f"{field} must be a valid http(s) URL")
    return url


def _display_from_url(url: str) -> str:
    parsed = urlparse(url)
    parts = [unquote(part) for part in parsed.path.split("/") if part]
    handle = parts[-1] if parts else parsed.netloc
    if not handle:
        return url
    return handle if handle.startswith("@") else f"@{handle}"


def _split_title(title: str) -> tuple[str, str | None]:
    pieces = _TITLE_SPLIT_RE.split(title.strip(), maxsplit=1)
    name = pieces[0].strip()
    role = pieces[1].strip() if len(pieces) > 1 and pieces[1].strip() else None
    return name, role


def _optional(meta: dict[str, str], *keys: str) -> str | None:
    for key in keys:
        value = meta.get(key, "").strip()
        if value:
            return value
    return None


def parse_about(raw: str, source: str = "about-me.md") -> dict[str, object]:
    text = strip_html_comments(raw)
    _, sections = split_sections(text)
    section_map: dict[str, str] = {}
    ordered: list[tuple[str, str]] = []
    for title, body in sections:
        key = title.strip().lower()
        section_map[key] = body
        ordered.append((key, body))

    if "personal information" not in section_map:
        raise KnowledgeError(source, "missing 'Personal Information' section")
    personal = _meta_dict(_parse_simple_kv(section_map["personal information"]))
    name = personal.get("name", "").strip()
    role = personal.get("role", "").strip()
    location = personal.get("location", "").strip()
    availability = personal.get("availability", "").strip()
    missing = [
        field
        for field, value in (
            ("Name", name),
            ("Location", location),
            ("Role", role),
            ("Availability", availability),
        )
        if not value
    ]
    if missing:
        raise KnowledgeError(source, f"Personal Information is missing: {', '.join(missing)}")

    summary_body = section_map.get("professional summary", "").strip()
    objective_body = section_map.get("career objective", "").strip()
    summary_html, _ = render_markdown(summary_body)
    objective_html, _ = render_markdown(objective_body)
    interests = _plain_bullets(section_map.get("other interests", ""))

    known = {"personal information", "professional summary", "career objective", "other interests"}
    extras: list[ContentSection] = []
    for key, body in ordered:
        if key in known or not body.strip():
            continue
        html, diagrams = render_markdown(body)
        extras.append(
            ContentSection(
                title=next(title for title, _ in sections if title.strip().lower() == key),
                kind="other",
                html=html,
                plain_text=markdown_to_plain(body),
                has_diagram=diagrams > 0,
            )
        )

    return {
        "name": name,
        "handle": personal.get("developer handle") or personal.get("handle") or None,
        "location": location,
        "role": role,
        "availability": availability,
        "summary_html": summary_html,
        "summary_text": markdown_to_plain(summary_body),
        "objective_html": objective_html,
        "objective_text": markdown_to_plain(objective_body),
        "interests": interests,
        "about_extra_sections": extras,
    }


def parse_skills(raw: str, source: str = "skills.md") -> list[SkillCategory]:
    text = strip_html_comments(raw)
    _, sections = split_sections(text)
    categories: list[SkillCategory] = []
    for title, body in sections:
        items = _plain_bullets(body)
        if items:
            categories.append(SkillCategory(name=title.strip(), items=items))
    return categories


def parse_education(raw: str, source: str = "education.md") -> list[EducationEntry]:
    text = strip_html_comments(raw)
    _, sections = split_sections(text)
    entries: list[EducationEntry] = []
    for title, body in sections:
        meta = _meta_dict(_parse_bold_meta(body))
        board = _optional(meta, "board")
        college = _optional(meta, "college", "institution") or board
        if not college:
            raise KnowledgeError(source, f"education entry '{title}' is missing a College or Board")
        _, subsections = split_sections(body, level=3)
        coursework: list[str] = []
        extras: list[ContentSection] = []
        for sub_title, sub_body in subsections:
            lower = sub_title.strip().lower()
            if "coursework" in lower:
                coursework.extend(_plain_bullets(sub_body))
                continue
            html, diagrams = render_markdown(sub_body)
            extras.append(
                ContentSection(
                    title=sub_title.strip(),
                    kind="other",
                    html=html,
                    plain_text=markdown_to_plain(sub_body),
                    has_diagram=diagrams > 0,
                )
            )
        entries.append(
            EducationEntry(
                degree=title.strip(),
                specialization=_optional(meta, "specialization", "field", "branch"),
                college=college,
                board=board,
                university=_optional(meta, "university", "affiliated university"),
                location=_optional(meta, "location"),
                expected_graduation=_optional(meta, "expected graduation", "graduation", "end year"),
                status=_optional(meta, "status"),
                coursework=coursework,
                extra_sections=extras,
            )
        )
    return entries


def parse_experience(raw: str, source: str = "experience.md") -> list[ExperienceEntry]:
    text = strip_html_comments(raw)
    _, sections = split_sections(text)
    entries: list[ExperienceEntry] = []
    for title, body in sections:
        if "internal" in title.strip().lower():
            continue
        meta_items = _parse_bold_meta(body)
        meta = [MetaItem(label=label, value=value) for label, value in meta_items if value]
        bullets = _plain_bullets(body, skip_meta=True)
        if not meta and not bullets:
            continue
        labels = {item.label.lower() for item in meta}
        category = "achievement" if any("academic" in label for label in labels) else "hackathon"
        name, role = _split_title(title)
        entries.append(
            ExperienceEntry(
                name=name,
                role=role,
                heading=title.strip(),
                meta=meta,
                bullets=bullets,
                category=category,
            )
        )
    return entries


def parse_socials(raw: str, source: str = "social-links.md") -> list[SocialLink]:
    text = strip_html_comments(raw)
    _, sections = split_sections(text)
    links: list[SocialLink] = []
    for title, body in sections:
        pairs = _parse_simple_kv(body)
        if not pairs:
            continue
        values = {key.strip().lower(): value.strip() for key, value in pairs}
        platform = title.strip()
        platform_lower = platform.lower()
        value = values.get("url") or values.get("address") or ""

        if "email" in platform_lower or "e-mail" in platform_lower:
            address = value or next((v for v in values.values() if v), "")
            if not address:
                continue
            if not _EMAIL_RE.match(address):
                raise KnowledgeError(source, "Email must be a valid email address")
            links.append(
                SocialLink(
                    platform=platform,
                    kind="email",
                    group="primary",
                    href=f"mailto:{address}",
                    display=address,
                    external=False,
                )
            )
            continue

        if not value:
            continue
        url = _validate_http_url(value, source, f"{platform} URL")
        if "github" in platform_lower:
            kind, group = "github", "primary"
        elif "linkedin" in platform_lower:
            kind, group = "linkedin", "primary"
        elif "leetcode" in platform_lower:
            kind, group = "leetcode", "technical"
        elif "devpost" in platform_lower:
            kind, group = "devpost", "technical"
        elif "twitter" in platform_lower or platform_lower == "x":
            kind, group = "x", "social"
        elif "youtube" in platform_lower:
            kind, group = "youtube", "social"
        elif "instagram" in platform_lower:
            kind, group = "instagram", "social"
        else:
            kind, group = "link", "social"
        links.append(
            SocialLink(
                platform=platform,
                kind=kind,
                group=group,
                href=url,
                display=_display_from_url(url),
                external=True,
            )
        )
    return links


def parse_phone(raw: str, source: str = "phonenum.md") -> SocialLink | None:
    text = strip_html_comments(raw).strip()
    if not text:
        return None
    if not _PHONE_ALLOWED_RE.match(text):
        raise KnowledgeError(source, "Phone number must contain only digits and phone punctuation")
    digits = re.sub(r"\D", "", text)
    if text.startswith("+"):
        if not 8 <= len(digits) <= 15:
            raise KnowledgeError(source, "Phone number must contain 8 to 15 digits")
        return SocialLink(
            platform="Phone",
            kind="phone",
            group="primary",
            href=f"tel:+{digits}",
            display=f"+{digits}",
            external=False,
        )
    if text.startswith("00"):
        digits = digits[2:]
        if not 8 <= len(digits) <= 15:
            raise KnowledgeError(source, "Phone number must contain 8 to 15 digits")
        return SocialLink(
            platform="Phone",
            kind="phone",
            group="primary",
            href=f"tel:+{digits}",
            display=f"+{digits}",
            external=False,
        )
    digits = digits.lstrip("0")
    if len(digits) == 10:
        return SocialLink(
            platform="Phone",
            kind="phone",
            group="primary",
            href=f"tel:+91{digits}",
            display=digits,
            external=False,
        )
    if len(digits) == 12 and digits.startswith("91"):
        return SocialLink(
            platform="Phone",
            kind="phone",
            group="primary",
            href=f"tel:+{digits}",
            display=digits[2:],
            external=False,
        )
    if 8 <= len(digits) <= 15:
        return SocialLink(
            platform="Phone",
            kind="phone",
            group="primary",
            href=f"tel:+{digits}",
            display=digits,
            external=False,
        )
    raise KnowledgeError(source, "Phone number must contain 8 to 15 digits")


def _status_from_value(value: str | None, project_name: str, source: str) -> ProjectStatus:
    if value is None or not value.strip():
        raise KnowledgeError(
            source,
            f"project '{project_name}' must declare a Status (Proposed, In progress, or Implemented)",
        )
    normalized = re.sub(r"[\s_-]+", " ", value.strip().lower())
    mapping = {
        "proposed": ProjectStatus.proposed,
        "planned": ProjectStatus.proposed,
        "concept": ProjectStatus.proposed,
        "in progress": ProjectStatus.in_progress,
        "implemented": ProjectStatus.implemented,
        "completed": ProjectStatus.implemented,
    }
    status = mapping.get(normalized)
    if status is None:
        raise KnowledgeError(
            source,
            f"project '{project_name}' has an unknown Status '{value}' "
            "(use Proposed, In progress, or Implemented)",
        )
    return status


def _slugify(value: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if not slug:
        raise KnowledgeError("projects.md", f"project name '{value}' cannot be converted into a URL slug")
    return slug


def parse_projects(raw: str, source: str = "projects.md") -> list[Project]:
    text = strip_html_comments(raw)
    _, sections = split_sections(text)
    projects: list[Project] = []
    seen_slugs: set[str] = set()

    for title, body in sections:
        name, tagline = _split_title(title)
        meta = _meta_dict(_parse_bold_meta(body))
        status = _status_from_value(meta.get("status"), name, source)

        stack_raw = _optional(meta, "tech stack", "stack", "technologies") or ""
        stack = [part.strip() for part in stack_raw.split(",") if part.strip()]
        if not stack:
            raise KnowledgeError(source, f"project '{name}' is missing a Tech Stack")

        repository_url = _optional(meta, "repository", "repository url", "github")
        live_url = _optional(meta, "live demo", "live", "demo")
        api_docs_url = _optional(meta, "api documentation", "api docs", "documentation")
        if repository_url:
            repository_url = _validate_http_url(repository_url, source, f"{name} repository URL")
        if live_url:
            live_url = _validate_http_url(live_url, source, f"{name} live demo URL")
        if api_docs_url:
            api_docs_url = _validate_http_url(api_docs_url, source, f"{name} API documentation URL")

        _, subsections = split_sections(body, level=3)
        project_sections: list[ContentSection] = []
        features: list[str] = []
        for sub_title, sub_body in subsections:
            lower = sub_title.strip().lower()
            if lower == "overview":
                kind = "overview"
            elif "feature" in lower:
                kind = "features"
            elif "architecture" in lower or "diagram" in lower:
                kind = "architecture"
            else:
                kind = "other"
            html, diagrams = render_markdown(sub_body)
            plain = markdown_to_plain(sub_body)
            project_sections.append(
                ContentSection(
                    title=sub_title.strip(),
                    kind=kind,
                    html=html,
                    plain_text=plain,
                    has_diagram=diagrams > 0,
                )
            )
            if kind == "features":
                for item in _plain_bullets(sub_body):
                    if item not in features:
                        features.append(item)

        if not project_sections:
            raise KnowledgeError(source, f"project '{name}' has no content sections")

        overview = next((section for section in project_sections if section.kind == "overview"), None)
        summary = (overview.plain_text if overview else "") or next(
            (section.plain_text for section in project_sections if section.plain_text), ""
        )
        summary = summary or tagline or name

        slug = _slugify(name)
        if slug in seen_slugs:
            raise KnowledgeError(source, f"duplicate project slug '{slug}'")
        seen_slugs.add(slug)

        projects.append(
            Project(
                slug=slug,
                name=name,
                tagline=tagline,
                status=status,
                stack=stack,
                repository_url=repository_url,
                live_url=live_url,
                api_docs_url=api_docs_url,
                summary=summary,
                sections=project_sections,
                features=features,
            )
        )
    return projects


def parse_problem_solving(raw: str, source: str = "problem-solving.md") -> ProblemSolving:
    text = strip_html_comments(raw)
    preamble, sections = split_sections(text)
    preamble_kv = {key.strip().lower(): value.strip() for key, value in _parse_simple_kv(preamble)}
    preferred_language = preamble_kv.get("preferred language") or None

    stats: list[MetaItem] = []
    coding_profiles: list[LinkItem] = []
    dsa_repositories: list[LinkItem] = []
    achievements: list[str] = []

    for title, body in sections:
        lower = title.strip().lower()
        if lower == "leetcode":
            for label, value in _parse_simple_kv(body):
                cleaned = value.strip()
                if cleaned:
                    stats.append(MetaItem(label=label.strip(), value=cleaned))
        elif "coding profile" in lower:
            for name, value in _parse_simple_kv(body):
                cleaned = value.strip()
                if not cleaned:
                    continue
                url = _validate_http_url(cleaned, source, f"{name} profile URL")
                coding_profiles.append(LinkItem(name=name.strip(), url=url, display=_display_from_url(url)))
        elif "dsa" in lower or "repository" in lower:
            for name, value in _parse_simple_kv(body):
                cleaned = value.strip()
                if not cleaned:
                    continue
                url = _validate_http_url(cleaned, source, f"{name} repository URL")
                dsa_repositories.append(LinkItem(name=name.strip(), url=url, display=_display_from_url(url)))
        elif "achievement" in lower:
            for item in _plain_bullets(body):
                if item:
                    achievements.append(item)

    return ProblemSolving(
        preferred_language=preferred_language,
        leetcode_stats=stats,
        coding_profiles=coding_profiles,
        dsa_repositories=dsa_repositories,
        achievements=achievements,
    )


def _find_photo(knowledge_dir: Path) -> PhotoInfo | None:
    images_dir = knowledge_dir / "images"
    if not images_dir.is_dir():
        return None
    candidates = [
        path
        for path in images_dir.iterdir()
        if path.is_file()
        and path.stem.lower() == "profile"
        and path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
    ]
    if not candidates:
        return None
    photo = sorted(candidates, key=lambda item: item.name.lower())[0]
    return PhotoInfo(filename=photo.name, url=f"/media/{quote(photo.name)}", path=photo)


def _find_resume(knowledge_dir: Path) -> ResumeInfo | None:
    resume_dir = knowledge_dir / "my-resume"
    if not resume_dir.is_dir():
        return None
    candidates = [path for path in resume_dir.iterdir() if path.is_file() and path.suffix.lower() == ".pdf"]
    if not candidates:
        return None
    resume = sorted(candidates, key=lambda item: item.name.lower())[0]
    return ResumeInfo(filename=resume.name, path=resume)


def _guard(source: str, action):
    try:
        return action()
    except KnowledgeError:
        raise
    except Exception as exc:
        raise KnowledgeError(source, str(exc)) from exc


def load_site_content(knowledge_dir: Path) -> SiteContent:
    knowledge_dir = Path(knowledge_dir)
    if not knowledge_dir.is_dir():
        raise KnowledgeError("knowledge", f"directory not found: {knowledge_dir}")

    def read(name: str) -> str:
        return _read_text(knowledge_dir / name, name)

    about = _guard("about-me.md", lambda: parse_about(read("about-me.md")))
    skills = _guard("skills.md", lambda: parse_skills(read("skills.md")))
    education = _guard("education.md", lambda: parse_education(read("education.md")))
    experience = _guard("experience.md", lambda: parse_experience(read("experience.md")))
    projects = _guard("projects.md", lambda: parse_projects(read("projects.md")))
    socials = _guard("social-links.md", lambda: parse_socials(read("social-links.md")))
    phone_path = knowledge_dir / "my-resume" / "phonenum.md"
    if not phone_path.is_file():
        phone_path = knowledge_dir / "phonenum.md"
    if phone_path.is_file():
        phone = _guard(
            phone_path.name,
            lambda: parse_phone(_read_text(phone_path, phone_path.name), phone_path.name),
        )
        if phone is not None:
            socials.append(phone)
    problem_solving = (
        _guard("problem-solving.md", lambda: parse_problem_solving(read("problem-solving.md")))
        if (knowledge_dir / "problem-solving.md").is_file()
        else ProblemSolving()
    )

    return SiteContent(
        **about,
        skills=skills,
        problem_solving=problem_solving,
        education=education,
        experience=experience,
        projects=projects,
        socials=socials,
        photo=_find_photo(knowledge_dir),
        resume=_find_resume(knowledge_dir),
    )
