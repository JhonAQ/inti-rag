"""Repository for hybrid legal chunk retrieval against Supabase pgvector RPC."""

from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional

from backend.repositories.supabase_client import SupabaseClient, supabase_client


class LegalChunksRepository(ABC):
    """Abstract interface for statutory chunk retrieval."""

    @abstractmethod
    def search_hybrid(
        self,
        query_text: str,
        query_embedding: List[float],
        match_count: int = 5,
    ) -> List[Dict[str, Any]]:
        """Retrieve ranked statutory chunks combining semantic and lexical scores."""


class SupabaseLegalChunksRepository(LegalChunksRepository):
    """Production retriever delegating hybrid RRF search directly to PostgreSQL RPC."""

    def __init__(self, client: Optional[SupabaseClient] = None) -> None:
        self._client = client or supabase_client

    def search_hybrid(
        self,
        query_text: str,
        query_embedding: List[float],
        match_count: int = 5,
    ) -> List[Dict[str, Any]]:
        rows = self._client.rpc(
            "match_legal_chunks_hybrid",
            {
                "query_text": query_text,
                "query_embedding": query_embedding,
                "match_count": match_count,
                "full_text_weight": 1.0,
                "vector_weight": 1.0,
                "rrf_k": 60,
            },
        )
        normalized: List[Dict[str, Any]] = []
        for row in rows:
            metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            normalized.append(
                {
                    "chunk_id": str(row["id"]),
                    "statute_code": row.get("statute_code", "CODIGO_CIVIL_1984"),
                    "statutory_hierarchy": row.get("statutory_hierarchy", ""),
                    "article_number": int(row.get("article_number", 0)),
                    "article_number_raw": str(
                        row.get("article_number_raw") or row.get("article_number", "")
                    ),
                    "raw_content": row.get("raw_content", ""),
                    "official_spij_url": row.get("official_spij_url") or "",
                    "semantic_similarity": float(row.get("semantic_similarity", 0.0)),
                    "combined_score": float(row.get("combined_score", 0.0)),
                    "is_synthetic_template": bool(metadata.get("is_synthetic_template", False)),
                }
            )
        return normalized

    def get_neighbor_articles(
        self, statute_code: str, article_numbers: List[int]
    ) -> List[Dict[str, Any]]:
        """Fetch primary chunks of the given article numbers within one statute."""
        if not article_numbers:
            return []
        rows = self._client.request(
            "GET",
            "/rest/v1/legal_chunks",
            params={
                "select": "id,statute_code,statutory_hierarchy,article_number,article_number_raw,"
                "raw_content,official_spij_url,metadata",
                "statute_code": f"eq.{statute_code}",
                "article_number": f"in.({','.join(str(n) for n in sorted(set(article_numbers)))})",
                "sub_chunk_index": "eq.0",
            },
        )
        result: List[Dict[str, Any]] = []
        for row in rows or []:
            metadata = row.get("metadata") if isinstance(row.get("metadata"), dict) else {}
            result.append(
                {
                    "chunk_id": str(row["id"]),
                    "statute_code": row.get("statute_code", statute_code),
                    "statutory_hierarchy": row.get("statutory_hierarchy", ""),
                    "article_number": int(row.get("article_number", 0)),
                    "article_number_raw": str(row.get("article_number_raw", "")),
                    "raw_content": row.get("raw_content", ""),
                    "official_spij_url": row.get("official_spij_url") or "",
                    "semantic_similarity": 0.0,
                    "combined_score": 0.0,
                    "is_synthetic_template": bool(metadata.get("is_synthetic_template", False)),
                    "is_neighbor": True,
                }
            )
        return result


