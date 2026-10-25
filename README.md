# ExpertAgent — ELEC5623 Group 5

ExpertAgent is a multi-expert knowledge assistant built with a React (Vite) frontend, a FastAPI backend, PostgreSQL with pgvector for embeddings/vector search, Redis for cache and message handling, and S3-compatible storage (RustFS) for file persistence. It supports document ingestion and preprocessing into Markdown using Docling before chunking and vector indexing.

---

## Getting Started

Basic and Academic chat now use LangGraph agents with native tool calling. Choose a
tool-capable chat model in Settings. Academic can inspect learning progress and
generate source-checked **unsaved practice drafts**; the Study panel still creates
saved exercises. Set `AGENTS_ENABLED=false` to use the previous document-chat path.
Both agents retrieve project evidence before their first model call. Chat displays
live RAG/tool activity, retains expandable execution steps, and renders Markdown
answers alongside chunk evidence and retrieval scores. Answer prompts follow the
current question's language. Activity is request-local, not a persistent checkpoint.
See [Basic and Academic Agent technical guide (中文)](docs/langgraph-agents.zh-CN.md)
for architecture, tools, configuration, budgets, testing and limitations.

### 1. Initial Configuration

Create your local `.env` configuration file from the template:

```bash
make init
# or manually: cp .env.example .env
```

At minimum, inspect and configure `.env`:
- `AUTH_SECRET_KEY`: Set to a long, secure random secret string.
- `AUTH_COOKIE_SECURE`: Keep `false` for local HTTP development.

---

### 2. How to Run the Project

#### Option A: Developer Workflow (Recommended for local development — 3 Terminals)

In this workflow, the stateful infrastructure services (PostgreSQL, Redis, RustFS S3) run in lightweight Docker containers, while the FastAPI backend and Vite frontend run locally on your host with instant hot-reloading and direct debugging.

##### Prerequisites
Install dependencies on your machine:
```bash
# Frontend dependencies
make setup
# or: cd frontend && npm install

# Backend dependencies
make setup-backend
# or: pip install -r backend/requirements.txt
```

##### Launching Services (3 Terminals)

* **Terminal 1: Infrastructure Dependencies (DB, Redis, S3 Storage)**
  ```bash
  make dev-deps
  ```
  *Starts PostgreSQL (pgvector), Redis, and RustFS in the background via Docker.*

* **Terminal 2: Backend (FastAPI)**
  ```bash
  make dev-backend
  # or: python3 -m uvicorn app.main:app --app-dir backend --reload --port 8000
  ```
  *Starts the FastAPI server locally at `http://localhost:8000`.*

* **Terminal 3: Frontend (Vite & React)**
  ```bash
  make dev-frontend
  # or: cd frontend && npm run dev
  ```
  *Starts the Vite dev server at `http://localhost:5173`.*

When finished, stop the background infrastructure containers anytime with:
```bash
make dev-stop
```

---

#### Option B: Full-Stack Docker Compose

Run the entire application stack (database, redis, storage, backend, frontend) inside Docker:

```bash
# Build and start all services
make run
# or: docker compose up --detach --build

# Stop all services (retains data volumes)
make stop
# or: docker compose down --remove-orphans
```

---

### Service URLs

Once running, access the services at:
- **Frontend**: http://localhost:5173
- **Backend API**: http://localhost:8000
- **API Docs (Swagger UI)**: http://localhost:8000/docs
- **Health Check**: http://localhost:8000/api/health
- **S3 Storage Console (RustFS)**: http://localhost:9001/rustfs/console/ *(login with `S3_ACCESS_KEY` / `S3_SECRET_KEY` from `.env`)*

---

## Document Preprocessing: Docling Setup

