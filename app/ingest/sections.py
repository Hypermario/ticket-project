"""Markdown -> sections, the table of contents for the pipeline.

Sections are headings between the configured levels (2 and 3 by default:
level 1 is the document title). A level-L section extends to the next
heading of level <= L, or to the next heading that is itself a section
(a deeper level within the configured range): that heading's content is
its own section and must not be sent twice to the agents. Deeper
sub-headings outside the range are attached to their parent section.

A heading with no body text before its first section-level child (a chapter
that starts directly with its subsections) is structure, not a section: it
stays in the heading paths but gets no section of its own.

Real specifications are not always outline-shaped, so parsing degrades
instead of failing, and the degradation is the default (no flag):

1. headings in the configured range;
2. failing that, headings anywhere between levels 1 and 6: a spec whose
   outline is all Heading 1, or all Heading 4, still has a structure;
3. failing that, synthetic blocks: the markdown is cut into character
   bounded blocks (INGEST_BLOCK_MAX_CHARS) named "Part N". A Word document
   converted without Word heading styles yields no heading at all, and a
   spec without an outline is still a spec: the partition and traceability
   invariants need a total partition of the document, not a real outline.

section_id = sha256(file fingerprint + "/" + heading path), truncated to
12 characters: stable from one parse to the next, so re-parsing the same
file reproduces the same ids, synthetic blocks included.
"""

from __future__ import annotations

import hashlib
import re
from typing import TypeAlias

from app.agent.schemas import Section
from app.config import settings

Line: TypeAlias = str
HeadingEvent: TypeAlias = tuple[int, int, str]  # (line index, level, title)

HEADING_RE = re.compile(r"^(#{1,6})\s+(.*)$")


def _heading_events(lines: list[Line]) -> list[HeadingEvent]:
    events: list[HeadingEvent] = []
    for i, line in enumerate(lines):
        m = HEADING_RE.match(line)
        if m:
            events.append((i, len(m.group(1)), m.group(2).strip()))
    return events


def section_id_for(fingerprint: str, path: list[str]) -> str:
    return hashlib.sha256(("/".join([fingerprint, *path])).encode()).hexdigest()[:12]


def _sections_from_events(
    lines: list[Line],
    events: list[HeadingEvent],
    min_level: int,
    max_level: int,
    fingerprint: str,
) -> list[Section]:
    """Heading-based sections between two levels (the outline path)."""
    sections: list[Section] = []
    path_stack: list[tuple[int, str]] = []

    def is_section_level(level: int) -> bool:
        return min_level <= level <= max_level

    for idx, (start, level, title) in enumerate(events):
        if not is_section_level(level):
            continue
        path_stack = [(l, t) for (l, t) in path_stack if l < level]
        path_stack.append((level, title))

        end = len(lines)
        for j in range(idx + 1, len(events)):
            if events[j][1] <= level or is_section_level(events[j][1]):
                end = events[j][0]
                break
        content = "\n".join(lines[start:end]).rstrip() + "\n"
        # heading only, first section-level child follows immediately:
        # structure, not a section (the path keeps it as a parent)
        if not content.split("\n", 1)[-1].strip():
            continue
        path = [t for (_l, t) in path_stack]
        sections.append(
            Section(
                section_id=section_id_for(fingerprint, path),
                heading=title,
                level=level,
                path=path,
                ordinal=len(sections),
                char_count=len(content),
                markdown=content,
            )
        )
    return sections


def _paragraphs(lines: list[Line]) -> list[str]:
    """Paragraphs of the document: runs of non-blank lines."""
    paragraphs: list[str] = []
    buffer: list[str] = []
    for raw in lines:
        line = raw.rstrip()
        if line.strip():
            buffer.append(line)
        elif buffer:
            paragraphs.append("\n".join(buffer))
            buffer = []
    if buffer:
        paragraphs.append("\n".join(buffer))
    return paragraphs


def _split_oversized(paragraph: str, limit: int) -> list[str]:
    """Cuts a paragraph that alone exceeds the budget, preferring sentence ends."""
    pieces: list[str] = []
    rest = paragraph
    while len(rest) > limit:
        window = rest[:limit]
        cut = window.rfind(". ") + 1  # keep the full stop with its sentence
        if cut <= limit // 2:
            cut = window.rfind(" ")
        if cut <= limit // 2:
            cut = limit
        pieces.append(rest[:cut].strip())
        rest = rest[cut:].lstrip()
    if rest.strip():
        pieces.append(rest.strip())
    return pieces


def _block_sections(lines: list[Line], fingerprint: str, max_chars: int) -> list[Section]:
    """Synthetic sections covering the whole markdown, in reading order.

    Used when the document has no usable heading: the text is packed into
    blocks of at most `max_chars` characters, paragraphs kept whole when
    they fit, and each block is titled "Part N". The union of the blocks is
    the document, so the partition invariant still holds on a spec that has
    no outline at all.
    """
    units: list[str] = []
    for paragraph in _paragraphs(lines):
        units.extend(_split_oversized(paragraph, max_chars))

    blocks: list[str] = []
    current: list[str] = []
    size = 0
    for unit in units:
        if current and size + len(unit) + 2 > max_chars:
            blocks.append("\n\n".join(current))
            current, size = [], 0
        current.append(unit)
        size += len(unit) + 2
    if current:
        blocks.append("\n\n".join(current))

    level = settings.ingest_section_min_level
    sections: list[Section] = []
    for ordinal, body in enumerate(blocks):
        # the synthetic heading is part of the markdown so the agents see a
        # section shaped like every other one
        heading = f"Part {ordinal + 1}"
        path = [heading]
        markdown = f"{'#' * level} {heading}\n\n{body}\n"
        sections.append(
            Section(
                section_id=section_id_for(fingerprint, path),
                heading=heading,
                level=level,
                path=path,
                ordinal=ordinal,
                char_count=len(markdown),
                markdown=markdown,
            )
        )
    return sections


def parse_sections(markdown: str, fingerprint: str) -> list[Section]:
    """Splits the converted markdown into stable, content-carrying sections.

    Degrades from the configured heading levels to any heading level, then
    to synthetic blocks, so a specification without a usable outline is
    still planned, written and checked instead of rejected.
    """
    lines = markdown.splitlines()
    events = _heading_events(lines)

    sections = _sections_from_events(
        lines,
        events,
        settings.ingest_section_min_level,
        settings.ingest_section_max_level,
        fingerprint,
    )
    if sections:
        return sections

    # no outline at the configured levels: use whatever levels exist
    sections = _sections_from_events(lines, events, 1, 6, fingerprint)
    if sections:
        return sections

    return _block_sections(lines, fingerprint, settings.ingest_block_max_chars)