_LOCAL_SEED_ARTICLES: List[Dict[str, Any]] = [
    {
        "chunk_id": "22222222-2222-4222-8222-222222221969",
        "statute_code": "CODIGO_CIVIL_1984",
        "statutory_hierarchy": "Libro VII > Seccion Sexta > Responsabilidad Extracontractual",
        "article_number": 1969,
        "article_number_raw": "1969",
        "raw_content": (
            "Articulo 1969.- Aquel que por dolo o culpa causa un dano a otro esta "
            "obligado a indemnizarlo. El descargo por falta de dolo o culpa "
            "corresponde a su autor."
        ),
        "official_spij_url": "https://spij.minjus.gob.pe/spij-ext-web/#/detallenorma/H682684",
        "keywords": {"responsabilidad", "extracontractual", "dolo", "culpa", "dano", "indemnizar"},
    },
    {
        "chunk_id": "22222222-2222-4222-8222-222222220219",
        "statute_code": "CODIGO_CIVIL_1984",
        "statutory_hierarchy": "Libro II > Titulo IX > Nulidad del Acto Juridico",
        "article_number": 219,
        "article_number_raw": "219",
        "raw_content": (
            "Articulo 219.- El acto juridico es nulo: 1. Cuando falta la "
            "manifestacion de voluntad del agente. 3. Cuando su objeto es fisica "
            "o juridicamente imposible o cuando sea indeterminable. 4. Cuando su "
            "fin sea ilicito."
        ),
        "official_spij_url": "https://spij.minjus.gob.pe/spij-ext-web/#/detallenorma/H682684",
        "keywords": {"nulidad", "nulo", "acto", "juridico", "causales", "voluntad", "ilicito"},
    },
    {
        "chunk_id": "22222222-2222-4222-8222-222222221529",
        "statute_code": "CODIGO_CIVIL_1984",
        "statutory_hierarchy": "Libro VII > Seccion Segunda > Titulo I > Compraventa",
        "article_number": 1529,
        "article_number_raw": "1529",
        "raw_content": (
            "Articulo 1529.- Por la compraventa el vendedor se obliga a transferir "
            "la propiedad de un bien al comprador y este a pagar su precio en dinero."
        ),
        "official_spij_url": "https://spij.minjus.gob.pe/spij-ext-web/#/detallenorma/H682684",
        "keywords": {"compraventa", "vendedor", "comprador", "propiedad", "precio", "contrato"},
    },
    {
        "chunk_id": "22222222-2222-4222-8222-222222220140",
        "statute_code": "CODIGO_CIVIL_1984",
        "statutory_hierarchy": "Libro II > Titulo I > Disposiciones Generales",
        "article_number": 140,
        "article_number_raw": "140",
        "raw_content": (
            "Articulo 140.- El acto juridico es la manifestacion de voluntad "
            "destinada a crear, regular, modificar o extinguir relaciones juridicas. "
            "Para su validez se requiere plena capacidad de ejercicio, objeto fisica "
            "y juridicamente posible, fin licito y observancia de forma prescrita."
        ),
        "official_spij_url": "https://spij.minjus.gob.pe/spij-ext-web/#/detallenorma/H682684",
        "keywords": {"acto", "juridico", "validez", "requisitos", "capacidad", "voluntad"},
    },
    {
        "chunk_id": "22222222-2222-4222-8222-222222221361",
        "statute_code": "CODIGO_CIVIL_1984",
        "statutory_hierarchy": "Libro VII > Seccion Primera > Disposiciones Generales",
        "article_number": 1361,
        "article_number_raw": "1361",
        "raw_content": (
            "Articulo 1361.- Los contratos son obligatorios en cuanto se haya "
            "expresado en ellos. Se presume que la declaracion expresada en el "
            "contrato responde a la voluntad comun de las partes."
        ),
        "official_spij_url": "https://spij.minjus.gob.pe/spij-ext-web/#/detallenorma/H682684",
        "keywords": {"contratos", "obligatorios", "buena", "voluntad", "partes"},
    },
    {
        "chunk_id": "22222222-2222-4222-8222-222222220424",
        "statute_code": "CODIGO_PROCESAL_CIVIL",
        "statutory_hierarchy": "Seccion Cuarta > Titulo I > Postulacion del Proceso",
        "article_number": 424,
        "article_number_raw": "424",
        "raw_content": (
            "Articulo 424.- La demanda se presenta por escrito y contendra: la "
            "designacion del Juez, el nombre y domicilio procesal del demandante, "
            "el petitorio claro y concreto, los hechos y la fundamentacion juridica."
        ),
        "official_spij_url": "https://spij.minjus.gob.pe/spij-ext-web/#/detallenorma/H682685",
        "keywords": {"demanda", "procesal", "requisitos", "petitorio", "juez", "escrito"},
    },
]


_SPANISH_STOPWORDS = {
    "para",
    "como",
    "cual",
    "cuales",
    "sobre",
    "segun",
    "entre",
    "esta",
    "este",
    "esto",
    "estan",
    "cuando",
    "donde",
    "quien",
    "todo",
    "toda",
    "todos",
    "todas",
    "otro",
    "otra",
    "algo",
    "nada",
    "solo",
    "mas",
    "pero",
    "porque",
    "aunque",
    "tiene",
    "tienen",
    "establece",
    "obligado",
    "peruano",
    "peruana",
    "codigo",
    "articulo",
}


def _normalize_token(word: str) -> str:
    replacements = str.maketrans("áéíóúñÁÉÍÓÚÑ", "aeiounAEIOUN")
    return word.translate(replacements).lower().strip(".,;:?¿!¡()[]{}\"'")


def _extract_meaningful_tokens(text: str) -> set[str]:
    result = set()
    for raw in text.split():
        tok = _normalize_token(raw)
        if not tok:
            continue
        if tok.isdigit() or (len(tok) >= 4 and tok not in _SPANISH_STOPWORDS):
            result.add(tok)
    return result


class LocalSeedLegalChunksRepository(LegalChunksRepository):
    """Deterministic offline retriever used exclusively when LOCAL_TEST_MODE is active."""

    def __init__(self, articles: Optional[List[Dict[str, Any]]] = None) -> None:
        self._articles = articles or _LOCAL_SEED_ARTICLES

    def search_hybrid(
        self,
        query_text: str,
        query_embedding: List[float],
        match_count: int = 5,
    ) -> List[Dict[str, Any]]:
        tokens = _extract_meaningful_tokens(query_text)
        scored: List[Dict[str, Any]] = []
        for art in self._articles:
            art_num_token = str(art["article_number"]).lower()
            art_tokens = _extract_meaningful_tokens(
                art["raw_content"] + " " + art["statutory_hierarchy"]
            ) | set(art.get("keywords", set()))

            exact_art_hit = art_num_token in tokens
            overlap = len(tokens & art_tokens)
            if exact_art_hit:
                similarity = 0.92
            elif overlap >= 2:
                similarity = min(0.89, 0.72 + 0.04 * overlap)
            elif overlap == 1 and len(tokens) <= 4:
                similarity = 0.78
            else:
                similarity = 0.08 if overlap == 0 else 0.25

            scored.append(
                {
                    "chunk_id": art["chunk_id"],
                    "statute_code": art["statute_code"],
                    "statutory_hierarchy": art["statutory_hierarchy"],
                    "article_number": art["article_number"],
                    "article_number_raw": art["article_number_raw"],
                    "raw_content": art["raw_content"],
                    "official_spij_url": art["official_spij_url"],
                    "semantic_similarity": round(similarity, 4),
                    "combined_score": round(0.032 * similarity, 4),
                    "is_synthetic_template": False,
                }
            )

        scored.sort(key=lambda item: item["semantic_similarity"], reverse=True)
        return scored[:match_count]
