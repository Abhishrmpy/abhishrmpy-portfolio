from __future__ import annotations

import logging
import os
from pathlib import Path

import pytest

from app.knowledge.loader import KnowledgeError, KnowledgeRepository, load_site_content
from app.knowledge.markdown import (
    inline_to_plain,
    markdown_to_plain,
    render_markdown,
    split_sections,
    strip_html_comments,
)
from app.knowledge.parsers import (
    parse_about,
    parse_phone,
    parse_problem_solving,
    parse_projects,
    parse_socials,
)


def _bump_mtime(path: Path) -> None:
    stat = path.stat()
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 5_000_000_000))


def test_actual_knowledge_loads_expected_profile(knowledge_dir: Path) -> None:
    content = load_site_content(knowledge_dir)

    assert content.name == "Abhishek Sharma"
    assert content.handle == "abhishrmpy"
    assert content.role == "Aspiring Backend Engineer"
    assert content.availability == "Open to backend engineering internships"
    assert content.location == "Punjab, India"
    assert "backend engineering" in content.summary_text.lower()
    assert content.objective_text
    assert "Content creation" in content.interests


def test_skills_ignore_html_comments(knowledge_dir: Path) -> None:
    content = load_site_content(knowledge_dir)
    categories = {category.name: category.items for category in content.skills}

    assert categories["Programming Languages"] == ["Python", "C++"]
    assert "FastAPI" in categories["Backend Development"]
    all_items = [item for items in categories.values() for item in items]
    assert "Docker" not in all_items
    assert "Django" not in all_items
    assert "Redis" not in all_items


def test_education_is_parsed(knowledge_dir: Path) -> None:
    content = load_site_content(knowledge_dir)
    entry = content.education[0]

    assert entry.degree == "Bachelor of Technology (B.Tech)"
    assert entry.specialization == "Computer Science and Engineering"
    assert entry.college == "Indo Global College of Engineering"
    assert entry.university == "I.K. Gujral Punjab Technical University"
    assert entry.expected_graduation == "2028"
    assert entry.status == "Pursuing"
    assert "Data Structures and Algorithms" in entry.coursework


def test_experience_groups_and_internal_guidance_hidden(knowledge_dir: Path) -> None:
    content = load_site_content(knowledge_dir)

    assert [entry.name for entry in content.hackathons] == ["OpenAI Hackathon", "Srijan Setu"]
    assert [entry.name for entry in content.achievements] == [
        "National-Level Science Exhibition",
        "Science Exhibition",
    ]
    assert content.achievements[0].role == "Second Position"
    assert "Arduino Uno" in " ".join(content.achievements[0].bullets)
    joined = " ".join(
        f"{entry.name} {entry.heading} {' '.join(entry.bullets)}" for entry in content.experience
    ).lower()
    assert "pisoft" not in joined
    assert "internal portfolio" not in joined
    assert "never displayed" not in joined


def test_projects_are_proposed_and_have_derived_diagrams(knowledge_dir: Path) -> None:
    content = load_site_content(knowledge_dir)

    assert [project.slug for project in content.projects] == ["internsetu", "contextengine", "modelgateway"]
    for project in content.projects:
        assert project.status.value == "proposed"
        assert project.status_label == "Proposed"
        assert project.repository_url is None
        assert project.live_url is None
        assert project.api_docs_url is None
        assert project.has_diagram is True
        assert project.features
        assert "Internal" not in project.summary


def test_socials_are_grouped(knowledge_dir: Path) -> None:
    content = load_site_content(knowledge_dir)

    assert [link.kind for link in content.primary_socials] == ["github", "linkedin", "email", "phone"]
    assert [link.kind for link in content.technical_socials] == ["leetcode", "devpost"]
    assert [link.kind for link in content.social_socials] == ["x", "youtube", "instagram"]
    email = content.email_link
    assert email is not None
    assert email.href == "mailto:abhishrmpy127@gmail.com"
    assert email.external is False
    phone = content.phone_link
    assert phone is not None
    assert phone.href == "tel:+917209535761"
    assert phone.display == "7209535761"
    assert phone.external is False
    assert content.leetcode_url == "https://leetcode.com/u/pkfTbSuB4Z/"


