"""System prompts and prompt builders for the three agents.

Kept deliberately short: the structural guarantees (exhaustive coverage,
traceability) are enforced by code invariants, not by prompt prose.
"""

from __future__ import annotations

from app.agent.schemas import Module, Section

PLANNER_SYSTEM = """You decompose a functional specification into coherent \
modules that will each become a set of Jira tickets.
Rules:
- Every section of the table of contents must be covered, exactly once, \
through its section_id.
- No section may appear in two modules.
- Each module is a coherent functional area; keep related sections together.
- Order modules by dependency: what others rely on comes first.
- Write in the language of the specification."""

WRITER_SYSTEM = """You write Jira Epics and User Stories from spec sections.
Rules:
- Only use the sections provided; never invent requirements beyond them.
- Every UserStory must cite at least one source_ref, an id from the provided \
sections.
- Acceptance criteria in Given/When/Then form.
- Titles short and actionable, descriptions self-contained.
- Write in the language of the specification."""

CONSOLIDATOR_SYSTEM = """You merge module drafts into one consolidated \
ticket set.
Rules:
- Merge redundant Epics; keep the most precise title and description; union \
their acceptance criteria and source_ref values.
- Attach stories to the surviving Epic; drop duplicates.
- Keep every source_ref: the merged draft must remain traceable to the spec.
- Where you had to choose between contradictory inputs, record it as an \
ambiguity instead of silently deciding.
- Write in the language of the specification."""


def toc_prompt(sections: list[Section]) -> str:
    """Table of contents only, never the full text: the planner is a
    decomposer, not a reader."""
    lines = [
        "Decompose this specification into modules.",
        "Cover every section exactly once.",
        "",
        "Table of contents (section_id, heading, path):",
    ]
    for s in sections:
        lines.append(f"- {s.section_id} | {s.heading} | {' > '.join(s.path)}")
    return "\n".join(lines)


def partition_retry_prompt(sections: list[Section], error: str) -> str:
    return (
        f"Your plan violates the partition invariant: {error}\n"
        "Provide a corrected plan. The table of contents, for reference:\n"
        + "\n".join(f"- {s.section_id} | {s.heading}" for s in sections)
    )


def writer_prompt(module: Module, sections: list[Section]) -> str:
    lines = [
        f"Write the Epics and User Stories for module {module.module_id!r} "
        f"({module.title}).",
        f"Module description: {module.description or '(none)'}",
        "",
        "Sections of this module, full content:",
    ]
    for s in sections:
        lines.append(f"### section_id: {s.section_id}")
        lines.append(s.markdown.rstrip())
        lines.append("")
    return "\n".join(lines)


def traceability_retry_prompt(valid_ids: list[str], error: str) -> str:
    return (
        f"Your draft violates the traceability invariant: {error}\n"
        "Provide a corrected draft; source_ref values must come from: "
        + ", ".join(valid_ids)
    )


def consolidator_prompt(drafts_json: list[str]) -> str:
    return (
        "Merge the following module drafts into one consolidated ticket set.\n"
        "Module drafts as JSON:\n\n" + "\n\n".join(drafts_json)
    )


def consolidate_retry_prompt(error: str) -> str:
    return (
        f"The merged draft violates the traceability invariant: {error}\n"
        "Provide a corrected consolidated draft."
    )
