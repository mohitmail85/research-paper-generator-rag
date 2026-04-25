# Future Work & TODO Tasks

Prioritized backlog of improvements for the Research Paper Generator RAG System.
Items are grouped by phase and ordered by impact vs. effort.

---

## Phase 1.5 — Near-Term Improvements (High Priority)

These improve the quality of existing functionality without changing the architecture.

### 1. Retrieval Quality

#### [ ] Reranking Layer
- **What:** Add a cross-encoder reranker after initial vector retrieval
- **Why:** Bi-encoder (embedding) retrieval has recall but not always precision. Cross-encoders re-score top-k candidates for better ordering.
- **How:**
  - Option A: `sentence-transformers` with `cross-encoder/ms-marco-MiniLM-L-6-v2` (local, free)
  - Option B: Cohere Rerank API (cloud, quality++)
  - Insert between `vector_store.search()` and diversity filter in `retrieval.py`
- **File:** `app/pipelines/retrieval.py`, new `app/providers/reranker.py`

#### [ ] Hybrid Search (BM25 + Vector)
- **What:** Combine keyword search (BM25) with semantic search
- **Why:** Vector search misses exact keyword matches. BM25 catches them. Hybrid is better for technical terms, acronyms, proper nouns.
- **How:**
  - Qdrant natively supports sparse+dense vector search
  - Use `qdrant-client` `models.SparseVector` alongside dense vectors
  - BM25 sparse vectors via `fastembed` or `rank_bm25` library
- **File:** `app/vectorstore/qdrant_store.py`

#### [ ] Better Heading Detection
- **What:** Replace font-size heuristic with a proper section classifier
- **Why:** Current heuristic (largest font = heading) fails on PDFs with logos, figures, and non-standard layouts
- **How:**
  - Use PyMuPDF's `get_text("dict")` to get font flags (bold, italic) in addition to size
  - Train a lightweight classifier on heading vs. body text features
  - Or use regex patterns tuned for academic papers (numbered sections, known keywords)
- **File:** `app/pdf/parser.py`

#### [ ] Query Expansion
- **What:** Before embedding the query, use Gemini to generate 2–3 paraphrases/sub-queries
- **Why:** A single query embedding may miss relevant chunks phrased differently
- **How:** Generate synonymous queries → embed all → union of results → deduplicate → rerank
- **File:** `app/pipelines/retrieval.py`, new `run_query_expansion()` function

---

### 2. Ingestion Quality

#### [ ] OCR Fallback for Scanned PDFs
- **What:** Detect pages with no extractable text → run OCR
- **Why:** Many academic PDFs are scanned images with no text layer
- **How:**
  - Detect: `page.get_text()` returns empty or near-empty
  - OCR: `pytesseract` (Tesseract wrapper) or `easyocr`
  - Pre-process: convert PDF page to image via `fitz.Page.get_pixmap()`
- **File:** `app/pdf/parser.py`, add `_ocr_page()` function
- **Deps:** `pytesseract`, `Pillow`

#### [ ] Chunk Deduplication (Near-Duplicate Detection)
- **What:** Before upserting to Qdrant, detect and skip chunks that are nearly identical to already-indexed content
- **Why:** Multiple papers often quote the same passages. Duplicate chunks skew retrieval.
- **How:**
  - MinHash LSH via `datasketch` library
  - Compute signature per chunk text at ingestion time
  - Check against existing signatures in the project
  - Skip chunks above similarity threshold (e.g., Jaccard > 0.8)
- **File:** `app/pipelines/ingestion.py`, new `app/utils/dedup.py`

#### [ ] Table and Figure Extraction
- **What:** Extract structured data from tables in PDFs
- **Why:** Research papers contain key data in tables that plain text extraction loses
- **How:**
  - PyMuPDF `page.find_tables()` (available in newer versions)
  - Or `camelot-py` / `pdfplumber` for table-specific extraction
  - Store table rows as separate chunks with `chunk_type=table` metadata
- **File:** `app/pdf/parser.py`

#### [ ] Metadata Extraction (Title, Authors, Abstract)
- **What:** Extract paper-level metadata automatically
- **Why:** Enables proper citation formatting in Phase 2
- **How:**
  - Try to extract from PDF metadata (`fitz.Document.metadata`)
  - Fallback: parse first page for title (large font) and abstract keyword
  - Or use Gemini to extract structured metadata from first 2 pages