def test_problem_solving_and_assets(knowledge_dir: Path) -> None:
    content = load_site_content(knowledge_dir)

    assert content.problem_solving.preferred_language == "C++"
    assert content.problem_solving.leetcode_stats == []
    assert content.problem_solving.coding_profiles == []
    assert content.problem_solving.dsa_repositories == []
    assert content.has_problem_solving is True
    assert content.photo is not None
    assert content.photo.url == "/media/profile.webp"
    assert content.photo.path.name == "profile.webp"
    assert content.resume is not None
    assert content.resume.filename == "abhishrmpy.pdf"
    assert content.resume.path.is_file()


def test_public_dict_has_no_filesystem_paths(knowledge_dir: Path) -> None:
    content = load_site_content(knowledge_dir)
    serialized = str(content.public_dict())

    assert "path" not in serialized
    assert str(knowledge_dir).replace("\\", "\\\\") not in serialized
    assert "openrouter" not in serialized.lower()


def test_strip_comments_handles_closed_and_unclosed() -> None:
    assert strip_html_comments("a<!-- secret -->b") == "ab"
    assert strip_html_comments("a<!-- never closed\n# Heading") == "a"
    assert strip_html_comments("a<!-- x -->b<!-- y -->c") == "abc"


def test_markdown_escapes_html_and_extracts_mermaid() -> None:
    source = "Hello <script>alert(1)</script>\n\n```mermaid\nflowchart LR\n  A[Start] -> B[End]\n```\n"
    html, diagrams = render_markdown(source)

    assert diagrams == 1
    assert "<script>" not in html
    assert "&lt;script&gt;" in html
    assert '<pre class="mermaid">' in html
    assert "A[Start]" in html


def test_markdown_to_plain_removes_markup_and_code() -> None:
    source = "**Bold** text with [link](https://example.com).\n\n```mermaid\nflowchart LR\n  A -> B\n```"
    plain = markdown_to_plain(source)

    assert plain == "Bold text with link."
    assert inline_to_plain("`code` and **bold**") == "code and bold"


def test_split_sections_ignores_headings_inside_code_fences() -> None:
    source = (
        "preamble\n\n## First\n\n```\n## Not a heading\n```\n\n### Sub\nbody\n\n## Second\n\n### Sub two\n"
    )
    preamble, sections = split_sections(source)
    assert preamble == "preamble"
    assert [title for title, _ in sections] == ["First", "Second"]
    _, subs = split_sections(sections[0][1], level=3)
    assert [title for title, _ in subs] == ["Sub"]


def test_parse_projects_empty_when_only_comments() -> None:
    raw = "# Projects\n\n<!--\nNo approved projects yet.\n## Fake Project\n- **Status:** Implemented\n-->\n"
    assert parse_projects(raw) == []


def test_parse_projects_supports_optional_fields_links_and_hidden_status_templates() -> None:
    raw = """# Projects

## Demo Project — Example Tool

- **Status:** In progress
- **Tech Stack:** FastAPI, Redis
- **Repository:** https://github.com/example/demo
- **Live Demo:** https://demo.example.com
- **API Documentation:** https://demo.example.com/docs

### Overview

A **real** project overview with <script>alert(1)</script>.

### Implemented Features

- Feature one

### Proposed Features

- Feature two

### API Endpoints

| Method | Path | Description |
| --- | --- | --- |
| GET | /items | List items |
"""
    projects = parse_projects(raw)
    assert len(projects) == 1
    project = projects[0]
    assert project.slug == "demo-project"
    assert project.name == "Demo Project"
    assert project.tagline == "Example Tool"
    assert project.status.value == "in-progress"
    assert project.stack == ["FastAPI", "Redis"]
    assert project.repository_url == "https://github.com/example/demo"
    assert project.live_url == "https://demo.example.com"
    assert project.api_docs_url == "https://demo.example.com/docs"
    assert project.features == ["Feature one", "Feature two"]
    overview = project.overview
    assert overview is not None
    assert "<script>" not in overview.html
    assert "&lt;script&gt;" in overview.html
    endpoint_section = next(section for section in project.sections if section.title == "API Endpoints")
    assert "List items" in endpoint_section.html


def test_parse_projects_requires_valid_status_and_urls() -> None:
    with pytest.raises(KnowledgeError, match="Status"):
        parse_projects("## P\n- **Tech Stack:** Python\n\n### Overview\nText\n")
    with pytest.raises(KnowledgeError, match="unknown Status"):
        parse_projects("## P\n- **Status:** Done-ish\n- **Tech Stack:** Python\n\n### Overview\nText\n")
    with pytest.raises(KnowledgeError, match="http"):
        parse_projects(
            "## P\n- **Status:** Implemented\n- **Tech Stack:** Python\n"
            "- **Repository:** javascript:alert(1)\n\n### Overview\nText\n"
        )


