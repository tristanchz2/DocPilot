# ExpertAgent — ELEC5623 Group 5

ExpertAgent is a multi-expert knowledge assistant built with a React (Vite) frontend, a FastAPI backend, PostgreSQL with pgvector for embeddings/vector search, Redis for cache and message handling, and S3-compatible storage (RustFS) for file persistence. It supports document ingestion and preprocessing into Markdown using Docling before chunking and vector indexing.

---

## Getting Started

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

You can verify the connection status under **Settings → Pre-processing** in the web interface or via the health endpoint.

---

## Study Concepts

After a file has been chunked and embedded, the backend extracts the key concepts it teaches and links each one to the chunks it appears in. Concepts are shared across the files of a project: the same concept in two lectures is one row with two sources. Quiz, flashcard and mind-map generation build on this table.

* Extraction uses the chat model from **Settings → LLM**. Chunks are sent in batches of about `CONCEPT_BATCH_CHARS` characters (default 12,000), one model call per batch. The model has to return JSON that names the chunks each concept comes from; concepts that don't point at a chunk are dropped, so every concept can be traced back to a passage.
* If the model can't be reached, or doesn't return usable JSON twice in a row, the file fails at the `concepts` stage with the reason and can be retried from the file card.
* Deleting a file removes the concepts that only it mentioned.

```text
GET /api/projects/{project_id}/concepts                      Concepts ranked by how many chunks mention them, with the files they appear in
GET /api/projects/{project_id}/concepts/{concept_id}/chunks  The passages a concept was extracted from
```

### Flashcards and quizzes

The **Study** panel next to the chat generates flashcards and multiple-choice questions from the concepts. Each item is generated from the passages its concept was extracted from and keeps those passages as its sources, so the answer side of a card and the explanation of a question can be checked against the file.

* Without a concept selection, generation picks the concepts with the fewest items of that kind first, then the ones mentioned most often, so repeated generation spreads over the material instead of repeating the same topic. Existing items for a concept are sent to the model so it doesn't repeat them.
* Quiz answers are graded on the server: the item list never includes the correct option or the explanation, and both come back only after an answer is submitted. Flashcards are self-rated (`again`, `hard`, `good`, `easy`); `good` and `easy` count as correct.
* Every generated item is checked by a second model call against the passages it cites: a quiz answer must be correct and its distractors wrong according to the passages, a card's back must be supported by them. Items that fail are dropped and the response reports how many (`dropped`); items that pass carry `verified: true` and a one-sentence `verification` the UI shows next to the answer. If the check itself fails, the items are kept unverified and `checked` is `false`. `STUDY_VERIFY=false` turns the check off.
* Without a concept selection, generation turns to the concepts that need it most: mastery under 50% first, then never-practised ones, then 50–79%, then the rest; within a band, the concepts with the fewest items of that kind and the most passages come first. The Study panel's **Focus** row lists the three weakest concepts and how many were never practised; a chip generates for that concept alone.
* Every answer is stored. `GET …/study/progress` reports attempts, correct answers and a mastery score per concept (share of the last five answers that were correct).
* `POST …/study/concepts/{concept_id}/review` explains the pattern behind a concept's wrong answers (which option was chosen against which was right, cards rated again/hard) from its passages, in plain text. The result is stored and reused until the concept has new answers; `{"force": true}` regenerates it. The concept drawer on the mind map shows it under **Where you go wrong**.
* Any card or question can be starred, and a question answered wrongly can be added to the mistakes list; both are flags on the item (`starred`, `mistake`) and the panel filters by them. Finishing a round of cards or questions offers another round of the same size.
* Deleting a file removes the items whose sources all came from it. Removing an item removes its answer history.

```text
POST   /api/projects/{project_id}/study/generate               {"kind": "flashcard" | "quiz", "count": 1-20, "concept_ids": [...]?} → {"items", "dropped", "checked"}
GET    /api/projects/{project_id}/study/concepts/{concept_id}/review   The stored explanation of the concept's wrong answers, 404 if none
POST   /api/projects/{project_id}/study/concepts/{concept_id}/review  {"force": bool?} → generates (or reuses) the explanation
GET    /api/projects/{project_id}/study/items                  All items with their sources and answer statistics
PATCH  /api/projects/{project_id}/study/items/{item_id}        {"starred": bool?, "mistake": bool?}
DELETE /api/projects/{project_id}/study/items/{item_id}
POST   /api/projects/{project_id}/study/items/{item_id}/attempts  {"selected": index} for quizzes, {"rating": "..."} for flashcards
GET    /api/projects/{project_id}/study/progress               Per-concept practice statistics and mastery
```

Generation sends concept batches of about `STUDY_BATCH_CHARS` characters (default 12,000) per model call and asks the model once more if a reply isn't usable JSON; after that the request fails with the reason.

### Concept map

The **Mind Map** view (`/projects/{id}/map`) draws the project's concepts as a tree in one of two structures:

* **By topic** (default once the concepts have been organised): the project at the root, the model's topics underneath, and inside each topic the concepts nested under the concept they belong to, up to three levels deep. Concepts the model didn't place sit under **Unsorted**.
* **By file**: one branch per file with the file's concepts as leaves. A concept that appears in several files sits under the first one and is joined to the others with a dashed link.

Organising happens automatically after every file finishes processing (one chat-model call with every concept's name and description; a failure only logs a warning) and on demand with **Organise** / `POST /api/projects/{project_id}/concepts/organise`, which replaces the previous topics. The result is stored on the concepts themselves (`topic_id`, `parent_id`, `position`) plus a `concept_topics` table, read through `GET /api/projects/{project_id}/concepts/topics`.

Leaves are coloured by mastery from the progress endpoint (not practised, under 50%, 50–79%, 80% or more) and always show the percentage, so the colour never carries the meaning alone. Clicking a topic, file or a concept's round toggle folds that branch; clicking a concept opens a drawer with its description, the passages it came from and a study panel scoped to that concept, so flashcards and questions can be generated and answered for it without leaving the map.

---

## Useful Development Commands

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