- **File:** `app/pdf/parser.py`, new `extract_paper_metadata()` function
- **DB:** Add `Document.paper_title`, `Document.authors`, `Document.year` columns

---

### 3. Generation Quality

#### [ ] Section-Level Evidence Scoring
- **What:** Assign a confidence score to each generated section based on evidence strength
- **Why:** Sections with weak evidence should be flagged — the user shouldn't treat them equally
- **How:**
  - Score = function(number of chunks retrieved, avg similarity score, cross-doc diversity)
  - Low score → add explicit disclaimer in generated section: "⚠ Limited evidence available"
  - Include scores in `evidence_map.json`
- **File:** `app/pipelines/generation.py`

#### [ ] Better Prompt Engineering
- **What:** Iteratively improve prompts with few-shot examples
- **Why:** Current prompts are zero-shot. Few-shot examples significantly improve output quality.
- **How:**
  - Add 1–2 high-quality example section outputs to `_SECTION_PROMPT`
  - Use chain-of-thought prompting for outline generation
  - Test and compare outputs systematically
- **File:** `app/pipelines/generation.py`

#### [ ] Multi-Pass Generation (Draft → Review → Refine)
- **What:** Generate a draft, have Gemini critique it, then refine
- **Why:** Single-pass generation has consistency issues. Review pass catches hallucinations.
- **How:**
  - Pass 1: Generate section draft
  - Pass 2: "Review the following section. Identify any claims not supported by the evidence. Output a revised version."
  - Total API calls: 2× per section — significant for free tier, worth it for quality
- **File:** `app/pipelines/generation.py`

---

## Phase 2 — Core Feature Additions

### [ ] Full Citation System
- **What:** Map every claim in the report to a specific source chunk, document, page, and formatted citation
- **Why:** Academic reports require citations. This is the primary Phase 2 goal.
- **How:**
  - Ask Gemini to generate in-text citation markers: `[1]`, `[2]`
  - Map marker positions to chunk_ids used for that section
  - Format citations: Author, Title, Year, Page (from paper metadata extracted in Phase 1.5)
  - Add formatted References section to PDF
- **Files:** `app/pipelines/generation.py`, `app/pdf/generator.py`, new `app/services/citation_service.py`
- **Dependency:** Metadata extraction (Phase 1.5)

### [ ] Streaming Report Generation
- **What:** Stream each section as it's generated via Server-Sent Events (SSE)
- **Why:** Report generation takes 5–10 minutes. Users need to see progress.
- **How:**
  - `fastapi.responses.StreamingResponse` with `text/event-stream` content type
  - Yield section content as it's generated
  - Client JS: `EventSource` API
- **File:** `app/api/routes/reports.py`, `app/pipelines/generation.py`

### [ ] Project-Level Knowledge Base
- **What:** Allow querying the vector store directly (not just for report generation)
- **Why:** Users may want to explore the document knowledge base interactively
- **How:**
  - `POST /projects/{id}/query` → run retrieval, return top-k chunks
  - `GET /projects/{id}/search?q=...` — quick semantic search
- **File:** `app/api/routes/projects.py`

### [ ] Document Re-ingestion
- **What:** Allow re-ingesting a document after it was changed or failed
- **Why:** Currently failed docs stay in FAILED state. Users should be able to retry.
- **How:**
  - `POST /documents/{id}/re-ingest`
  - Delete old vectors from Qdrant, reset status to PENDING, re-run pipeline
- **Files:** `app/api/routes/projects.py`, `app/vectorstore/qdrant_store.py`

### [ ] Report Versioning
- **What:** Allow regenerating a report with different topics or parameters
- **Why:** Users want to iterate on the same document set with different research angles
- **How:**
  - Track `version` on Report model
  - `POST /reports/{id}/regenerate` with updated topic
- **File:** `app/models/report.py`, `app/services/report_service.py`

---

## Phase 3 — Scale & Production Hardening

