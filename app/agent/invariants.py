"""Deterministic invariants, verified in code outside any LLM.

Architecture section 2: the partition invariant and the per-ticket
source_ref traceability are products of the hierarchical traversal,
checked programmatically. A silent omission by the model is impossible
by construction: these functions turn it into a clean, retryable error.

Both functions are pure: no LLM, no database, no network. They are
exercised by acceptance tests 1 and 6 without any gateway.
"""

from __future__ import annotations

from collections import Counter
from typing import Iterable, Sequence

from app.agent.schemas import (
    Epic,
    ModuleDraft,
    ModulePlanList,
    Section,
    TicketDraft,
    UserStory,
)


class InvariantError(ValueError):
    """Base class for invariant violations, safe to show back to the LLM."""


class PartitionError(InvariantError):
    """The module plan does not exactly cover the table of contents."""

    def __init__(
        self,
        missing: Sequence[str],
        orphans: Sequence[str],
        duplicates: Sequence[str],
    ) -> None:
        self.missing = list(missing)
        self.orphans = list(orphans)
        self.duplicates = list(duplicates)
        parts: list[str] = []
        if self.missing:
            parts.append(f"missing sections: {self.missing}")
        if self.orphans:
            parts.append(f"orphan (unknown) sections: {self.orphans}")
        if self.duplicates:
            parts.append(f"duplicated sections: {self.duplicates}")
        super().__init__(
            "partition invariant violated: the union of the module sections "
            "must be exactly the table of contents; " + "; ".join(parts)
        )


class TraceabilityError(InvariantError):
    """A UserStory cites a source_ref that does not exist in the spec."""

    def __init__(self, story: str, unknown_refs: Sequence[str]) -> None:
        self.story = story
        self.unknown_refs = list(unknown_refs)
        super().__init__(
            f"traceability invariant violated: story {story!r} cites "
            f"source_ref values absent from the spec: {self.unknown_refs}"
        )


def check_partition(plan: ModulePlanList, toc: Iterable[Section]) -> None:
    """Union of the modules' sections must equal the table of contents.

    Exactly-cover semantics: every TOC section covered, no section covered
    twice, no section outside the TOC. Raises PartitionError otherwise.
    """
    toc_ids = [s.section_id for s in toc]
    covered: list[str] = []
    for module in plan.modules:
        covered.extend(module.sections)

    counts = Counter(covered)
    duplicates = sorted(sid for sid, n in counts.items() if n > 1)
    known = set(toc_ids)
    orphans = sorted(sid for sid in counts if sid not in known)
    missing = sorted(sid for sid in toc_ids if sid not in counts)

    if missing or orphans or duplicates:
        raise PartitionError(missing=missing, orphans=orphans, duplicates=duplicates)


def _iter_stories(epics: Iterable[Epic]) -> Iterable[UserStory]:
    for epic in epics:
        yield from epic.stories


def _check_story_traceability(story: UserStory, known: set[str]) -> None:
    unknown = [ref for ref in story.source_ref if ref not in known]
    if unknown:
        raise TraceabilityError(story=story.title, unknown_refs=unknown)


def check_story_traceability(
    story: UserStory, valid_section_ids: Iterable[str]
) -> None:
    """Check one story before adding it to an accumulated draft."""
    _check_story_traceability(story, set(valid_section_ids))


def check_traceability(
    draft: ModuleDraft | TicketDraft, valid_section_ids: Iterable[str]
) -> None:
    """Every UserStory source_ref must reference an existing spec section.

    At module_writer stage the caller passes the module's section ids; at
    consolidation stage the caller passes the full table of contents. An
    empty source_ref is rejected by the schema itself (min_length=1).
    """
    known = set(valid_section_ids)
    for story in _iter_stories(draft.epics):
        _check_story_traceability(story, known)
