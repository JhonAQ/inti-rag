# Legal Ingestion and Hierarchical Chunking Module

> **Subsystem:** Statutory Ingestion and Vectorization Pipeline  
> **User Story:** `HU-03` (Automated Statutory Ingestion from SPIJ)  
> **Architecture Decision:** [`../architecture/decisions.md#adr-002`](../architecture/decisions.md#adr-002-hierarchical-chunking-pipeline-for-peruvian-codified-norms)

---

## 1. Purpose and Scope

The legal ingestion module extracts, sanitizes, structures, and vectorizes the Peruvian Civil Code (and subsequent binding jurisprudence) directly from the official portal of the Sistema Peruano de Información Jurídica (SPIJ).

Its design resolves two critical legal domain challenges:
1. **Loss of Statutory Context:** Generic character-count splitters fragment paragraphs arbitrarily, separating articles from their parent Chapter, Title, or Book.
2. **Server Access Controls:** The SPIJ portal lacks a public REST API and enforces strict rate limits against traffic bursts, requiring adaptive rate limiting with pauses.

---

## 2. Ingestion Pipeline Flow

```mermaid
flowchart TD
    Trigger(["Pipeline Trigger\n(CLI or Scheduled Task)"]) --> FetchRaw["Async HTTP Download (httpx)\nwith institutional User-Agent"]
    FetchRaw --> CheckStatus{"200 OK Response?"}

    CheckStatus -->|Error 429 / 503| Backoff["Exponential Backoff\n(1.5s * 2^attempt)"]
    Backoff --> FetchRaw
    CheckStatus -->|Success| CleanHTML["HTML Sanitization / UTF-8 Normalization\n(Strip scripts, styles, and boilerplate)"]

    CleanHTML --> ParseHierarchy["Syntactic Hierarchical Parser\nDetects: Book > Title > Chapter"]
    ParseHierarchy --> ExtractArticles["Atomic Article Extraction\nRegex: ^Artículo [0-9]+[.-]"]
    
    ExtractArticles --> AssembleChunk["Assemble Chunk Metadata\n(hierarchy, article_number, official_url)"]
    AssembleChunk --> Embeddings["Generate 1536d Embeddings\n(OpenAI text-embedding-3-small)"]

    Embeddings --> UpsertDB[("Idempotent Upsert into Supabase\nON CONFLICT (statute_code, article_number) DO UPDATE")]
    UpsertDB --> VerifyCount{"Total count matches\nofficial article count?"}

    VerifyCount -->|Discrepancy| AlertLog["Ingestion Log Alert"]
    VerifyCount -->|Consistent| Finish(["Ingestion Completed Successfully"])
```

---

## 3. Hierarchical Chunking Algorithm

The parser avoids fixed token chunking, slicing text strictly along canonical statutory boundaries:

```text
[CÓDIGO CIVIL DE 1984]
 └── LIBRO VII: Fuentes de las Obligaciones
      └── SECCIÓN SEGUNDA: Contratos Nominados
           └── TÍTULO I: Compraventa
                └── CAPÍTULO PRIMERO: Disposiciones Generales
                     └── ARTÍCULO 1529: Definición del contrato de compraventa
```

### Statutory Chunk Schema (JSON Payload)
```json
{
  "statute_code": "CODIGO_CIVIL_1984",
  "statutory_hierarchy": "Libro VII: Fuentes de las Obligaciones > Sección Segunda: Contratos Nominados > Título I: Compraventa > Capítulo Primero",
  "article_number": 1529,
  "raw_content": "Por la compraventa el vendedor se obliga a transferir la propiedad de un bien al comprador y este a pagar su precio en dinero.",
  "official_spij_url": "https://spij.minjus.gob.pe/spij-ext-web/#/detallenorma/H682695",
  "metadata": {
    "total_words": 26,
    "has_modifications": false,
    "last_amendment": null
  }
}
```

### Composite Text for Embedding and Retrieval
To ensure the embedding vector captures complete semantic context, the string vectorized by `text-embedding-3-small` prepends the statutory hierarchy to the article body:

```text
Norm: Código Civil de 1984
Hierarchy: Libro VII: Fuentes de las Obligaciones > Título I: Compraventa
Article 1529: Por la compraventa el vendedor se obliga a transferir la propiedad de un bien al comprador y este a pagar su precio en dinero.
```

### 3.1. Handling Long and Multi-Clause Articles (The "Mega-Article" Safeguard)
While the vast majority of Civil Code articles contain under 150 words, certain complex articles (e.g., procedural grounds, corporate transitions, or lists of multiple *incisos*) exceed 600 words. Attempting to compress long statutory articles into a single 1536-dimensional vector causes **semantic dilution**, impairing cosine similarity retrieval:
1. **Length Threshold:** Articles exceeding $500\text{ words}$ ($\approx 700\text{ tokens}$) are partitioned into structural sub-chunks divided by *inciso* or numeral.
2. **Context Retention:** Each sub-chunk preserves the complete parent statutory hierarchy and the article introductory clause, ensuring statutory interpretation is never detached from its legislative root.
3. **Citation Uniformity:** Both the primary article chunk and its sub-chunks maintain the same canonical citation URL and `article_number`, ensuring uniform presentation in the UI.

---

## 4. Scraping Strategy and Rate-Limit Safeguards

### 4.1. Two-Stage Decoupled Ingestion Architecture
To prevent network instability or SPIJ government portal maintenance from blocking development and parsing, ingestion is decoupled into two discrete phases:
1. **Raw Snapshot Staging:** The scraper downloads raw statutory payloads into local immutable JSON/HTML snapshot archives (`data/raw/spij_cc_YYYYMMDD.json`).
2. **Deterministic Processing:** The cleaning, hierarchical parsing, embedding, and database upsert operations execute entirely against the local snapshot archive.

### 4.2. Network Resilience and Backoff
- **Networking Library:** Asynchronous `httpx` with explicit 30-second timeouts.
- **Mandatory Request Delay:** Minimum 1.5-second sleep interval between sequential HTTP calls.
- **Exponential Backoff:** When receiving HTTP status codes 429 (Too Many Requests) or 503, the pipeline applies exponential backoff:
  $$\text{Delay} = 1.5 \times 2^{\text{attempt}} + \text{random jitter}$$
- **Retry Threshold:** Maximum 3 retry attempts before aborting execution and recording the incident in the audit log.
- **Idempotency Guarantee:** The unique constraint `(statute_code, article_number)` in the `legal_chunks` table guarantees that re-running the ingestion pipeline updates existing records without duplicating vectors or corrupting the HNSW index.

---

## 5. Production Corpus Source: lexifina/peru-law Register

The SPIJ portal (`spij.minjus.gob.pe`) serves an Angular application rather than statutory text and is frequently unreachable outside the Ministry network. The bundled mirror fixture only contains 22 real articles; the remaining entries are synthetic placeholders flagged with `is_synthetic_template`.

The production corpus is therefore loaded from the [lexifina/peru-law](https://github.com/lexifina/peru-law) register, which republishes the official consolidated text of the Congreso de la República (public domain under Decreto Legislativo 822, article 9) as one Markdown file per provision.

| Aspect | Behavior |
| :--- | :--- |
| Module | `ingestion/peru_law_source.py` |
| Coverage | 2,060 provisions in force (Título Preliminar I-X, articles 1-2122 including suffixed articles such as 233-A); repealed articles are absent |
| Hierarchy | Book-level path plus the article sumilla (e.g. `Libro V: Derechos Reales > Prescripción adquisitiva de dominio`), indexed by `tsv_content` |
| Embeddings | OpenRouter `text-embedding-3-small`, strict mode without deterministic fallback, cached by content hash in `data/processed/` |
| Upsert | Merge on `(statute_code, article_number_raw, sub_chunk_index)` without sending `id`, preserving existing `citation_refs` |
| Pruning | Rows of the statute absent from the new corpus (synthetic placeholders, repealed articles) are deleted unless `--no-prune` is passed |

```bash
python -m ingestion.peru_law_source --repo data/raw/peru-law --remote
```

The register is cloned automatically into `--repo` when absent.