### [ ] Celery + Redis for Distributed Job Processing
- **What:** Replace FastAPI `BackgroundTasks` with Celery workers
- **Why:** BackgroundTasks run in the same process — one slow job blocks others. Celery enables distributed, fault-tolerant processing.
- **How:**
  - Add `celery` + `redis` to requirements
  - `app/workers/celery_app.py` — configure Celery with Redis broker
  - Convert `run_ingestion_task` and `run_generation_task` to `@celery_app.task`
  - API routes call `.delay()` instead of `background_tasks.add_task()`
  - Add Celery worker to `docker-compose.yml`
- **Files:** `app/workers/tasks.py`, `app/workers/celery_app.py`, `docker-compose.yml`

### [ ] Response Caching (Redis)
- **What:** Cache embedding results and LLM responses to avoid redundant API calls
- **Why:**
  - Same query sent multiple times → one Gemini call
  - Re-ingesting same document → skip embedding if already cached
- **How:**
  - Redis as cache backend
  - Cache key: `embed:{model}:{sha256(text)}`
  - TTL: 7 days for document embeddings, 24h for query embeddings
  - LLM cache key: `llm:{model}:{sha256(prompt)}`
- **Files:** `app/providers/gemini_embedding.py`, `app/providers/gemini_llm.py`

### [ ] PostgreSQL Migration
- **What:** Move metadata DB from SQLite to PostgreSQL
- **Why:** SQLite has file-locking issues under concurrent writes. PostgreSQL handles production load.
- **How:**
  - `DATABASE_URL=postgresql+asyncpg://user:pass@host/db` in `.env`
  - Zero code changes required (SQLAlchemy abstracts it)
  - Add Alembic for schema migrations
  - Add PostgreSQL to `docker-compose.yml`
- **Files:** `docker-compose.yml`, new `alembic/` directory

### [ ] Alembic Database Migrations
- **What:** Replace `create_all()` with proper migration management
- **Why:** `create_all()` can't handle schema changes on existing databases
- **How:**
  - `alembic init alembic`
  - Configure `alembic/env.py` to use async engine
  - Generate migration on model change: `alembic revision --autogenerate`
  - Apply: `alembic upgrade head`
- **Deps:** `alembic`

### [ ] API Authentication
- **What:** Add API key or JWT authentication to all endpoints
- **Why:** Currently anyone with network access can read/write all projects
- **How:**
  - API key: `X-API-Key` header, validated in `app/api/deps.py`
  - JWT: `python-jose` + OAuth2 password flow
  - Per-project ownership (user → project relationship)
- **Files:** `app/api/deps.py`, `app/models/user.py`

### [ ] File Storage: S3 / Object Storage
- **What:** Move uploaded PDFs and generated reports to S3-compatible storage
- **Why:** Local disk doesn't scale horizontally; no durability guarantees
- **How:**
  - Abstract file storage behind a `StorageProvider` interface (similar to `LLMProvider`)
  - Implement `S3StorageProvider` with `boto3` or `aiobotocore`
  - Swap via config: `STORAGE_BACKEND=s3`
- **Files:** `app/storage/local.py`, new `app/storage/s3.py`, `app/storage/base.py`

### [ ] Rate Limiting (API Level)
- **What:** Limit requests per client to prevent abuse
- **Why:** Protect the Gemini API key and prevent runaway costs
- **How:**
  - `slowapi` (FastAPI rate limiter)
  - Per-endpoint limits: uploads, ingestion triggers, report generation
- **Deps:** `slowapi`

---

## Testing Improvements

### [ ] Integration Tests with Real Gemini (Optional)
- **What:** Tests that actually call Gemini API (skipped in CI, run manually)
- **Why:** Verify the full pipeline end-to-end with real data
- **How:** `pytest.mark.integration` + `GEMINI_API_KEY` env requirement check

### [ ] API-Level Tests
- **What:** Full HTTP request/response tests via `httpx.AsyncClient`
- **Why:** Currently no tests cover the API layer (routes, validation, error codes)
- **File:** `tests/test_api_projects.py`, `tests/test_api_reports.py`

### [ ] Chunking Quality Evaluation
- **What:** Benchmark chunking strategies against retrieval quality
- **Why:** Chunk boundaries significantly affect what evidence gets retrieved
- **How:** Fixed test dataset of PDFs + known relevant passages + retrieval accuracy metrics

