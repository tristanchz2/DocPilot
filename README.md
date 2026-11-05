# ExpertAgent — ELEC5623 Group 5

ExpertAgent is a multi-expert knowledge assistant built with a React (Vite) frontend, a FastAPI backend, PostgreSQL with pgvector for embeddings/vector search, Redis for cache and message handling, and S3-compatible storage (RustFS) for file persistence. It supports document ingestion and preprocessing into Markdown—converting PDF and Office files (`.docx`, `.pptx`, `.xlsx`, plus legacy `.doc`, `.ppt`, `.xls` via LibreOffice + Docling) and offering `llm-markdown`, `markdown-original`, or `docling` preprocessing for `.md`, `.markdown`, and `.txt` files—before chunking and vector indexing.

---

## Getting Started

**Basic, Academic, and Requirement** chat use LangGraph agents with native tool
calling; only `enterprise` projects (or when `AGENTS_ENABLED=false`) dispatch directly
through the routed `document_chat_service` path. Choose a tool-capable chat model in
Settings. All agents run optional concept-guided query expansion, retrieve project
evidence before their first model call, grade retrieval coverage (with at most one
focused follow-up search), and run post-generation answer verification with bounded
revision. Academic inspects learning progress, diagnoses saved Flashcard/Quiz/Assessment
mistakes and recent review attempts (`list_mistakes`, `get_review_attempts`) via the
`review-mistakes` skill, and generates source-checked **unsaved practice drafts** (the
Study panel still creates saved exercises). Requirement inspects confirmed requirements
and applicable rules (`list_requirements`, `read_requirement`, `rules_for_requirement`)
with clickable requirement citations. Chat displays live Thinking activity, retains
expandable execution steps, renders Markdown answers alongside chunk evidence and
retrieval scores, and offers on-demand general-knowledge supplements via **Explore
related knowledge**. Answer prompts always respond in **English** (translating
non-English source content while preserving exact filenames, citation identifiers, and
code). Activity is request-local, not a persistent checkpoint.

Technical documentation:
- [LangGraph Agents Guide](docs/langgraph-agents.md) — architecture, tools, configuration, budgets, testing, and limitations
- [Agentic Retrieval Guide](docs/agentic-retrieval.md) — concept-guided query expansion, retrieval grading, contextual embeddings, and shared model transport
- [Verification Agent & Thinking Guide](docs/verification-agent.md) — answer verification, bounded revision, Thinking steps, and related-knowledge expansion
- [Backend Complete Guide](docs/backend-complete-guide.md) — end-to-end backend architecture, services, repositories, and data flows
- [Requirement Rule Matching Guide](docs/requirement-rule-matching.md) — requirement extraction, rule matching, and overrides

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
# or: cp -n .env.example .env && cd frontend && npm ci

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

The project uses [Docling](https://github.com/docling-project/docling-serve) as an external service to parse and convert complex document formats (PDF, Word `.docx`, PowerPoint `.pptx`, Excel `.xlsx`, plus legacy `.doc`, `.ppt`, `.xls` pre-converted via LibreOffice before Docling) into structured Markdown for chunking and embedding. Plain text and Markdown uploads (`.md`, `.markdown`, `.txt`) support `llm-markdown` (default), `markdown-original`, or `docling` preprocessing.

### 1. Install & Run Docling

You can run `docling-serve` using either Python or Docker:

* **Via pip (Python):**
  ```bash
  pip install docling-serve
  docling-serve run --port 5001
  ```

* **Via Docker:**
  ```bash
  docker run -d -p 5001:5001 --name docling-serve quay.io/ds4sd/docling-serve:latest
  ```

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

You can verify the Docling connection status under **Settings → Pre-processing** in the web interface, via `GET /api/settings/preprocessors`, or by querying Docling's own health endpoint (`http://localhost:5001/health`). Note that the backend `/api/health` endpoint checks `database`, `redis`, and `storage`.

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
`from app.services.rag.chunking_service import chunk_markdown`.
The existing function exports in `services/__init__.py` remain available.

## Useful Development Commands

```text
make run             Start all services with Docker
make stop            Stop all Docker containers (keeps volume data)
make dev-deps        Start only DB, Redis, and S3 storage in Docker
make dev-backend     Run FastAPI locally with uvicorn
make dev-frontend    Run Vite frontend locally
make dev-stop        Stop the background dev-deps containers
make health          Check backend /api/health (database, redis, storage)
make test            Run both backend and frontend test suites
make test-unit       Run offline backend unit tests without model or DB services
make test-backend    Run pytest across tests/ and unit_tests/ in backend container (uses disposable elec5623_test DB)
make test-frontend   Run vitest for frontend
make db              Open PostgreSQL psql shell
make redis           Open Redis CLI
```

