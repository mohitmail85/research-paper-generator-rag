# Research Paper Generator — RAG System

A production-structured backend for generating grounded, academic-style research reports from uploaded PDFs using the **Google Gemini API (free tier)**.

---

## Table of Contents

1. [Product Goal](#product-goal)
2. [Architecture](#architecture)
3. [Data & Job Flow](#data--job-flow)
4. [Project Structure](#project-structure)
5. [Technology Stack](#technology-stack)
6. [Design Decisions](#design-decisions)
7. [Quick Start](#quick-start)
8. [Configuration Reference](#configuration-reference)
9. [API Walkthrough (Step-by-Step)](#api-walkthrough-step-by-step)
10. [Full API Reference](#full-api-reference)
11. [Core Modules Explained](#core-modules-explained)
12. [Gemini Integration](#gemini-integration)
13. [Chunking Strategy](#chunking-strategy)
14. [Report Generation Pipeline](#report-generation-pipeline)
15. [Evidence Tracking](#evidence-tracking)
16. [Free Tier Rate Limits](#free-tier-rate-limits)
17. [Docker Compose](#docker-compose)
18. [Running Tests](#running-tests)
19. [Observability & Logging](#observability--logging)
20. [Phase 1.5 Planned Improvements](#phase-15-planned-improvements)

---

## Product Goal

Build a backend-only system that:

1. Accepts **multiple PDFs (5–50+) per research project**
2. Extracts and structures their content using smart chunking
3. Builds a **Qdrant vector index** with rich metadata per chunk
4. Retrieves relevant knowledge for any research query/topic
5. Generates a **structured research report (PDF + JSON)** using Gemini
6. Tracks which source chunks contributed to each section (evidence map)

**Constraints:**
- Google Gemini API (free tier only) — no OpenAI
- No frontend — pure backend REST API
- No citations yet (Phase 2), but full chunk tracking is in place
- Production-structured codebase, not a prototype script

---

## Architecture

```
┌────────────────────────────────────────────────────────────────┐
│                     FastAPI Application                        │
│                                                                │
│  POST /projects          POST /projects/{id}/upload            │
│  POST /projects/{id}/ingest    POST /projects/{id}/generate    │
│  GET  /jobs/{id}          GET /reports/{id}/download           │
│  GET  /reports/{id}/evidence-map                               │
└──────────────────────────┬─────────────────────────────────────┘
                           │
            ┌──────────────▼──────────────┐
            │         Service Layer        │
            │  ProjectService             │
            │  DocumentService            │
            │  JobService                 │
            │  ReportService              │
            └──────┬──────────────────────┘
                   │
       ┌───────────▼─────────────────────────────┐
       │           Background Workers             │
       │  run_ingestion_task(job_id, doc_ids)     │
       │  run_generation_task(job_id, report_id)  │
       └──────┬──────────────┬───────────────────┘
              │              │
   ┌──────────▼──┐    ┌──────▼──────────────┐
   │  Ingestion  │    │  Generation          │
   │  Pipeline   │    │  Pipeline            │
   │             │    │  1. Initial retrieval│
   │ 1. Parse    │    │  2. Outline (Gemini) │
   │ 2. Chunk    │    │  3. Section retrieve │
   │ 3. Embed    │    │  4. Section generate │
   │ 4. Upsert   │    │  5. Abstract/Discuss │
   └──────┬──────┘    │  6. PDF + JSON + map │
          │           └──────────────────────┘
          │
  ┌───────┼────────────────────────────────────┐
  │       │                                    │
┌─▼────┐ ┌▼──────────────┐ ┌──────────────┐ ┌─▼────────────────┐
│PyMu  │ │ Google Gemini  │ │    Qdrant    │ │  SQLAlchemy      │
│PDF   │ │ LLM: Flash 2.5 │ │  Vector DB   │ │  SQLite/Postgres  │
│parse │ │ Embed: 004/001 │ │  768-dim     │ │  Metadata DB     │
└──────┘ └───────────────┘ └──────────────┘ └──────────────────┘
                                                      │
                                               Local Filesystem
                                               data/uploads/
                                               data/reports/
```

---

## Data & Job Flow

### Ingestion Flow

```
POST /projects/{id}/upload
    → validate PDF (type + size)
    → compute SHA-256 hash
    → check duplicate (same hash in project) → 409 if exists
    → save to disk: data/uploads/{project_id}/{hash}_{filename}
    → create Document record (status=PENDING)

POST /projects/{id}/ingest
    → find all PENDING/FAILED documents
    → create Job record (status=PENDING)
    → return Job immediately (202 Accepted)
    → BackgroundTask starts:
         for each doc:
           → parse PDF page-by-page (PyMuPDF)
           → detect headings (font-size heuristic + regex)
           → chunk (paragraph-aware → char-sliding fallback)
           → call Gemini embed_batch(task_type=retrieval_document)
           → upsert chunks to Qdrant with full metadata
           → update Document (status=INGESTED, chunk_count, page_count)
         → update Job (status=COMPLETED)
```

### Generation Flow

```
POST /projects/{id}/generate-report
    → create Job + Report records
    → return Job immediately (202 Accepted)
    → BackgroundTask starts:

    Step 1 — Initial context retrieval
        → embed topic query (Gemini, task_type=retrieval_query)
        → search Qdrant (top-k chunks, filtered by project_id)

    Step 2 — Outline generation
        → prompt Gemini with topic + context summary
        → parse JSON array of section titles

    Step 3 — Per-section retrieval + generation
        for each section title:
            → embed "{topic} — {section_title}"
            → retrieve top-k chunks (cross-doc diversified)
            → build evidence_map entry (chunk_id, source, page)
            → prompt Gemini with section title + evidence
            → store generated section content

    Step 4 — Abstract, Discussion, Conclusion
        → generate each using section summaries as input

    Step 5 — Export artifacts
        → report.pdf  (ReportLab: title, abstract, sections, refs placeholder)
        → report.json (structured machine-readable)
        → evidence_map.json (section → list of contributing chunks)
        → update Report (status=COMPLETED, paths stored)
        → update Job (status=COMPLETED)
```

### Job Status Lifecycle

```
PENDING → RUNNING → COMPLETED
                 ↘ FAILED
```

---

## Project Structure

```
ResearchPaperGenerator-RAGSystem/
│
├── main.py                          # FastAPI app entry point, lifespan, router registration
├── requirements.txt                 # All Python dependencies
├── .env.example                     # Environment variable template
├── docker-compose.yml               # Full stack: app + Qdrant
├── Dockerfile                       # Container image for the app
├── pytest.ini                       # Pytest configuration
├── README.md                        # This file
├── FUTURE_WORK.md                   # Planned improvements and TODO tasks
│
├── app/
│   ├── __init__.py
│   │
│   ├── core/                        # Cross-cutting concerns
│   │   ├── config.py                # Pydantic Settings — all config via env vars
│   │   ├── logging_config.py        # structlog — JSON (prod) / console (dev)
│   │   └── exceptions.py            # Custom exceptions (NotFoundError, IngestionError, etc.)
│   │
│   ├── db/                          # Database layer
│   │   ├── base.py                  # SQLAlchemy DeclarativeBase
│   │   └── session.py               # Async engine, session factory, init_db()
│   │
│   ├── models/                      # SQLAlchemy ORM models (persisted metadata)
│   │   ├── project.py               # Project: id, name, description, topic
│   │   ├── document.py              # Document: file_hash, status, page_count, chunk_count
│   │   ├── job.py                   # Job: type, status, started_at, completed_at
│   │   └── report.py                # Report: pdf_path, json_path, evidence_map_path
│   │
│   ├── schemas/                     # Pydantic request/response validation
│   │   ├── project.py               # ProjectCreate, ProjectResponse
│   │   ├── document.py              # DocumentResponse, IngestRequest
│   │   ├── job.py                   # JobResponse
│   │   └── report.py                # ReportRequest, ReportResponse, EvidenceMapResponse
│   │
│   ├── providers/                   # Abstract AI provider interfaces + implementations
│   │   ├── base.py                  # LLMProvider, EmbeddingProvider (abstract base classes)
│   │   ├── gemini_llm.py            # GeminiLLMProvider: rate-limit + retry + thread-pool
│   │   └── gemini_embedding.py      # GeminiEmbeddingProvider: task-typed, batch embed
│   │
│   ├── vectorstore/                 # Abstract vector store interface + implementations
│   │   ├── base.py                  # VectorStore ABC + ChunkMetadata + SearchResult
│   │   └── qdrant_store.py          # QdrantVectorStore: cosine search, payload indexes
│   │
│   ├── pdf/                         # PDF processing utilities
│   │   ├── parser.py                # PyMuPDF: page-wise text + heading detection
│   │   ├── chunker.py               # Paragraph-aware chunking + char-sliding fallback
│   │   └── generator.py             # ReportLab: academic PDF layout
│   │
│   ├── storage/                     # File I/O
│   │   └── local.py                 # Save uploads, save report artifacts, hash dedup
│   │
│   ├── pipelines/                   # Core business logic pipelines
│   │   ├── ingestion.py             # parse → chunk → embed → upsert → update DB
│   │   ├── retrieval.py             # embed query → vector search → diversity filter
│   │   └── generation.py            # outline → section retrieve → generate → assemble
│   │
│   ├── services/                    # DB-layer business logic (CRUD + orchestration)
│   │   ├── project_service.py       # Project CRUD
│   │   ├── document_service.py      # Document upload, dedup, list
│   │   ├── job_service.py           # Job create, status update
│   │   └── report_service.py        # Report create, status, evidence map loader
│   │
│   ├── workers/                     # Background task implementations
│   │   └── tasks.py                 # run_ingestion_task, run_generation_task
│   │
│   └── api/                         # HTTP layer
│       ├── deps.py                  # FastAPI dependency injection (DB, LLM, embed, store)
│       └── routes/
│           ├── projects.py          # Project CRUD + upload + ingest endpoints
│           ├── jobs.py              # Job status endpoint
│           └── reports.py           # Report generate + download + evidence-map
│
├── tests/
│   ├── conftest.py                  # Shared fixtures (in-memory DB, mock providers)
│   ├── test_chunker.py              # Chunking unit tests
│   ├── test_ingestion.py            # Ingestion pipeline tests
│   ├── test_retrieval.py            # Retrieval + diversification tests
│   └── test_report_assembly.py      # Outline parsing, evidence map, PDF generation
│
└── data/                            # Runtime data (gitignored)
    ├── uploads/                     # Uploaded PDFs per project
    ├── reports/                     # Generated report artifacts per report
    └── parsed/                      # (reserved for intermediate parsed artifacts)
```

---

## Technology Stack

| Component | Library | Version | Role |
|-----------|---------|---------|------|
| Web framework | FastAPI | 0.115 | HTTP API + background tasks |
| ASGI server | Uvicorn | 0.32 | Production-ready async server |
| Validation | Pydantic v2 | 2.10 | Request/response + config schemas |
| LLM + Embeddings | google-generativeai | 0.8 | Gemini API client |
| Vector DB | qdrant-client | 1.12 | Chunk storage + semantic search |
| ORM | SQLAlchemy (async) | 2.0 | Metadata persistence |
| SQLite driver | aiosqlite | 0.20 | Async SQLite for development |
| PDF parsing | PyMuPDF (fitz) | 1.25 | Fast, accurate PDF text extraction |
| PDF generation | ReportLab | 4.2 | Academic-style PDF rendering |
| File I/O | aiofiles | 24.1 | Non-blocking file writes |
| HTTP client | httpx | 0.27 | Async HTTP (for tests) |
| Retries | tenacity | 9.0 | Exponential backoff for Gemini calls |
| Logging | structlog | 24.4 | JSON logging (prod) / console (dev) |

---

## Design Decisions

| Decision | Choice | Rationale |
|----------|--------|-----------|
| LLM | `gemini-2.5-flash` | Free tier (15 RPM), 1M token context, fast |
| Embeddings | `models/text-embedding-004` | Stable, 768-dim, supports task types |
| Task typing | `retrieval_document` vs `retrieval_query` | Gemini embeddings are task-optimized — using wrong type degrades search quality |
| Vector DB | Qdrant | Self-hostable, rich payload filtering, cosine distance, in-memory mode |
| Background jobs | FastAPI BackgroundTasks | Zero infrastructure; Celery-ready (just wrap in `@app.task`) |
| Metadata DB | SQLite (dev) → PostgreSQL (prod) | Both use SQLAlchemy async — zero code change to switch |
| Chunking | Paragraph-first + char fallback | Paragraph boundaries preserve semantic units; char fallback handles dense text |
| Deduplication | SHA-256 file hash | Same file uploaded twice → 409 immediately, no re-embedding |
| Rate limiting | Manual sleep + `tenacity` retry | Free tier safety without external rate-limiter infrastructure |
| Interface design | `LLMProvider`, `EmbeddingProvider`, `VectorStore` ABCs | Swap Gemini → OpenAI or Qdrant → Pinecone without touching pipeline code |
| Evidence tracking | `evidence_map.json` per report | Lays the foundation for Phase 2 citation linking |
| Report structure | Outline → Section generate → Abstract last | Better abstract quality when generated after knowing all section content |

---

## Quick Start

### Prerequisites

- Python 3.11+
- A [Google Gemini API key](https://aistudio.google.com/apikey) (free tier works)
- Docker (optional, for Qdrant)

### 1. Clone and install

```bash
git clone https://github.com/mohitmail85/research-paper-generator-rag.git
cd research-paper-generator-rag
python -m venv .venv

# Linux/macOS
source .venv/bin/activate

# Windows
.venv\Scripts\activate

pip install -r requirements.txt
```

### 2. Configure environment

```bash
cp .env.example .env
```

Minimum required `.env`:
```dotenv
GEMINI_API_KEY=your_actual_gemini_api_key_here
```

Full `.env.example` is in the repo with all available options.

### 3. Start Qdrant

**Option A — Docker (recommended):**
```bash
docker run -d -p 6333:6333 -p 6334:6334 \
  -v qdrant_storage:/qdrant/storage \
  qdrant/qdrant:v1.12.4
```

**Option B — In-memory (no setup):**
Leave `QDRANT_URL` empty in `.env`. The system auto-falls-back to in-memory Qdrant. Data is lost on restart — fine for dev/testing.

**Option C — Qdrant Cloud:**
```dotenv
QDRANT_URL=https://your-cluster.qdrant.io
QDRANT_API_KEY=your_qdrant_cloud_key
```

### 4. Run the application

```bash
python main.py
```

Or with hot reload for development:
```bash
uvicorn main:app --reload --host 0.0.0.0 --port 8000
```

- **API:** http://localhost:8000
- **Swagger UI:** http://localhost:8000/docs
- **ReDoc:** http://localhost:8000/redoc
- **Health check:** http://localhost:8000/health

---

## Configuration Reference

All settings are loaded from environment variables (`.env` file). Validated by Pydantic at startup — missing required values cause an immediate error.

| Variable | Default | Required | Description |
|----------|---------|----------|-------------|
| `GEMINI_API_KEY` | — | **Yes** | Google Gemini API key |
| `GEMINI_LLM_MODEL` | `gemini-2.5-flash` | No | LLM model ID |
| `GEMINI_EMBEDDING_MODEL` | `models/text-embedding-004` | No | Embedding model ID |
| `GEMINI_EMBEDDING_DIMENSION` | `768` | No | Vector dimension (must match model) |
| `QDRANT_HOST` | `localhost` | No | Qdrant server host |
| `QDRANT_PORT` | `6333` | No | Qdrant server port |
| `QDRANT_URL` | *(empty)* | No | Qdrant Cloud URL (overrides host/port) |
| `QDRANT_API_KEY` | *(empty)* | No | Qdrant Cloud API key |
| `QDRANT_COLLECTION_NAME` | `research_chunks` | No | Vector collection name |
| `DATABASE_URL` | `sqlite+aiosqlite:///./data/app.db` | No | Async SQLAlchemy DB URL |
| `STORAGE_BASE_PATH` | `./data` | No | Root directory for file storage |
| `APP_ENV` | `development` | No | `development` or `production` |
| `APP_HOST` | `0.0.0.0` | No | Bind host |
| `APP_PORT` | `8000` | No | Bind port |
| `LOG_LEVEL` | `INFO` | No | Python logging level |
| `CHUNK_SIZE` | `1000` | No | Target characters per chunk |
| `CHUNK_OVERLAP` | `200` | No | Overlap characters between adjacent chunks |
| `MAX_CHUNKS_PER_DOC` | `2000` | No | Hard cap on chunks per document |
| `DEFAULT_TOP_K` | `10` | No | Chunks retrieved per query |
| `DIVERSITY_ENABLED` | `true` | No | Limit chunks per source doc in retrieval |
| `MAX_SECTIONS` | `8` | No | Max sections in outline |
| `MAX_TOKENS_PER_SECTION` | `2000` | No | Max LLM output tokens per section |
| `GENERATION_TEMPERATURE` | `0.2` | No | LLM temperature (lower = more grounded) |

---

## API Walkthrough (Step-by-Step)

### Step 1 — Create a project

```bash
curl -X POST http://localhost:8000/projects \
  -H "Content-Type: application/json" \
  -d '{
    "name": "AI Safety Research",
    "description": "Literature review on LLM safety and alignment",
    "topic": "Risks and mitigation strategies in large language models"
  }'
```

**Response:**
```json
{
  "id": "3f8a1c2d-...",
  "name": "AI Safety Research",
  "description": "Literature review on LLM safety and alignment",
  "topic": "Risks and mitigation strategies in large language models",
  "created_at": "2025-04-08T12:00:00Z",
  "updated_at": "2025-04-08T12:00:00Z",
  "document_count": 0
}
```

### Step 2 — Upload PDFs

```bash
# Repeat for each PDF (supports 5–50+ files)
curl -X POST http://localhost:8000/projects/3f8a1c2d-.../upload \
  -F "file=@/path/to/paper1.pdf"

curl -X POST http://localhost:8000/projects/3f8a1c2d-.../upload \
  -F "file=@/path/to/paper2.pdf"
```

**Response:**
```json
{
  "id": "doc-uuid",
  "project_id": "3f8a1c2d-...",
  "original_filename": "paper1.pdf",
  "file_hash": "a3b4c5d6...",
  "file_size_bytes": 2097152,
  "status": "pending",
  "page_count": 0,
  "chunk_count": 0,
  "created_at": "2025-04-08T12:01:00Z"
}
```

> Uploading the same file twice returns **409 Conflict** — deduplication is hash-based.

### Step 3 — Trigger ingestion

```bash
# Ingest all pending documents in the project
curl -X POST http://localhost:8000/projects/3f8a1c2d-.../ingest \
  -H "Content-Type: application/json" \
  -d '{}'

# Or ingest specific documents
curl -X POST http://localhost:8000/projects/3f8a1c2d-.../ingest \
  -H "Content-Type: application/json" \
  -d '{"document_ids": ["doc-uuid-1", "doc-uuid-2"]}'
```

**Response (202 Accepted):**
```json
{
  "id": "job-uuid",
  "project_id": "3f8a1c2d-...",
  "job_type": "ingestion",
  "status": "pending",
  "created_at": "2025-04-08T12:02:00Z"
}
```

### Step 4 — Poll ingestion job

```bash
curl http://localhost:8000/jobs/job-uuid
```

**Response when complete:**
```json
{
  "id": "job-uuid",
  "status": "completed",
  "started_at": "2025-04-08T12:02:01Z",
  "completed_at": "2025-04-08T12:04:30Z"
}
```

Check document status:
```bash
curl http://localhost:8000/projects/3f8a1c2d-.../documents
# Each doc shows status=ingested, page_count, chunk_count
```

### Step 5 — Generate report

```bash
curl -X POST http://localhost:8000/projects/3f8a1c2d-.../generate-report \
  -H "Content-Type: application/json" \
  -d '{
    "topic": "Current risks in large language models and state-of-the-art mitigation strategies",
    "title": "LLM Safety: A Comprehensive Literature Review"
  }'
```

**Response (202 Accepted):** Another Job ID to poll.

### Step 6 — Get report status

```bash
curl http://localhost:8000/reports/report-uuid
```

**Response when complete:**
```json
{
  "id": "report-uuid",
  "status": "completed",
  "title": "LLM Safety: A Comprehensive Literature Review",
  "pdf_path": "data/reports/report-uuid/report.pdf",
  "json_path": "data/reports/report-uuid/report.json",
  "evidence_map_path": "data/reports/report-uuid/evidence_map.json",
  "completed_at": "2025-04-08T12:10:00Z"
}
```

### Step 7 — Download PDF

```bash
curl -o my_report.pdf \
  http://localhost:8000/reports/report-uuid/download
```

### Step 8 — Inspect evidence map

```bash
curl http://localhost:8000/reports/report-uuid/evidence-map
```

**Response:**
```json
{
  "report_id": "report-uuid",
  "topic": "Current risks in large language models...",
  "total_chunks_used": 47,
  "sections": [
    {
      "section_title": "Background and Context",
      "chunks": [
        {
          "chunk_id": "...",
          "doc_id": "...",
          "source_filename": "paper1.pdf",
          "page_number": 3,
          "section_heading": "Introduction",
          "text_snippet": "Large language models have demonstrated..."
        }
      ]
    }
  ]
}
```

---

## Full API Reference

| Method | Endpoint | Status | Description |
|--------|----------|--------|-------------|
| `POST` | `/projects` | 201 | Create a new research project |
| `GET` | `/projects` | 200 | List all projects |
| `GET` | `/projects/{id}` | 200 | Get project details |
| `PUT` | `/projects/{id}` | 200 | Update project metadata |
| `DELETE` | `/projects/{id}` | 204 | Delete project and all data |
| `POST` | `/projects/{id}/upload` | 201 | Upload a PDF document |
| `GET` | `/projects/{id}/documents` | 200 | List documents in project |
| `POST` | `/projects/{id}/ingest` | 202 | Trigger ingestion job |
| `GET` | `/projects/{id}/jobs` | 200 | List all jobs for project |
| `GET` | `/projects/{id}/reports` | 200 | List all reports for project |
| `POST` | `/projects/{id}/generate-report` | 202 | Trigger report generation |
| `GET` | `/jobs/{id}` | 200 | Get job status |
| `GET` | `/reports/{id}` | 200 | Get report status and artifact paths |
| `GET` | `/reports/{id}/download` | 200 | Stream PDF download |
| `GET` | `/reports/{id}/evidence-map` | 200 | Get evidence map JSON |
| `GET` | `/health` | 200 | Health check |

---

## Core Modules Explained

### `app/providers/`

Abstract interfaces so AI providers are swappable:

```python
class LLMProvider(ABC):
    async def generate(prompt, system_prompt, temperature, max_tokens) -> GenerationResult
    def model_name() -> str

class EmbeddingProvider(ABC):
    async def embed_document(text) -> EmbeddingResult     # task_type=retrieval_document
    async def embed_query(text) -> EmbeddingResult        # task_type=retrieval_query
    async def embed_batch(texts, task_type) -> list[EmbeddingResult]
    def dimension() -> int
```

To swap to a different provider: implement these interfaces, update `deps.py`.

### `app/vectorstore/`

Each stored chunk carries this metadata in Qdrant's payload:

```python
@dataclass
class ChunkMetadata:
    project_id: str         # filter by project
    doc_id: str             # filter by document
    source_filename: str    # for citation display
    page_number: int        # for citation display
    chunk_id: str           # UUID, used in evidence map
    chunk_index: int        # position within document
    text: str               # full chunk text
    ingestion_timestamp: str
    section_heading: str | None  # detected heading or None
```

Payload indexes are created on `project_id`, `doc_id`, and `section_heading` for fast filtered search.

### `app/pipelines/retrieval.py`

**Diversity strategy:** Retrieves `top_k × 3` candidates, then limits to `max_per_doc=3` chunks per source document. Ensures the report draws from multiple papers rather than dominating from one.

### `app/workers/tasks.py`

Background tasks are plain `async` functions — no Celery required. Structure is Celery-ready: wrapping in `@celery_app.task` and calling `.delay()` instead of `background_tasks.add_task()` is the only change needed.

---

## Gemini Integration

### LLM (`gemini_llm.py`)

- Model: `gemini-2.5-flash`
- Runs synchronous SDK in `asyncio.get_event_loop().run_in_executor()` (non-blocking)
- `tenacity` retry with exponential backoff (up to 4 attempts)
- 4-second minimum gap between calls (free tier: 15 RPM)
- `system_instruction` used for academic persona

### Embeddings (`gemini_embedding.py`)

- Model: `models/text-embedding-004` (768-dim)
- **Task types matter:**
  - `retrieval_document` — when indexing chunks
  - `retrieval_query` — when embedding search queries
  - Using the wrong type degrades retrieval quality
- 1.1-second gap between calls (free tier: 60 RPM)
- `embed_batch()` sequential with progress logging

### Generation Prompts

| Prompt | Purpose | Temperature |
|--------|---------|-------------|
| `_OUTLINE_PROMPT` | Generate JSON array of section titles | 0.3 |
| `_SECTION_PROMPT` | Write one section grounded in evidence | 0.2 |
| `_ABSTRACT_PROMPT` | Write abstract from section summaries | 0.3 |
| `_DISCUSSION_PROMPT` | Synthesize findings, limitations, future work | 0.2 |
| `_CONCLUSION_PROMPT` | Summarize conclusions | 0.2 |

**Grounding constraint in system prompt:**
> "You only make claims that are directly supported by the provided evidence. If evidence is weak or insufficient, you explicitly state this. You never fabricate citations, statistics, or facts not present in the evidence."

---

## Chunking Strategy

Three-level strategy (in priority order):

1. **Paragraph-aware chunking** (primary)
   - Split on double newlines (`\n\n`)
   - Merge short paragraphs up to `CHUNK_SIZE` characters
   - Very long paragraphs fall through to char-based splitting

2. **Character-sliding window** (fallback)
   - Fixed window of `CHUNK_SIZE` characters
   - `CHUNK_OVERLAP` character overlap between adjacent chunks
   - Tries to end chunks at sentence boundaries (`. ` detection)

3. **Heading detection** (metadata enrichment)
   - Font-size heuristic via PyMuPDF (largest font on page → heading)
   - Regex patterns: numbered sections, ALL CAPS, known academic headings
   - Heading propagates to all chunks on that page

Each chunk stores: `chunk_id` (UUID), `chunk_index`, `page_number`, `section_heading`, `text`, full document metadata.

---

## Report Generation Pipeline

The report is generated in a strict multi-step pipeline to maximize grounding:

```
1. Retrieve initial context (topic query → top-k chunks)
         ↓
2. Generate outline (Gemini → JSON array of section titles)
         ↓
3. For each section:
   a. Retrieve relevant chunks ("{topic} — {section_title}" query)
   b. Cross-document diversify results
   c. Format as numbered evidence blocks
   d. Generate section content (grounded in evidence only)
   e. Record chunk_ids in evidence map
         ↓
4. Extract key findings (first paragraph of each section)
         ↓
5. Generate: Abstract, Discussion, Conclusion
         ↓
6. Assemble ReportContent → PDF + JSON + evidence_map.json
```

**Output artifacts per report:**

| File | Format | Contents |
|------|--------|----------|
| `report.pdf` | PDF | Formatted academic report with cover, abstract, sections, references placeholder |
| `report.json` | JSON | Machine-readable full report content |
| `evidence_map.json` | JSON | Section → list of contributing chunks with source metadata |

---

## Evidence Tracking

Every generated section is linked to the exact source chunks that informed it:

```json
{
  "report_id": "...",
  "topic": "...",
  "total_chunks_used": 47,
  "sections": {
    "Background and Context": [
      {
        "chunk_id": "uuid",
        "doc_id": "uuid",
        "source_filename": "attention_is_all_you_need.pdf",
        "page_number": 4,
        "section_heading": "Architecture",
        "text_snippet": "The encoder maps an input sequence..."
      }
    ]
  }
}
```

This data is the foundation for Phase 2 citation generation — chunk_id → doc_id → filename + page → formatted citation.

---

## Free Tier Rate Limits

| API | Free Tier | System default | Config var |
|-----|----------|----------------|------------|
| Gemini Flash LLM | 15 RPM | 4s gap | hardcoded in `gemini_llm.py` |
| text-embedding-004 | 60 RPM | 1.1s gap | hardcoded in `gemini_embedding.py` |

**Time estimates at free tier:**

| Scenario | Estimated time |
|----------|---------------|
| 10 PDFs, ~50 pages each, ~100 chunks each → 1000 chunks | ~20 min embed |
| Report generation (8 sections + abstract + discussion + conclusion) | ~5-8 min |

The system handles rate limit errors (HTTP 429) via `tenacity` exponential backoff — up to 4 retries with 2–60s wait.

**For faster ingestion:** Run during off-peak hours or upgrade to a paid Gemini tier. The `EmbeddingProvider` interface makes it trivial to swap to a faster/local embedding model.

---

## Docker Compose

Run the full stack (app + Qdrant) with a single command:

```bash
cp .env.example .env
# Set GEMINI_API_KEY in .env

docker-compose up --build
```

Services:
- `rag_app` → FastAPI at http://localhost:8000
- `rag_qdrant` → Qdrant at http://localhost:6333 (UI at http://localhost:6333/dashboard)

Persistent volumes:
- `qdrant_storage` — vector index survives container restarts
- `app_data` — uploaded PDFs and generated reports persist

To stop:
```bash
docker-compose down
# To also remove volumes:
docker-compose down -v
```

---

## Running Tests

```bash
pytest tests/ -v
```

| Test file | What it covers |
|-----------|---------------|
| `test_chunker.py` | Character splitting, paragraph splitting, chunk metadata, heading preservation, blank page skipping |
| `test_ingestion.py` | Full pipeline with real PDF (mocked Gemini + Qdrant), missing file error, embedding call verification |
| `test_retrieval.py` | Cross-doc diversity, top-k limits, project filter, empty results |
| `test_report_assembly.py` | Outline JSON parsing, key findings extraction, PDF file generation, XML character escaping, evidence map structure |

All tests use:
- **In-memory SQLite** — no database setup needed
- **Mocked Gemini** — no API key needed for tests
- **Mocked Qdrant** — no vector DB needed for tests

---

## Observability & Logging

Structured logging via `structlog`:
- **Development:** colored console output
- **Production** (`APP_ENV=production`): JSON lines (compatible with Datadog, Cloudwatch, ELK)

Logged events include:

| Event | Fields logged |
|-------|--------------|
| `pdf_parse_complete` | filename, pages, words, elapsed_s |
| `ingestion_chunked` | doc_id, chunks, elapsed_s |
| `ingestion_embedded` | doc_id, chunks, elapsed_s |
| `qdrant_upsert` | collection, count |
| `retrieval_complete` | project_id, returned, diversified |
| `gemini_llm_call` | model, prompt_tokens, output_tokens |
| `generation_complete` | report_id, sections, elapsed_s |
| `pdf_generated` | path, sections |
| `task_ingestion_complete` | job_id, succeeded, failed |

---

## Phase 1.5 Planned Improvements

See [FUTURE_WORK.md](./FUTURE_WORK.md) for the full prioritized task list.

Summary:

1. **Reranking** — Cross-encoder after initial retrieval
2. **Hybrid search** — BM25 + vector (Qdrant sparse+dense)
3. **OCR fallback** — Tesseract for scanned PDFs
4. **Citation tracking** — Full chunk → source → formatted reference (Phase 2)
5. **Streaming generation** — SSE for real-time section delivery
6. **Celery migration** — Distributed job processing
7. **Chunk deduplication** — MinHash LSH across documents
8. **Response caching** — Redis for embedding + LLM call dedup
9. **Evaluation metrics** — Groundedness scoring per section
10. **Better heading detection** — ML classifier instead of heuristics