---

## Evaluation & Monitoring

### [ ] Groundedness Scoring
- **What:** For each section, score how well the content is grounded in retrieved evidence
- **How:**
  - NLI (Natural Language Inference) model: premise=evidence, hypothesis=generated text
  - Score = fraction of sentences entailed by evidence
  - Flag sections with score < threshold
- **Deps:** `transformers`, local NLI model (e.g., `cross-encoder/nli-deberta-v3-small`)

### [ ] ROUGE/BLEU Evaluation
- **What:** Compare generated report to reference summaries (if ground truth available)
- **Deps:** `rouge-score`

### [ ] Generation Telemetry
- **What:** Log and store per-report metrics
- **What to track:**
  - Total prompt tokens + output tokens per report
  - Total API calls made
  - Embedding time, generation time, total wall time
  - Estimated API cost (even on free tier)
- **File:** `app/pipelines/generation.py`, new `app/models/report_metrics.py`

### [ ] Qdrant Dashboard Integration
- **What:** Expose vector store health and collection stats via API
- **How:** `GET /admin/vector-store/stats` → collection size, index health, per-project counts
- **File:** New `app/api/routes/admin.py`

---

## Developer Experience

### [ ] CLI Tool
- **What:** Command-line interface for common operations
- **Why:** Easier to run ingestion on a folder of PDFs without writing curl commands
- **How:**
  ```bash
  python cli.py create-project "My Project" --topic "AI Safety"
  python cli.py upload proj-id ./papers/*.pdf
  python cli.py ingest proj-id
  python cli.py generate proj-id --topic "LLM risks"
  python cli.py download report-id
  ```
- **Deps:** `click` (already in requirements)
- **File:** New `cli.py`

### [ ] Batch Upload Script
- **What:** Upload an entire directory of PDFs to a project
- **How:**
  ```bash
  python scripts/batch_upload.py --project-id proj-id --dir ./papers/
  ```
- **File:** New `scripts/batch_upload.py`

### [ ] OpenAPI Client Generation
- **What:** Auto-generate typed client SDKs from the OpenAPI spec
- **How:** `openapi-generator-cli` → Python/TypeScript/JS clients
- **Why:** Makes integration with other services trivial

---

## Known Limitations & Bugs to Fix

| # | Issue | Severity | Notes |
|---|-------|----------|-------|
| 1 | Qdrant point IDs use `sha256 % 2^63` — theoretical collision risk | Low | Negligible in practice; swap to UUID format if needed |
| 2 | `embed_batch()` is sequential — slow for large doc sets | Medium | Gemini batch embed API may support true batching in future |
| 3 | No timeout on background tasks — a stuck job runs forever | Medium | Add `asyncio.wait_for()` wrapper in `tasks.py` |
| 4 | Report generation makes `MAX_SECTIONS + 3` LLM calls — hits rate limits for large outlines | Medium | Add inter-section sleep or reduce `MAX_SECTIONS` |
| 5 | File storage path is OS-specific (Windows `\` vs Linux `/`) | Low | Use `pathlib.Path` consistently — mostly done |
| 6 | No cleanup of orphaned report directories on delete | Low | Add `DELETE /reports/{id}` endpoint |
| 7 | In-memory Qdrant loses data on restart — no warning given | Low | Log a startup warning when using in-memory mode |
| 8 | No max file count per project enforced | Low | Add `MAX_DOCS_PER_PROJECT` config |

---

## Decisions to Revisit

| Decision | Current | Consider | When |
|----------|---------|----------|------|
| Embedding model | `text-embedding-004` (768-dim) | `gemini-embedding-2-preview` (larger dim) | When stable |
| Chunk size | 1000 chars | 512–2000 chars — benchmark vs. retrieval quality | After eval framework |
| Max per doc in diversity | 3 chunks | Tune based on project doc count | With more test data |
| Generation temperature | 0.2 | 0.1 for stricter grounding, 0.4 for more creative synthesis | A/B test |
| Background jobs | FastAPI BackgroundTasks | Celery | When concurrent users > 3 |
| Vector DB | Qdrant | Keep — excellent open source option | Revisit if Qdrant Cloud cost is an issue |
