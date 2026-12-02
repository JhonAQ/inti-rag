"""Unit tests for the lexifina/peru-law statutory corpus loader."""

from pathlib import Path

import pytest

from backend.services.rag_service import _CITATION_PATTERN
from ingestion.chunker import parse_statute
from ingestion.peru_law_source import (
    build_chunks,
    civil_code_hierarchy,
    iter_provision_files,
    parse_provision_file,
)


def test_parse_standard_provision_with_sumilla_line():
    text = (
        "Indemnización por daño moroso y culposo\n"
        "Artículo 1969.- Aquel que por dolo o culpa causa un daño a otro está obligado "
        "a indemnizarlo.\n"
    )
    sumilla, number, body = parse_provision_file(text)
    assert sumilla == "Indemnización por daño moroso y culposo"
    assert number == "1969"
    assert body.startswith("Aquel que por dolo")


def test_parse_amended_provision_with_inline_sumilla():
    text = (
        "Artículo 3.- Capacidad jurídica\n"
        "Toda persona tiene capacidad jurídica para el goce y ejercicio de sus derechos.\n"
    )
    sumilla, number, body = parse_provision_file(text)
    assert sumilla == "Capacidad jurídica"
    assert number == "3"
    assert body.startswith("Toda persona")


@pytest.mark.parametrize(
    ("marker", "number"),
    [
        ("Artículo 2013. Principio de legitimación", "2013"),
        ("Artículo 659-H - Exención de la garantía de gestión", "659-H"),
    ],
)
def test_parse_alternative_separators(marker, number):
    sumilla, parsed, body = parse_provision_file(f"{marker}\nTexto del artículo.\n")
    assert parsed == number
    assert sumilla and sumilla[0].isupper()
    assert body == "Texto del artículo."


def test_parse_suffixed_article_keeps_suffix():
    _, number, _ = parse_provision_file("Principios\nArtículo 233-A.- En los procesos...\n")
    assert number == "233-A"


def test_parse_rejects_file_without_marker():
    with pytest.raises(ValueError):
        parse_provision_file("Texto sin marcador")


@pytest.mark.parametrize(
    ("number", "preliminary", "expected"),
    [
        (5, True, "Título Preliminar"),
        (1969, False, "Libro VII: Fuentes de las Obligaciones"),
        (233, False, "Libro III: Derecho de Familia"),
        (2122, False, "Título Final"),
    ],
)
def test_civil_code_hierarchy(number, preliminary, expected):
    assert civil_code_hierarchy(number, preliminary) == expected


def test_build_chunks_orders_preliminary_first(tmp_path: Path):
    (tmp_path / "README.md").write_text("# index", encoding="utf-8")
    (tmp_path / "art-0002.md").write_text("Sumilla dos\nArtículo 2.- Texto dos.", encoding="utf-8")
    (tmp_path / "art-0002-a.md").write_text("Sumilla\nArtículo 2-A.- Texto.", encoding="utf-8")
    (tmp_path / "tp-01.md").write_text("Abrogación\nArtículo I.- La ley.", encoding="utf-8")

    names = [p.name for p in iter_provision_files(tmp_path)]
    assert names == ["tp-01.md", "art-0002.md", "art-0002-a.md"]

    chunks = build_chunks(tmp_path)
    assert [c.article_number_raw for c in chunks] == ["I", "2", "2-A"]
    assert chunks[1].statutory_hierarchy == "Libro I: Derecho de las Personas > Sumilla dos"
    assert chunks[1].metadata["sumilla"] == "Sumilla dos"
    assert chunks[1].metadata["is_synthetic_template"] is False


def test_chunker_recognizes_hyphen_suffixed_articles():
    chunks = parse_statute("Artículo 233-A.- En los procesos en materia de familia.")
    assert chunks[0].article_number_raw == "233-A"
    assert chunks[0].article_number == 233


def test_citation_pattern_captures_hyphen_suffix():
    match = _CITATION_PATTERN.search("Rigen esos principios [Código Civil, Art. 233-A].")
    assert match and match.group(1) == "233-A"
