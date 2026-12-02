"""Duplicated API contract for the frontend (architecture section 10).

Kept separate from app/ on purpose: the frontend validates every incoming
response through these models (TypeAdapter), and any contract change is
propagated here in the same PR (enforced by tests/test_web_models.py).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class Section(BaseModel):
    section_id: str
    heading: str
    level: int
    path: list[str]
    ordinal: int
    char_count: int
    markdown: str = ""


class UserStory(BaseModel):
    title: str
    description: str = ""
    acceptance: list[str] = Field(default_factory=list)
    source_ref: list[str] = Field(min_length=1)
    priority: str | None = None
    points: int | None = None


class Epic(BaseModel):
    epic_ref: str
    title: str
    description: str = ""
    acceptance: list[str] = Field(default_factory=list)
    source_ref: list[str] = Field(default_factory=list)
    stories: list[UserStory] = Field(default_factory=list[UserStory])


class Ambiguity(BaseModel):
    question: str
    context: str = ""


class TicketDraft(BaseModel):
    epics: list[Epic] = Field(default_factory=list[Epic])
    ambiguities: list[Ambiguity] = Field(default_factory=list[Ambiguity])


class GenerateResponse(BaseModel):
    fingerprint: str
    sections: list[Section]
    modules: list[str]
    failed_modules: list[str]
    warnings: list[str]
    draft: TicketDraft
    run_dir: str = ""


class RunError(BaseModel):
    stage: str
    error: str


class RunMeta(BaseModel):
    filename: str
    fingerprint: str
    model_alias: str
    started_at: str
    duration_s: float | None = None
