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
    assert match and match.group("art") == "233-A"


# ---------------------------------------------------------------------------
# Network components exercised through httpx.MockTransport
# ---------------------------------------------------------------------------

import json  # noqa: E402

import httpx  # noqa: E402

from ingestion import peru_law_source  # noqa: E402


def _patch_client(monkeypatch, handler):
    real_client = httpx.Client

    def factory(*args, **kwargs):
        kwargs["transport"] = httpx.MockTransport(handler)
        return real_client(*args, **kwargs)

    monkeypatch.setattr(peru_law_source.httpx, "Client", factory)


def _configure_real_keys(monkeypatch):
    s = peru_law_source.settings
    monkeypatch.setattr(s, "OPENROUTER_API_KEY", "sk-or-v1-test")
    monkeypatch.setattr(s, "EMBEDDING_MODEL", "text-embedding-3-small")
    monkeypatch.setattr(s, "EMBEDDING_DIMENSION", 3)


def test_generate_embeddings_strict_uses_cache_and_batches(monkeypatch, tmp_path):
    _configure_real_keys(monkeypatch)
    calls = []

    def handler(request):
        body = json.loads(request.content)
        calls.append(body)
        assert body["model"] == "openai/text-embedding-3-small"
        data = [{"index": i, "embedding": [float(i), 0.0, 1.0]} for i in range(len(body["input"]))]
        return httpx.Response(200, json={"data": data})

    _patch_client(monkeypatch, handler)
    cache = tmp_path / "cache.json"

    first = peru_law_source.generate_embeddings_strict(
        ["a", "b", "a"], batch_size=1, cache_file=cache
    )
    assert len(first) == 3 and first[0] == first[2]
    assert len(calls) == 2

    second = peru_law_source.generate_embeddings_strict(["b", "a"], cache_file=cache)
    assert second == [first[1], first[0]]
    assert len(calls) == 2


def test_generate_embeddings_strict_rejects_dummy_key(monkeypatch, tmp_path):
    monkeypatch.setattr(peru_law_source.settings, "OPENROUTER_API_KEY", "sk-or-dummy")
    with pytest.raises(RuntimeError):
        peru_law_source.generate_embeddings_strict(["a"], cache_file=tmp_path / "c.json")


def test_generate_embeddings_strict_fails_loudly(monkeypatch, tmp_path):
    _configure_real_keys(monkeypatch)
    monkeypatch.setattr(peru_law_source.time, "sleep", lambda _s: None)
    _patch_client(monkeypatch, lambda request: httpx.Response(500, json={}))
    with pytest.raises(RuntimeError, match="Embedding batch failed"):
        peru_law_source.generate_embeddings_strict(["a"], cache_file=tmp_path / "c.json")


def test_generate_embeddings_strict_validates_dimension(monkeypatch, tmp_path):
    _configure_real_keys(monkeypatch)
    monkeypatch.setattr(peru_law_source.time, "sleep", lambda _s: None)
    bad = {"data": [{"index": 0, "embedding": [1.0]}]}
    _patch_client(monkeypatch, lambda request: httpx.Response(200, json=bad))
    with pytest.raises(RuntimeError):
        peru_law_source.generate_embeddings_strict(["a"], cache_file=tmp_path / "c.json")


def test_writer_requires_real_credentials():
    with pytest.raises(RuntimeError):
        peru_law_source.SupabaseCorpusWriter("https://xyzcompany.supabase.co", "key")


def test_writer_upsert_omits_primary_key_and_prunes_stale(monkeypatch, tmp_path):
    (tmp_path / "art-0001.md").write_text("Sumilla\nArtículo 1.- Texto uno.", encoding="utf-8")
    chunks = build_chunks(tmp_path)
    requests = []

    def handler(request):
        requests.append(request)
        if request.method == "POST":
            records = json.loads(request.content)
            assert "id" not in records[0]
            assert (
                request.url.params["on_conflict"]
                == "statute_code,article_number_raw,sub_chunk_index"
            )
            return httpx.Response(201)
        if request.method == "GET":
            rows = [
                {"id": "keep", "article_number_raw": "1", "sub_chunk_index": 0},
                {"id": "stale", "article_number_raw": "2119", "sub_chunk_index": 0},
            ]
            return httpx.Response(200, json=rows)
        assert request.method == "DELETE"
        assert request.url.params["id"] == "in.(stale)"
        return httpx.Response(204)

    _patch_client(monkeypatch, handler)
    writer = peru_law_source.SupabaseCorpusWriter("https://real.supabase.co", "service-key")
    writer.upsert(chunks, [[0.1, 0.2, 0.3]])
    assert writer.prune_stale(chunks) == 1
    assert [r.method for r in requests] == ["POST", "GET", "DELETE"]


def test_ensure_repository_skips_clone_when_present(tmp_path):
    (tmp_path / "codigo-civil").mkdir()
    assert peru_law_source.ensure_repository(tmp_path) == tmp_path


def test_main_dry_run_builds_without_network(monkeypatch, tmp_path):
    statute = tmp_path / "codigo-civil"
    statute.mkdir()
    (statute / "art-0001.md").write_text("Sumilla\nArtículo 1.- Texto.", encoding="utf-8")
    monkeypatch.setattr("sys.argv", ["peru_law_source", "--repo", str(tmp_path)])
    peru_law_source.main()
