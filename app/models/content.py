from __future__ import annotations

from enum import StrEnum
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class ContentSection(BaseModel):
    model_config = ConfigDict(frozen=True)

    title: str
    kind: str = "other"
    html: str
    plain_text: str = ""
    has_diagram: bool = False


class PhotoInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    filename: str
    url: str
    path: Path


class ResumeInfo(BaseModel):
    model_config = ConfigDict(frozen=True)

    filename: str
    path: Path


class SocialLink(BaseModel):
    model_config = ConfigDict(frozen=True)

    platform: str
    kind: str
    group: Literal["primary", "technical", "social"]
    href: str
    display: str
    external: bool


class SkillCategory(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    items: list[str]


class LinkItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    url: str
    display: str


class MetaItem(BaseModel):
    model_config = ConfigDict(frozen=True)

    label: str
    value: str


class ProblemSolving(BaseModel):
    model_config = ConfigDict(frozen=True)

    preferred_language: str | None = None
    leetcode_stats: list[MetaItem] = Field(default_factory=list)
    coding_profiles: list[LinkItem] = Field(default_factory=list)
    dsa_repositories: list[LinkItem] = Field(default_factory=list)
    achievements: list[str] = Field(default_factory=list)

    @property
    def has_content(self) -> bool:
        return bool(
            self.preferred_language
            or self.leetcode_stats
            or self.coding_profiles
            or self.dsa_repositories
            or self.achievements
        )


class EducationEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    degree: str
    specialization: str | None = None
    college: str
    board: str | None = None
    university: str | None = None
    location: str | None = None
    expected_graduation: str | None = None
    status: str | None = None
    coursework: list[str] = Field(default_factory=list)
    extra_sections: list[ContentSection] = Field(default_factory=list)


class ExperienceEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    role: str | None = None
    heading: str
    meta: list[MetaItem] = Field(default_factory=list)
    bullets: list[str] = Field(default_factory=list)
    category: Literal["hackathon", "achievement"]


class ProjectStatus(StrEnum):
    proposed = "proposed"
    in_progress = "in-progress"
    implemented = "implemented"

    @property
    def label(self) -> str:
        return {
            ProjectStatus.proposed: "Proposed",
            ProjectStatus.in_progress: "In progress",
            ProjectStatus.implemented: "Implemented",
        }[self]


class Project(BaseModel):
    model_config = ConfigDict(frozen=True)

    slug: str
    name: str
    tagline: str | None = None
    status: ProjectStatus
    stack: list[str]
    repository_url: str | None = None
    live_url: str | None = None
    api_docs_url: str | None = None
    summary: str
    sections: list[ContentSection] = Field(default_factory=list)
    features: list[str] = Field(default_factory=list)

    @property
    def has_diagram(self) -> bool:
        return any(section.has_diagram for section in self.sections)

    @property
    def overview(self) -> ContentSection | None:
        return next((s for s in self.sections if s.kind == "overview"), None)

    @property
    def status_label(self) -> str:
        return self.status.label

    @property
    def status_note(self) -> str:
        if self.status is ProjectStatus.proposed:
            return "Proposed concept — the features described are planned, not yet implemented."
        if self.status is ProjectStatus.in_progress:
            return "In progress — some capabilities may not be complete."
        return "Implemented project."


class SiteContent(BaseModel):
    model_config = ConfigDict(frozen=True)

    name: str
    handle: str | None = None
    location: str
    role: str
    availability: str
    summary_html: str
    summary_text: str
    objective_html: str
    objective_text: str
    interests: list[str] = Field(default_factory=list)
    about_extra_sections: list[ContentSection] = Field(default_factory=list)
    skills: list[SkillCategory] = Field(default_factory=list)
    problem_solving: ProblemSolving = Field(default_factory=ProblemSolving)
    education: list[EducationEntry] = Field(default_factory=list)
    experience: list[ExperienceEntry] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    socials: list[SocialLink] = Field(default_factory=list)
    photo: PhotoInfo | None = None
    resume: ResumeInfo | None = None

    @property
    def primary_socials(self) -> list[SocialLink]:
        return [link for link in self.socials if link.group == "primary"]

    @property
    def technical_socials(self) -> list[SocialLink]:
        return [link for link in self.socials if link.group == "technical"]

    @property
    def social_socials(self) -> list[SocialLink]:
        return [link for link in self.socials if link.group == "social"]

    @property
    def leetcode_url(self) -> str | None:
        return next((link.href for link in self.socials if link.kind == "leetcode"), None)

    @property
    def email_link(self) -> SocialLink | None:
        return next((link for link in self.socials if link.kind == "email"), None)

    @property
    def phone_link(self) -> SocialLink | None:
        return next((link for link in self.socials if link.kind == "phone"), None)

    @property
    def has_problem_solving(self) -> bool:
        return self.problem_solving.has_content or self.leetcode_url is not None

    @property
    def hackathons(self) -> list[ExperienceEntry]:
        return [entry for entry in self.experience if entry.category == "hackathon"]

    @property
    def achievements(self) -> list[ExperienceEntry]:
        return [entry for entry in self.experience if entry.category == "achievement"]

    @property
    def meta_description(self) -> str:
        text = self.summary_text or self.role
        if len(text) <= 158:
            return text
        return text[:155].rsplit(" ", 1)[0] + "…"

    def public_dict(self) -> dict[str, object]:
        project_summaries = []
        for project in self.projects:
            project_summaries.append(
                {
                    "slug": project.slug,
                    "name": project.name,
                    "tagline": project.tagline,
                    "status": project.status.value,
                    "status_label": project.status_label,
                    "stack": project.stack,
                    "summary": project.summary,
                    "features": project.features,
                    "links": {
                        "repository": project.repository_url,
                        "live": project.live_url,
                        "api_docs": project.api_docs_url,
                    },
                    "url": f"/projects/{project.slug}",
                }
            )
        return {
            "profile": {
                "name": self.name,
                "handle": self.handle,
                "location": self.location,
                "role": self.role,
                "availability": self.availability,
                "summary_html": self.summary_html,
                "objective_html": self.objective_html,
                "interests": self.interests,
            },
            "photo": {"url": self.photo.url} if self.photo else None,
            "resume": (
                {
                    "filename": self.resume.filename,
                    "view_url": "/resume/view",
                    "download_url": "/resume/download",
                }
                if self.resume
                else None
            ),
            "skills": [{"category": skill.name, "items": skill.items} for skill in self.skills],
            "problem_solving": {
                "preferred_language": self.problem_solving.preferred_language,
                "leetcode_url": self.leetcode_url,
                "leetcode_stats": [
                    {"label": item.label, "value": item.value} for item in self.problem_solving.leetcode_stats
                ],
                "coding_profiles": [
                    {"name": item.name, "url": item.url} for item in self.problem_solving.coding_profiles
                ],
                "dsa_repositories": [
                    {"name": item.name, "url": item.url} for item in self.problem_solving.dsa_repositories
                ],
                "achievements": self.problem_solving.achievements,
            },
            "education": [
                {
                    "degree": entry.degree,
                    "specialization": entry.specialization,
                    "college": entry.college,
                    "board": entry.board,
                    "university": entry.university,
                    "location": entry.location,
                    "expected_graduation": entry.expected_graduation,
                    "status": entry.status,
                    "coursework": entry.coursework,
                }
                for entry in self.education
            ],
            "experience": [
                {
                    "name": entry.name,
                    "role": entry.role,
                    "category": entry.category,
                    "meta": [{"label": item.label, "value": item.value} for item in entry.meta],
                    "bullets": entry.bullets,
                }
                for entry in self.experience
            ],
            "projects": project_summaries,
            "socials": [
                {
                    "platform": link.platform,
                    "kind": link.kind,
                    "group": link.group,
                    "href": link.href,
                    "display": link.display,
                }
                for link in self.socials
            ],
        }
