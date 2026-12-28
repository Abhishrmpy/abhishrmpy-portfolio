from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, Field


class ContributionDay(BaseModel):
    date: date
    count: int = Field(ge=0)
    level: int = Field(ge=0, le=4)


class GitHubActivity(BaseModel):
    username: str
    total_contributions: int = Field(ge=0)
    current_streak: int = Field(ge=0)
    longest_streak: int = Field(ge=0)
    repositories: int = Field(ge=0)
    contributions: list[ContributionDay]
    period_start: date
    period_end: date
    updated_at: datetime
    stale: bool = False
