"""Sections parsing: deterministic, no docling-serve, no LLM.

Covers the ingestion contract the planner and the invariants rely on:
level filtering, sub-heading attachment, stable section_id, path
construction.
"""

from __future__ import annotations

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
    # a level-2 section extends to the next heading of level <= 2:
    # its level-3 subsections are attached to it (skeleton semantics)
    chapitre = next(s for s in sections if s.heading == "Chapitre 1 - Authentification")
    assert "1.1 Connexion" in chapitre.markdown
    assert "1.2 Sessions" in chapitre.markdown
    # and stops at the next chapter
    assert "Chapitre 2" not in chapitre.markdown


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
