"""Sections parsing: deterministic, no docling-serve, no LLM.

Covers the ingestion contract the planner and the invariants rely on:
level filtering, sub-heading attachment, stable section_id, path
construction.
"""

from __future__ import annotations

from app.config import settings
from app.ingest.sections import parse_sections, section_id_for

FP = "f" * 64

SPEC_MD = """# Titre du document

Introduction hors sections.

## Chapitre 1 - Authentification

Texte du chapitre 1.

### 1.1 Connexion

Texte de la connexion.

#### 1.1.1 Detail interne

Texte du detail (attache a 1.1).

### 1.2 Sessions

Texte des sessions.

## Chapitre 2 - Commandes

Texte du chapitre 2.

# Fin (niveau 1, pas une section)
"""


def test_sections_levels_and_count() -> None:
    sections = parse_sections(SPEC_MD, FP)
    # 2 chapters + 3 subsections; level 1 and level 4 are never sections
    assert [s.heading for s in sections] == [
        "Chapitre 1 - Authentification",
        "1.1 Connexion",
        "1.2 Sessions",
        "Chapitre 2 - Commandes",
    ]
    assert all(2 <= s.level <= 3 for s in sections)
    assert [s.ordinal for s in sections] == [0, 1, 2, 3]


def test_section_paths() -> None:
    sections = parse_sections(SPEC_MD, FP)
    by_heading = {s.heading: s for s in sections}
    assert by_heading["Chapitre 1 - Authentification"].path == [
        "Chapitre 1 - Authentification"
    ]
    assert by_heading["1.1 Connexion"].path == [
        "Chapitre 1 - Authentification",
        "1.1 Connexion",
    ]


def test_deeper_subheadings_attached() -> None:
    sections = parse_sections(SPEC_MD, FP)
    connexion = next(s for s in sections if s.heading == "1.1 Connexion")
    # 1.1.1 (level 4) ends up inside 1.1's content, not as a section
    assert "1.1.1 Detail interne" in connexion.markdown
    # a level-2 section stops at its first section-level subsection: 1.1 and
    # 1.2 are their own sections, their text is not sent twice to the agents
    chapitre = next(s for s in sections if s.heading == "Chapitre 1 - Authentification")
    assert "Texte du chapitre 1." in chapitre.markdown
    assert "1.1 Connexion" not in chapitre.markdown
    assert "1.2 Sessions" not in chapitre.markdown
    assert "Chapitre 2" not in chapitre.markdown


CHAPTER_ONLY_MD = """# Titre

## Chapitre 1

### 1.1 Detail

Texte du detail.

## Chapitre 2

Texte du chapitre 2.
"""


def test_heading_without_body_is_not_a_section() -> None:
    # a chapter that starts directly with its subsections is structure only:
    # no section of its own, but it stays in the heading paths
    sections = parse_sections(CHAPTER_ONLY_MD, FP)
    assert [s.heading for s in sections] == ["1.1 Detail", "Chapitre 2"]
    assert sections[0].path == ["Chapitre 1", "1.1 Detail"]
    assert [s.ordinal for s in sections] == [0, 1]


TITLE_PREAMBLE_MD = """## Titre

Preambule du document.

### Chapitre 1

Texte du chapitre 1.

#### 1.1 Sous-partie

Texte de la sous-partie.
"""


def test_title_level_section_keeps_only_its_preamble() -> None:
    # docling heading shift case (title -> level 2): the title section used
    # to swallow the whole document; it now stops at the first chapter
    sections = parse_sections(TITLE_PREAMBLE_MD, FP)
    assert [s.heading for s in sections] == ["Titre", "Chapitre 1"]
    titre, chapitre = sections
    assert "Preambule du document." in titre.markdown
    assert "Chapitre 1" not in titre.markdown
    # level 4 is outside the section range: attached to its chapter
    assert "1.1 Sous-partie" in chapitre.markdown


def test_section_ids_stable_and_path_dependent() -> None:
    a = parse_sections(SPEC_MD, FP)
    b = parse_sections(SPEC_MD, FP)
    assert [s.section_id for s in a] == [s.section_id for s in b]
    assert len({s.section_id for s in a}) == len(a)
    # different fingerprint -> different ids (re-ingestion of another file)
    other = parse_sections(SPEC_MD, "0" * 64)
    assert other[0].section_id != a[0].section_id
    assert section_id_for(FP, ["A", "B"]) != section_id_for(FP, ["A"])


def test_char_count_matches_markdown() -> None:
    for s in parse_sections(SPEC_MD, FP):
        assert s.char_count == len(s.markdown)


OLD_SPEC_MD = """SPECIFICATION FONCTIONNELLE v1.2

Le systeme doit permettre a l utilisateur de deposer un fichier.

1. L utilisateur se connecte.
2. Il choisit un fichier puis valide.

Le traitement prend au plus une minute. Les erreurs sont affichees.
"""


def test_spec_without_headings_gets_synthetic_blocks() -> None:
    # a Word document converted without Word heading styles: no heading at
    # all, so the pipeline used to reject it ("no sections found")
    sections = parse_sections(OLD_SPEC_MD, FP)
    assert [s.heading for s in sections] == ["Part 1"]
    assert sections[0].path == ["Part 1"]
    assert sections[0].level == 2
    assert "SPECIFICATION FONCTIONNELLE v1.2" in sections[0].markdown
    assert sections[0].char_count == len(sections[0].markdown)


def test_block_sections_cover_every_line_once() -> None:
    # the union of the synthetic blocks is the document: nothing lost, no
    # line counted twice, ids stable across parses
    sections = parse_sections(OLD_SPEC_MD, FP)
    body = [
        line.strip()
        for s in sections
        for line in s.markdown.splitlines()
        if line.strip() and not line.startswith("#")
    ]
    assert body == [line.strip() for line in OLD_SPEC_MD.splitlines() if line.strip()]
    again = parse_sections(OLD_SPEC_MD, FP)
    assert [s.section_id for s in sections] == [s.section_id for s in again]
    assert len({s.section_id for s in sections}) == len(sections)
    assert [s.ordinal for s in sections] == list(range(len(sections)))


def test_long_spec_without_headings_is_cut_into_bounded_blocks() -> None:
    sentences = [
        f"Exigence numero {i} du cahier des charges fonctionnel." for i in range(1, 401)
    ]
    sections = parse_sections(" ".join(sentences), FP)
    assert len(sections) > 1
    assert [s.heading for s in sections] == [
        f"Part {i}" for i in range(1, len(sections) + 1)
    ]
    for s in sections:
        assert s.char_count <= settings.ingest_block_max_chars + 64
    joined = " ".join(" ".join(s.markdown.split()) for s in sections)
    for sentence in sentences:
        assert joined.count(sentence) == 1


def test_out_of_range_headings_use_the_full_level_range() -> None:
    # an outline that is entirely Heading 4: docling does not preserve Word
    # levels one-to-one, so the configured 2-3 range finds nothing
    md = "#### Premier point\n\nTexte un.\n\n#### Second point\n\nTexte deux.\n"
    sections = parse_sections(md, FP)
    assert [s.heading for s in sections] == ["Premier point", "Second point"]
    assert [s.level for s in sections] == [4, 4]
    assert "Texte deux." in sections[1].markdown


def test_empty_document_yields_no_sections() -> None:
    # still an error upstream: there is nothing to plan
    assert parse_sections("   \n\n \n", FP) == []
