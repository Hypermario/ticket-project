"""Agent schemas shared between LLM output, SQLAlchemy models and API responses.

Architecture section 5: Section, Module, ModulePlanList, UserStory, Epic,
ModuleDraft, TicketDraft. These models are pydantic at every boundary: the
LLM structured output, the persistence layer and the API responses all
validate through them. They must stay importable without an LLM gateway:
the partition and traceability invariants run on them deterministically.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Section(BaseModel):
    """Table of contents entry with its content, frozen at ingestion."""

    section_id: str = Field(min_length=1)
    heading: str
    level: int = Field(ge=1, le=6)
    path: list[str]
    ordinal: int = Field(ge=0)
    char_count: int = Field(ge=0)
    markdown: str = ""


class Module(BaseModel):
    """Planner output unit: a coherent group of spec sections."""

    module_id: str = Field(min_length=1)
    title: str
    description: str = ""
    sections: list[str] = Field(min_length=1)


class ModuleDependency(BaseModel):
    """Directed dependency between two modules of the plan."""

    from_module_id: str
    to_module_id: str
    reason: str = ""


class ModulePlanList(BaseModel):
    """Planner output. The union of its modules' sections must equal the
    table of contents exactly: verified in code, never trusted."""

    modules: list[Module] = Field(min_length=1)
    dependances: list[ModuleDependency] = Field(default_factory=list[ModuleDependency])


class UserStory(BaseModel):
    """A story with mandatory source_ref traceability to spec sections."""

    title: str
    description: str = ""
    acceptance: list[str] = Field(default_factory=list[str])
    source_ref: list[str] = Field(min_length=1)
    priority: str | None = None
    points: int | None = Field(default=None, ge=0)


class EpicInput(BaseModel):
    """Epic metadata accepted by the writer's start_epic tool."""

    model_config = ConfigDict(extra="forbid")

    epic_ref: str = Field(min_length=1)
    title: str
    description: str = ""
    acceptance: list[str] = Field(default_factory=list[str])
    source_ref: list[str] = Field(default_factory=list[str])


class Epic(BaseModel):
    """Epic with attached stories, traceable to spec sections."""

    epic_ref: str = Field(min_length=1)
    title: str
    description: str = ""
    acceptance: list[str] = Field(default_factory=list[str])
    source_ref: list[str] = Field(default_factory=list[str])
    stories: list[UserStory] = Field(default_factory=list[UserStory])


class ModuleDraft(BaseModel):
    """module_writer output for one module of the plan."""

    module_id: str
    epics: list[Epic] = Field(default_factory=list[Epic])
    ambiguities: list[str] = Field(default_factory=list[str])


class WriterCompletion(BaseModel):
    """Small final output emitted after the writer's tool workflow."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["complete"]


class ConsolidatorCompletion(BaseModel):
    """Small final output emitted after the consolidator's tool workflow."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["complete"]


class Ambiguity(BaseModel):
    """Clarification point compiled at consolidation."""

    question: str
    context: str = ""


class TicketDraft(BaseModel):
    """Consolidator output: merged Epics and prioritized ambiguities."""

    epics: list[Epic] = Field(default_factory=list[Epic])
    ambiguities: list[Ambiguity] = Field(default_factory=list[Ambiguity])


class GenerateResponse(BaseModel):
    """Answer of POST /generate: the whole pipeline in one synchronous call."""

    fingerprint: str
    sections: list[Section]
    modules: list[str]
    failed_modules: list[str]
    warnings: list[str]
    draft: TicketDraft
    run_dir: str = ""  # where the run artifacts were persisted (RUNS_DIR)