def test_parse_projects_rejects_duplicate_slugs() -> None:
    entry = "## Same\n- **Status:** Proposed\n- **Tech Stack:** Python\n\n### Overview\nText\n"
    with pytest.raises(KnowledgeError, match="duplicate"):
        parse_projects(entry + "\n" + entry)


def test_parse_socials_hides_empty_and_rejects_bad_urls() -> None:
    raw = "# Social\n\n## GitHub\n- URL: https://github.com/example\n\n## Codeforces\n- URL:\n"
    links = parse_socials(raw)
    assert len(links) == 1
    assert links[0].href == "https://github.com/example"

    with pytest.raises(KnowledgeError):
        parse_socials("## GitHub\n- URL: ftp://example.com\n")
    with pytest.raises(KnowledgeError):
        parse_socials("## Email\n- Address: not-an-email\n")


def test_parse_phone_normalizes_and_validates() -> None:
    phone = parse_phone("7209535761")
    assert phone is not None
    assert phone.href == "tel:+917209535761"
    assert phone.display == "7209535761"
    assert phone.kind == "phone"
    assert phone.group == "primary"
    assert parse_phone("<!-- hidden -->\n") is None
    assert parse_phone("+91 72095 35761").href == "tel:+917209535761"
    with pytest.raises(KnowledgeError):
        parse_phone("not-a-number")
    with pytest.raises(KnowledgeError):
        parse_phone("123")


def test_parse_problem_solving_supports_future_statistics() -> None:
    raw = """# Problem Solving

- Preferred Language: C++

## LeetCode
- Problems Solved: 120
- Contest Rating:
- Global Ranking: 50000

## Coding Profiles
- Codeforces: https://codeforces.com/profile/example
- HackerRank:

## DSA Repository
- GitHub: https://github.com/example/dsa

## Achievements
- Solved 300 problems across platforms.

## Notes
Ignored section.
"""
    ps = parse_problem_solving(raw)
    assert ps.preferred_language == "C++"
    assert [(item.label, item.value) for item in ps.leetcode_stats] == [
        ("Problems Solved", "120"),
        ("Global Ranking", "50000"),
    ]
    assert [link.name for link in ps.coding_profiles] == ["Codeforces"]
    assert [link.name for link in ps.dsa_repositories] == ["GitHub"]
    assert ps.achievements == ["Solved 300 problems across platforms."]


def test_parse_about_requires_personal_fields() -> None:
    with pytest.raises(KnowledgeError, match="missing"):
        parse_about("## Personal Information\n- Name: Someone\n")


def test_repository_initial_load_failure(knowledge_copy: Path) -> None:
    (knowledge_copy / "about-me.md").unlink()
    with pytest.raises(KnowledgeError, match="missing"):
        KnowledgeRepository(knowledge_copy)


def test_repository_reloads_on_change_and_keeps_last_good_on_error(knowledge_copy: Path) -> None:
    repo = KnowledgeRepository(knowledge_copy)
    assert repo.get().interests[0] == "Content creation"

    about = knowledge_copy / "about-me.md"
    about.write_text(
        about.read_text(encoding="utf-8").replace("Content creation", "Systems thinking"),
        encoding="utf-8",
    )
    _bump_mtime(about)
    assert repo.get().interests[0] == "Systems thinking"
    assert repo.last_reload_ok is True

    good_snapshot = repo.get()
    projects = knowledge_copy / "projects.md"
    projects.write_text("## Broken\n- **Status:** Unknown\n", encoding="utf-8")
    _bump_mtime(projects)
    assert repo.get() is good_snapshot
    assert repo.last_reload_ok is False

    projects.write_text("# Projects\n\n<!-- none -->\n", encoding="utf-8")
    _bump_mtime(projects)
    repaired = repo.get()
    assert repaired.projects == []
    assert repaired is not good_snapshot
    assert repo.last_reload_ok is True


def test_repository_detects_asset_changes(knowledge_copy: Path) -> None:
    repo = KnowledgeRepository(knowledge_copy)
    assert repo.get().photo is not None
    (knowledge_copy / "images" / "profile.webp").unlink()
    snapshot = repo.get()
    assert snapshot.photo is None


def test_repository_initial_load_logs_counts(knowledge_copy: Path, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO, logger="app.knowledge.loader")
    repo = KnowledgeRepository(knowledge_copy)
    assert repo.snapshot.projects
    assert any("Knowledge content loaded" in record.message for record in caplog.records)
