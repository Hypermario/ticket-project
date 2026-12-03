"""Build examples/ticket-generator-spec.docx from the markdown source.

Uses python-docx through uv, without touching the project environment:

    uv run --no-project --with python-docx examples/build_docx.py \
        examples/ticket-generator-spec.md examples/ticket-generator-spec.docx

Markdown conventions of the source: '# ' -> Title, '## ' -> Heading 1,
'### ' -> Heading 2, '#### ' -> Heading 3, '- ' -> bullet, '1. ' -> numbered,
anything else -> paragraph (consecutive lines joined). Inline `code` spans
are rendered in a monospace run.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

from docx import Document
from docx.text.paragraph import Paragraph

CODE_RE = re.compile(r"`([^`]+)`")
NUMBERED_RE = re.compile(r"\d+\. (.*)")


def add_text(paragraph: Paragraph, text: str) -> None:
    """Append text to a python-docx paragraph; `code` spans in monospace."""
    pos = 0
    for m in CODE_RE.finditer(text):
        if m.start() > pos:
            paragraph.add_run(text[pos:m.start()])
        run = paragraph.add_run(m.group(1))
        run.font.name = "Consolas"
        pos = m.end()
    if pos < len(text):
        paragraph.add_run(text[pos:])


def convert(markdown: str) -> Document:
    doc = Document()
    buf: list[str] = []

    def flush() -> None:
        if buf:
            add_text(doc.add_paragraph(), " ".join(buf))
            buf.clear()

    for raw in markdown.splitlines():
        line = raw.rstrip()
        if not line.strip():
            flush()
        elif line.startswith("#### "):
            flush(); add_text(doc.add_heading(level=3), line[5:])
        elif line.startswith("### "):
            flush(); add_text(doc.add_heading(level=2), line[4:])
        elif line.startswith("## "):
            flush(); add_text(doc.add_heading(level=1), line[3:])
        elif line.startswith("# "):
            flush(); add_text(doc.add_paragraph(style="Title"), line[2:])
        elif line.startswith("- "):
            flush(); add_text(doc.add_paragraph(style="List Bullet"), line[2:])
        elif (m := NUMBERED_RE.match(line)):
            flush(); add_text(doc.add_paragraph(style="List Number"), m.group(1))
        else:
            buf.append(line.strip())
    flush()

    title = "Ticket Generator - Functional Specification (MVP)"
    doc.core_properties.title = title
    doc.core_properties.author = "Ticket Generator project"
    return doc


def build(src: Path, dst: Path) -> None:
    doc = convert(src.read_text(encoding="utf-8"))
    doc.save(dst)
    print(f"wrote {dst} ({dst.stat().st_size} bytes)")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit("usage: build_docx.py <source.md> <output.docx>")
    build(Path(sys.argv[1]), Path(sys.argv[2]))
