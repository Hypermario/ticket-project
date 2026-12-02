"""Markdown -> sections, the table of contents for the pipeline.

Sections are headings between the configured levels (2 and 3 by default:
level 1 is the document title). A level-L section extends to the next
heading of level <= L; deeper sub-headings are attached to it.

section_id = sha256(file fingerprint + "/" + heading path), truncated to
12 characters: stable from one parse to the next, so re-parsing the same
file reproduces the same ids.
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


def parse_sections(markdown: str, fingerprint: str) -> list[Section]:
    """Splits the converted markdown into stable, content-carrying sections."""
    lines = markdown.splitlines()
    events = _heading_events(lines)
    min_level = settings.ingest_section_min_level
    max_level = settings.ingest_section_max_level

    sections: list[Section] = []
    path_stack: list[tuple[int, str]] = []
    for idx, (start, level, title) in enumerate(events):
        if not (min_level <= level <= max_level):
            continue
        path_stack = [(l, t) for (l, t) in path_stack if l < level]
        path_stack.append((level, title))

        end = len(lines)
        for j in range(idx + 1, len(events)):
            if events[j][1] <= level:
                end = events[j][0]
                break
        content = "\n".join(lines[start:end]).rstrip() + "\n"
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
