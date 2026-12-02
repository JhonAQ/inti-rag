"""Unit tests for query expansion fusion (HU-01) and unverified citation marking (HU-02)."""

from backend.services.rag_service import (
    UNVERIFIED_CITATION_MARKER,
    RagService,
    _annotate_unverified_citations,
    _extract_verified_citations,
    _fuse_rankings,
)


def _chunk(chunk_id: str, raw: str, sim: float = 0.6, score: float = 0.03) -> dict:
    return {
        "chunk_id": chunk_id,
        "article_number_raw": raw,
        "article_number": int("".join(ch for ch in raw if ch.isdigit()) or 0),
        "semantic_similarity": sim,
        "combined_score": score,
    }


def test_fuse_rankings_promotes_chunks_found_by_both_queries():
    original = [_chunk("a", "1985"), _chunk("b", "2001", sim=0.4)]
    expanded = [_chunk("b", "2001", sim=0.7, score=0.05), _chunk("c", "1969")]

    fused = _fuse_rankings([original, expanded], limit=3)

    assert [c["chunk_id"] for c in fused] == ["b", "a", "c"]
    assert fused[0]["semantic_similarity"] == 0.7
    assert fused[0]["combined_score"] == 0.05


def test_fuse_rankings_respects_limit():
    ranking = [_chunk(str(i), str(i)) for i in range(10)]
    assert len(_fuse_rankings([ranking], limit=4)) == 4


def test_annotate_replaces_citations_absent_from_retrieved_chunks():
    candidates = [_chunk("x", "1969")]
    answer = (
        "Debe indemnizar [Código Civil, Art. 1969]. "
        "Además el plazo es de dos años [Código Civil, Art. 2001]."
    )

    annotated = _annotate_unverified_citations(answer, candidates)

    assert "[Código Civil, Art. 1969]" in annotated
    assert "Art. 2001" not in annotated
    assert annotated.endswith(f"{UNVERIFIED_CITATION_MARKER}.")
    assert [c["chunk_id"] for c in _extract_verified_citations(annotated, candidates)] == ["x"]


def test_annotate_keeps_suffixed_citations_when_retrieved():
    candidates = [_chunk("f", "233-A")]
    answer = "Rigen la oralidad y la inmediación [Código Civil, Art. 233-A]."
    assert _annotate_unverified_citations(answer, candidates) == answer


def test_expand_safely_tolerates_failures_and_absence():
    assert RagService(expand_fn=None)._expand_safely("consulta") == ""

    def broken(_query: str) -> str:
        raise RuntimeError("upstream down")

    assert RagService(expand_fn=broken)._expand_safely("consulta") == ""
    assert RagService(expand_fn=lambda q: " plazo, prescripción ")._expand_safely("x") == (
        "plazo, prescripción"
    )


def test_build_prompts_includes_conversation_history():
    from backend.services.rag_service import _build_prompts

    chunk = {
        "article_number_raw": "1969",
        "statutory_hierarchy": "Libro VII",
        "official_spij_url": "https://spij.minjus.gob.pe",
        "raw_content": "Aquel que por dolo o culpa causa un daño...",
        "statute_code": "CODIGO_CIVIL_1984",
    }
    _, user_prompt = _build_prompts(
        "¿Y si fue sin culpa?", [chunk], [("¿Quién indemniza un daño?", "El autor.")]
    )
    assert user_prompt.startswith("<conversation_history>")
    assert "<question>¿Quién indemniza un daño?</question>" in user_prompt
    assert 'statute="Código Civil"' in user_prompt


def test_load_history_returns_last_turns_and_tolerates_errors():
    from types import SimpleNamespace

    logs = [SimpleNamespace(user_query=f"q{i}", assistant_response=f"a{i}") for i in range(5)]

    class Sessions:
        def get_session(self, user, session_id):
            if session_id == "broken":
                raise RuntimeError("down")
            return SimpleNamespace(logs=logs)

    svc = RagService(sessions=Sessions())
    assert svc._load_history(None, None) == []
    assert svc._load_history(None, "broken") == []
    assert svc._load_history(None, "s1") == [("q2", "a2"), ("q3", "a3"), ("q4", "a4")]