The project uses [Docling](https://github.com/docling-project/docling-serve) as an external service to parse and convert complex document formats (PDF, Word `.docx`, PowerPoint `.pptx`, Excel `.xlsx`) into structured Markdown for chunking and embedding.

### 1. Install & Run Docling

This project's NVIDIA deployment uses one `docling-serve` container and one
`elec5623-docling-gpu:latest` image, managed by a dedicated Compose file.
The upstream CUDA image
can include CPU-only ONNX Runtime, so PyTorch may use CUDA while RapidOCR
still runs on CPU. This Dockerfile replaces ONNX Runtime with its GPU build:

The base image is pinned by digest and ONNX Runtime GPU is pinned to 1.23.2
for CUDA 12/cuDNN 9 compatibility. Do not install CPU `onnxruntime` alongside
`onnxruntime-gpu`: they share the same Python module. Version 1.31.0 of the GPU
package was found to require CUDA 13 and cannot load in this CUDA 12.8 image.

```bash
docker compose -f backend/docling/compose.yaml up -d --wait
```

Run this command from the repository root. It reuses the existing image, or
builds it if missing. To rebuild after changing the Dockerfile, add `--build`.
Do not start a second Docling container using the upstream CPU or CUDA image.
The backend keeps the service's default OCR selection. Use this command to
confirm the running container uses the repaired image:

```bash
docker inspect docling-serve --format '{{.Config.Image}}'
```

Verify both CUDA runtimes after launch:

```bash
docker exec docling-serve python -c "import torch, onnxruntime as ort; print(torch.cuda.is_available()); print(ort.get_available_providers())"
```

Expect `True` and `CUDAExecutionProvider`. This is only a capability check:
also run a PDF conversion and check the logs for provider-loading failures or
CPU fallback. The first conversion initializes models; use subsequent runs of
the same PDF for warm performance measurements.

### 2. Configure Reference in `.env`

Point the backend to your Docling service by setting `DOCLING_SERVE_URL` in `.env`:

* **If running backend locally (Developer 3-terminal workflow):**
  ```dotenv
  DOCLING_SERVE_URL=http://localhost:5001
  ```

* **If running backend in Docker Compose:**
  ```dotenv
  DOCLING_SERVE_URL=http://host.docker.internal:5001
  ```

*(Optional: Set `DOCLING_SERVE_API_KEY` if your Docling service requires authentication).*

You can verify the connection status under **Settings → Pre-processing** in the web interface or via the health endpoint.

---

## Backend Service Organization

`backend/app/services/` groups services by responsibility:

| Package | Responsibility |
| --- | --- |
| `rag/` | Markdown chunking, embeddings, retrieval, and retrieval-augmented answers |
| `academic/` | Concept extraction and trees, study items, assessments, and mistake reviews |
| `requirements/` | Requirement extraction, links, rule matching, notes, wording checks, and Q&A |
| `llm/` | Shared model clients, bounded/cancellable calls, JSON replies, and call tracing |
| `documents/` | Original-file storage, full text, summaries, chat routing, and hierarchical reading |
| `visualization/` | Table extraction and chart generation |
| `preprocessing/` | File conversion and Markdown normalization |

Cross-domain analysis orchestration (`analysis_service.py`), request progress
(`agent_progress.py`), and general knowledge supplements
(`knowledge_expansion_service.py`) remain at the service root.

Import implementations from their owning package, for example
`from app.services.rag.chunking_service import chunk_markdown_with_chonkie`.
The existing function exports in `services/__init__.py` remain available.

## Useful Development Commands

Hybrid retrieval now reranks RRF candidates locally with FlashRank's
`ms-marco-TinyBERT-L-2-v2` cross-encoder. A Top-5 request reranks up to 20 fused
candidates against the original question, then returns five original passages.
Larger requests use up to 50 reranking candidates. Dense-only and sparse-only
diagnostic modes retain their original ranking. `rrf_score` remains the fusion
score; `rerank_score` is separate. The retrieval response and Agent search result
include `reranking.status`, including explicit fallback when weights are missing,
the ranker is busy, or scoring fails. Source texts and authorized scope are retained.

Expansion selects up to eight distinct document-backed concepts by semantic and
English full-text relevance to the original question, rather than concept ID order.
It uses existing concept embeddings and one query embedding; unavailable embeddings
fall back to lexical relevance. Only ready, nondeleted documents in the authorized
project are eligible. Concept hints still share a 4,000-byte prompt budget; the
existing single LLM expansion call returns at most five English terms.

The local reranker adds no online generation calls. Its default model targets
English relevance; query/passage pairs are tokenized up to 512 tokens for scoring,
while returned source text is preserved in full. Relevance improvement must still
be measured on held-out questions.

Docker builds install and preload the default weights. For a native backend, or
after choosing the supported `ms-marco-MiniLM-L-12-v2` alternative, install backend
requirements and run from `backend/`:

```text
python -m app.services.rag.reranker_service
```

Set `RERANKER_CACHE_DIR` to a writable model cache path for native execution.
`RERANKER_ENABLED=false` restores RRF-only Hybrid ordering. Model downloads happen
only during explicit setup/build, never during a Chat request. Keep reranker settings
identical across A/C/D when evaluating Expansion/Grader; previous reports describe
the earlier pipeline and must not be presented as results for this implementation.

Dense-only retrieval fails explicitly (HTTP 503 with `dense_embedding_unavailable`
or `dense_search_unavailable`) when its embedding/vector query fails; it never
substitutes keyword hits under a Dense label. A successful query with no matches
still returns an empty result normally. Expansion checks its budget before any
embedding/concept lookup, and recoverable concept lookup failures fall back to the
original query. Cancellation and access failures still terminate the request.
Structured Expansion, Grader and Verification replies reject duplicate JSON keys
and non-finite values. Evaluation summaries report reranker applied/fallback rates,
reasons, disabled/skipped/unrecorded states and missing observations separately;
groups containing both applied and fallback calls are explicitly marked as mixed.

```text
make run             Start all services with Docker
make stop            Stop all Docker containers (keeps volume data)
make dev-deps        Start only DB, Redis, and S3 storage in Docker
make dev-backend     Run FastAPI locally with uvicorn
make dev-frontend    Run Vite frontend locally
make dev-stop        Stop the background dev-deps containers
make test            Run both backend and frontend test suites
make test-backend    Run pytest in backend container
make test-frontend   Run vitest for frontend
make db              Open PostgreSQL psql shell
make redis           Open Redis CLI
```

