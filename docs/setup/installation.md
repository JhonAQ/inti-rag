# Installation Guide and Development Environment

> **System:** Inti - Legal AI Assistant  
> **Minimum Requirements:** Python 3.11+, Git, active Supabase project (PostgreSQL + pgvector), and Groq Cloud API key

---

## 1. System Prerequisites

Before initiating local installation, verify that the following tools are installed in your Linux, macOS, or WSL environment:
- **Python:** Version `3.11` or higher (`python3 --version`).
- **Package Manager:** `pip` (latest) or `poetry`.
- **Git:** Version `2.34+`.
- **Web Browser:** Modern browser supporting ES6 and Server-Sent Events (Chrome, Firefox, Safari, Edge).

---

## 2. Local Installation Steps

### Step 1: Clone the Repository
```bash
git clone https://github.com/jorghee/inti-rag.git
cd inti-rag
```

### Step 2: Create and Activate a Virtual Environment
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Step 3: Install Project Dependencies
```bash
pip install --upgrade pip
pip install -e ".[dev]"
```

*(Alternatively, install runtime-only dependencies via `pip install -r requirements.txt`.)*

---

## 3. Database Initialization

1. Create a new project in the [Supabase](https://supabase.com) console.
2. Open the **SQL Editor** in the Supabase dashboard.
3. Execute the DDL table creation and vector retrieval script detailed in [`../architecture/data-model.md`](../architecture/data-model.md).
4. Verify that the `vector` extension is enabled:
   ```sql
   SELECT * FROM pg_extension WHERE extname = 'vector';
   ```

---

## 4. Launching the Development Server

### Standard Server (`.env` with Supabase / LLM APIs)
Start the FastAPI application via Uvicorn:

```bash
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000 --reload
```

### Reproducible Offline Mode (`LOCAL_TEST_MODE=true`)
For QA, performance tests, and local demos without external API quotas:

```powershell
$env:LOCAL_TEST_MODE="true"
$env:REPORT_CACHE_TTL_SECONDS="30"
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

```bash
export LOCAL_TEST_MODE=true
export REPORT_CACHE_TTL_SECONDS=30
python -m uvicorn backend.main:app --host 127.0.0.1 --port 8000
```

The application will be accessible at:
- **Web Client UI (`/` redirects automatically):** `http://127.0.0.1:8000/static/index.html`
- **Interactive Swagger Documentation:** `http://127.0.0.1:8000/docs`
- **OpenAPI Schema (JSON):** `http://127.0.0.1:8000/openapi.json`

**Seed Accounts (`LOCAL_TEST_MODE=true`):** `jariasq@unsa.edu.pe` (`student`) and `docente@unsa.edu.pe` (`docent`), password `Password123*`.

---

## 5. Running Automated Tests and Quality Linters

### Full Suite & Coverage Gate (`>= 80%`)
```bash
python -m pytest --cov=backend --cov=ingestion --cov-report=term-missing --cov-report=html
```

### End-to-End Browser Suite (Chrome / Playwright)
With the server running in `LOCAL_TEST_MODE=true` on `http://127.0.0.1:8000`:
```bash
python tests/e2e/test_inti_e2e.py
```

### Code Formatting and Static Analysis
```bash
# Static lint checks with Ruff
python -m ruff check backend/ ingestion/ tests/

# Formatting check
ruff format --check backend/ ingestion/
```
