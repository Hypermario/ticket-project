"""Acceptance test 6 (technical reference section 13):

Traceability: every UserStory in the draft has a source_ref existing in
the spec, checked in code outside the LLM.

Pure check, no LLM, no database, no gateway.
"""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.agent.invariants import TraceabilityError, check_traceability
from app.agent.schemas import Epic, ModuleDraft, Section, UserStory
from tests.conftest import AUTH_SECTIONS, ORDER_SECTIONS


def story(title: str, source_ref: list[str]) -> UserStory:
    return UserStory(
        title=title,
        description="As a user I want it",
        acceptance=["Given a state", "When an action", "Then a result"],
        source_ref=source_ref,
    )


def auth_draft(refs: list[str]) -> ModuleDraft:
    return ModuleDraft(
        module_id="m-auth",
        epics=[
            Epic(
                epic_ref="epic-auth",
                title="Authentication",
                source_ref=AUTH_SECTIONS[:1],
                stories=[story("Log in", refs)],
            )
        ],
    )


def test_acceptance_6_story_refs_in_module_pass() -> None:
    """Module stage: refs valid against the module's section ids."""
    check_traceability(auth_draft(AUTH_SECTIONS[:2]), AUTH_SECTIONS)


def test_acceptance_6_unknown_ref_fails() -> None:
    with pytest.raises(TraceabilityError) as exc_info:
        check_traceability(auth_draft(["s-auth-01", "s-unknown"]), AUTH_SECTIONS)
    assert exc_info.value.unknown_refs == ["s-unknown"]
    assert "Log in" in str(exc_info.value)


def test_acceptance_6_ref_outside_module_fails() -> None:
    """Isolation: a module_writer run must only cite its own sections."""
    with pytest.raises(TraceabilityError):
        check_traceability(auth_draft([ORDER_SECTIONS[0]]), AUTH_SECTIONS)


def test_acceptance_6_final_draft_checked_against_full_toc(toc: list[Section]) -> None:
    """Consolidation stage: the same check runs against the whole TOC."""
    from app.agent.schemas import TicketDraft

    merged = TicketDraft(epics=auth_draft(AUTH_SECTIONS).epics)
    check_traceability(merged, [s.section_id for s in toc])


def test_empty_source_ref_rejected_by_schema() -> None:
    """The schema itself makes an untraceable story invalid."""
    with pytest.raises(ValidationError):
        story("No source", [])
