"""Statutory corpus loader backed by the lexifina/peru-law git register.

The official SPIJ portal (spij.minjus.gob.pe) is frequently unreachable from
outside the Ministry network and serves a JavaScript application instead of
statutory text. The lexifina/peru-law repository republishes the official
consolidated text from the Congreso de la Republica (public domain under
Decreto Legislativo 822, article 9) as one Markdown file per provision:

    <sumilla line>
    Articulo 1969.- <body paragraph>
    <further paragraphs>

This module converts that register into ``LegalChunk`` instances, generates
embeddings strictly (no silent fallback vectors) and upserts them into the
Supabase ``legal_chunks`` table, removing stale rows such as the synthetic
mirror placeholders.

Usage:
    python -m ingestion.peru_law_source --repo ../_sources/peru-law --remote
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Tuple

import httpx

from backend.core.config import settings
from ingestion.chunker import (
    MEGA_ARTICLE_WORD_THRESHOLD,
    SPIJ_BASE_URL,
    LegalChunk,
    _extract_article_number,
    _extract_intro_clause,
    build_composite_text,
    split_mega_article,
)

logger = logging.getLogger("inti.ingestion.peru_law_source")

PERU_LAW_REPO_URL = "https://github.com/lexifina/peru-law.git"
STATUTE_CODE = "CODIGO_CIVIL_1984"
NORM_NAME = "Codigo Civil de 1984"
CIVIL_CODE_DIR = "codigo-civil"

EMBEDDINGS_CACHE_FILE = Path("data/processed/peru_law_embeddings_cache.json")

_RE_ARTICLE_LINE = re.compile(
    r"^#*\s*Art[ií]culo\s+(\d+|[IVXLCDM]+)\s*°?\s*(-\s*[A-ZÑ])?\s*(\.\-|\.|-|:|$)\s*(.*)$"
)

# Book boundaries of the Peruvian Civil Code (Decreto Legislativo 295), by article number.
CIVIL_CODE_BOOKS: Tuple[Tuple[int, int, str], ...] = (
    (1, 139, "Libro I: Derecho de las Personas"),
    (140, 232, "Libro II: Acto Jurídico"),
    (233, 659, "Libro III: Derecho de Familia"),
    (660, 880, "Libro IV: Derecho de Sucesiones"),
    (881, 1131, "Libro V: Derechos Reales"),
    (1132, 1350, "Libro VI: Las Obligaciones"),
    (1351, 1988, "Libro VII: Fuentes de las Obligaciones"),
    (1989, 2007, "Libro VIII: Prescripción y Caducidad"),
    (2008, 2045, "Libro IX: Registros Públicos"),
    (2046, 2111, "Libro X: Derecho Internacional Privado"),
    (2112, 2122, "Título Final"),
)
PRELIMINARY_TITLE = "Título Preliminar"


@dataclass(frozen=True)
class StatuteSpec:
    """Register folder and database identity of one statute."""

    directory: str
    code: str
    norm_name: str
    official_name: str
    promulgation_date: str
    valid_from: str
    civil_books: bool = False


STATUTES: Dict[str, StatuteSpec] = {
    "civil": StatuteSpec(
        "codigo-civil",
        "CODIGO_CIVIL_1984",
        "Codigo Civil de 1984",
        "Código Civil Peruano de 1984 (Decreto Legislativo Nº 295)",
        "1984-07-24",
        "1984-11-14",
        civil_books=True,
    ),
    "penal": StatuteSpec(
        "codigo-penal",
        "CODIGO_PENAL_1991",
        "Codigo Penal de 1991",
        "Código Penal (Decreto Legislativo Nº 635)",
        "1991-04-03",
        "1991-04-09",
    ),
    "constitucion": StatuteSpec(
        "constitucion",
        "CONSTITUCION_1993",
        "Constitucion Politica del Peru de 1993",
        "Constitución Política del Perú de 1993",
        "1993-12-29",
        "1993-12-31",
    ),
    "procesal-civil": StatuteSpec(
        "codigo-procesal-civil",
        "CODIGO_PROCESAL_CIVIL",
        "Codigo Procesal Civil",
        "Código Procesal Civil (TUO, Resolución Ministerial Nº 010-93-JUS)",
        "1993-04-22",
        "1993-07-28",
    ),
}


def civil_code_hierarchy(article_number: int, is_preliminary: bool) -> str:
    """Return the book-level hierarchy label for a Civil Code article."""
    if is_preliminary:
        return PRELIMINARY_TITLE
    for start, end, label in CIVIL_CODE_BOOKS:
        if start <= article_number <= end:
            return label
    return ""


def ensure_repository(repo_dir: Path) -> Path:
    """Clone the peru-law register shallowly when it is not present locally."""
    if (repo_dir / CIVIL_CODE_DIR).is_dir():
        return repo_dir
    repo_dir.parent.mkdir(parents=True, exist_ok=True)
    logger.info("Cloning %s into %s", PERU_LAW_REPO_URL, repo_dir)
    subprocess.run(
        ["git", "clone", "--depth", "1", PERU_LAW_REPO_URL, str(repo_dir)],
        check=True,
    )
    return repo_dir


def parse_provision_file(text: str) -> Tuple[str, str, str]:
    """Split a provision file into (sumilla, article_number_raw, body).

    Raises:
        ValueError: If no article marker line is found.
    """
    lines = [line.rstrip() for line in text.strip().splitlines()]
    for idx, line in enumerate(lines):
        match = _RE_ARTICLE_LINE.match(line.strip())
        if match:
            sumilla = " ".join(part.strip() for part in lines[:idx] if part.strip())
            rest = [part.strip() for part in lines[idx + 1 :]]
            number_raw = match.group(1) + (match.group(2) or "").replace(" ", "")
            first = match.group(4).strip()
            # Amended provisions carry the sumilla inline: "Articulo 3.- Capacidad juridica".
            looks_like_heading = (
                first and not first.endswith((".", ":", ";")) and len(first.split()) <= 15
            )
            if not sumilla and rest and (match.group(3) != ".-" or looks_like_heading):
                sumilla, first = first, ""
            body_lines = [first] + rest
            body = "\n".join(part for part in body_lines if part)
            return sumilla, number_raw, body
    raise ValueError("Provision file without 'Articulo N.-' marker")


def _sort_key(path: Path) -> Tuple[int, int, str]:
    name = path.stem
    if name.startswith("tp-"):
        return (0, int(name[3:]), "")
    match = re.match(r"art-(\d+)(?:-([a-z]+))?$", name)
    if not match:
        return (2, 0, name)
    return (1, int(match.group(1)), match.group(2) or "")


def iter_provision_files(statute_dir: Path) -> Iterable[Path]:
    """Yield provision files (Titulo Preliminar first, then numeric articles) in order."""
    files = [
        p
        for p in statute_dir.glob("*.md")
        if p.name != "README.md" and (p.name.startswith("art-") or p.name.startswith("tp-"))
    ]
    return sorted(files, key=_sort_key)


def build_chunks(statute_dir: Path, spec: Optional[StatuteSpec] = None) -> List[LegalChunk]:
    """Convert every provision of the register into LegalChunk instances."""
    spec = spec or STATUTES["civil"]
    chunks: List[LegalChunk] = []
    for path in iter_provision_files(statute_dir):
        sumilla, number_raw, body = parse_provision_file(path.read_text(encoding="utf-8"))
        is_preliminary = path.name.startswith("tp-")
        article_number = _extract_article_number(number_raw)
        hierarchy = (
            civil_code_hierarchy(article_number, is_preliminary)
            if spec.civil_books
            else (PRELIMINARY_TITLE if is_preliminary else "")
        )
        # The sumilla joins the hierarchy so the generated tsv_content indexes it lexically.
        if sumilla:
            hierarchy = f"{hierarchy} > {sumilla}" if hierarchy else sumilla
        label = number_raw

        parts = [body]
        if len(body.split()) > MEGA_ARTICLE_WORD_THRESHOLD:
            parts = split_mega_article(body, _extract_intro_clause(body))

        for sub_index, content in enumerate(parts):
            chunks.append(
                LegalChunk(
                    statute_code=spec.code,
                    statutory_hierarchy=hierarchy,
                    article_number=article_number,
                    article_number_raw=number_raw,
                    raw_content=content,
                    official_spij_url=SPIJ_BASE_URL,
                    composite_text=build_composite_text(spec.norm_name, hierarchy, label, content),
                    sub_chunk_index=sub_index,
                    total_words=len(content.split()),
                    metadata={
                        "sumilla": sumilla,
                        "source": "lexifina/peru-law (Congreso de la Republica)",
                        "source_file": f"{spec.directory}/{path.name}",
                        "is_preliminary_title": is_preliminary,
                        "is_synthetic_template": False,
                    },
                )
            )
    return chunks


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def generate_embeddings_strict(
    texts: List[str],
    batch_size: int = 100,
    cache_file: Path = EMBEDDINGS_CACHE_FILE,
) -> List[List[float]]:
    """Generate embeddings via OpenRouter, failing loudly instead of using fallbacks.

    Embeddings are cached by content hash so interrupted runs resume safely.
    """
    api_key = settings.OPENROUTER_API_KEY
    if not api_key or "dummy" in api_key.lower():
        raise RuntimeError("OPENROUTER_API_KEY real es obligatoria para generar embeddings.")

    model = settings.EMBEDDING_MODEL
    if "/" not in model:
        model = f"openai/{model}"

    cache: Dict[str, List[float]] = {}
    if cache_file.is_file():
        cache = json.loads(cache_file.read_text(encoding="utf-8"))

    pending = [t for t in dict.fromkeys(texts) if _text_hash(t) not in cache]
    logger.info("Embeddings: %d cached, %d pending", len(texts) - len(pending), len(pending))

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    with httpx.Client(timeout=90.0) as client:
        for start in range(0, len(pending), batch_size):
            batch = pending[start : start + batch_size]
            for attempt in range(1, 6):
                try:
                    resp = client.post(
                        "https://openrouter.ai/api/v1/embeddings",
                        headers=headers,
                        json={"model": model, "input": batch},
                    )
                    resp.raise_for_status()
                    data = sorted(resp.json()["data"], key=lambda item: item["index"])
                    if len(data) != len(batch):
                        raise ValueError(f"expected {len(batch)} embeddings, got {len(data)}")
                    for text, item in zip(batch, data):
                        vector = item["embedding"]
                        if len(vector) != settings.EMBEDDING_DIMENSION:
                            raise ValueError(f"unexpected embedding dimension {len(vector)}")
                        cache[_text_hash(text)] = vector
                    break
                except (httpx.HTTPError, KeyError, ValueError) as exc:
                    if attempt == 5:
                        raise RuntimeError(f"Embedding batch failed after retries: {exc}") from exc
                    logger.warning("Embedding attempt %d failed: %s", attempt, exc)
                    time.sleep(2.0 * attempt)

            cache_file.parent.mkdir(parents=True, exist_ok=True)
            cache_file.write_text(json.dumps(cache), encoding="utf-8")
            logger.info(
                "Embeddings progress: %d / %d", min(start + batch_size, len(pending)), len(pending)
            )

    return [cache[_text_hash(t)] for t in texts]


class SupabaseCorpusWriter:
    """Upserts chunks into Supabase and prunes rows absent from the new corpus."""

    def __init__(self, base_url: Optional[str] = None, service_key: Optional[str] = None):
        self.base_url = (base_url or settings.SUPABASE_URL).rstrip("/")
        key = service_key or settings.SUPABASE_SERVICE_ROLE_KEY
        if "xyzcompany" in self.base_url or "dummy" in key.lower():
            raise RuntimeError("Credenciales reales de Supabase son obligatorias.")
        self.headers = {
            "apikey": key,
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }

    def upsert(self, chunks: List[LegalChunk], embeddings: List[List[float]], batch: int = 25):
        """Merge chunks on (statute_code, article_number_raw, sub_chunk_index).

        The primary key is omitted so existing rows keep their UUID and the
        citation_refs that point to them remain valid.
        """
        url = (
            f"{self.base_url}/rest/v1/legal_chunks"
            "?on_conflict=statute_code,article_number_raw,sub_chunk_index"
        )
        headers = {**self.headers, "Prefer": "resolution=merge-duplicates,return=minimal"}
        records = [
            {
                "statute_code": c.statute_code,
                "statutory_hierarchy": c.statutory_hierarchy,
                "article_number": c.article_number,
                "article_number_raw": c.article_number_raw,
                "raw_content": c.raw_content,
                "official_spij_url": c.official_spij_url,
                "composite_text": c.composite_text,
                "sub_chunk_index": c.sub_chunk_index,
                "total_words": c.total_words,
                "metadata": c.metadata,
                "embedding": e,
            }
            for c, e in zip(chunks, embeddings, strict=True)
        ]
        with httpx.Client(timeout=120.0) as client:
            for start in range(0, len(records), batch):
                resp = client.post(url, headers=headers, json=records[start : start + batch])
                resp.raise_for_status()
                logger.info("Upserted %d / %d", min(start + batch, len(records)), len(records))

    def ensure_statute(self, spec: StatuteSpec) -> None:
        """Register the statute in legal_statutes (required by the legal_chunks foreign key)."""
        with httpx.Client(timeout=30.0) as client:
            resp = client.post(
                f"{self.base_url}/rest/v1/legal_statutes?on_conflict=code",
                headers={**self.headers, "Prefer": "resolution=merge-duplicates,return=minimal"},
                json=[
                    {
                        "code": spec.code,
                        "official_name": spec.official_name,
                        "promulgation_date": spec.promulgation_date,
                        "valid_from": spec.valid_from,
                        "official_source_url": "https://spij.minjus.gob.pe",
                    }
                ],
            )
            resp.raise_for_status()

    def prune_stale(self, chunks: List[LegalChunk], statute_code: str = STATUTE_CODE) -> int:
        """Delete rows of the statute whose key is not part of the freshly loaded corpus."""
        keep = {(c.article_number_raw, c.sub_chunk_index) for c in chunks}
        stale: List[str] = []
        with httpx.Client(timeout=60.0) as client:
            offset = 0
            while True:
                resp = client.get(
                    f"{self.base_url}/rest/v1/legal_chunks",
                    headers={**self.headers, "Range": f"{offset}-{offset + 999}"},
                    params={
                        "select": "id,article_number_raw,sub_chunk_index",
                        "statute_code": f"eq.{statute_code}",
                        "order": "id",
                    },
                )
                resp.raise_for_status()
                rows = resp.json()
                stale.extend(
                    r["id"]
                    for r in rows
                    if (r["article_number_raw"], r["sub_chunk_index"]) not in keep
                )
                if len(rows) < 1000:
                    break
                offset += 1000

            for start in range(0, len(stale), 100):
                ids = ",".join(stale[start : start + 100])
                resp = client.delete(
                    f"{self.base_url}/rest/v1/legal_chunks",
                    headers=self.headers,
                    params={"id": f"in.({ids})"},
                )
                resp.raise_for_status()
        logger.info("Pruned %d stale rows", len(stale))
        return len(stale)


def main() -> None:
    """CLI entrypoint for loading statutes from the peru-law register."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
    parser = argparse.ArgumentParser(description="Load statutes from lexifina/peru-law.")
    parser.add_argument("--repo", type=Path, default=Path("data/raw/peru-law"))
    parser.add_argument(
        "--statute",
        action="append",
        choices=sorted(STATUTES),
        help="Statute to load (repeatable). Defaults to civil.",
    )
    parser.add_argument("--remote", action="store_true", help="Upsert into Supabase.")
    parser.add_argument("--no-prune", action="store_true", help="Keep rows absent from corpus.")
    args = parser.parse_args()

    repo = ensure_repository(args.repo)
    for key in args.statute or ["civil"]:
        spec = STATUTES[key]
        chunks = build_chunks(repo / spec.directory, spec)
        articles = {c.article_number_raw for c in chunks}
        logger.info("%s: %d chunks from %d provisions", spec.code, len(chunks), len(articles))
        if not args.remote:
            continue
        embeddings = generate_embeddings_strict([c.composite_text for c in chunks])
        writer = SupabaseCorpusWriter()
        writer.ensure_statute(spec)
        writer.upsert(chunks, embeddings)
        if not args.no_prune:
            writer.prune_stale(chunks, spec.code)


if __name__ == "__main__":
    main()
