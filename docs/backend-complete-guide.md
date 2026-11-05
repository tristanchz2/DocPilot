# Backend Complete Technical Guide: Architecture, File-by-File Implementation, and Maintenance Reference

This document provides a complete architectural and file-by-file engineering reference for the workspace `backend/`, covering the **Basic / Academic / Requirement** LangGraph Agents, mandatory initial RAG retrieval, retrieval evidence grading with bounded follow-up search, post-generation support verification with bounded revision, context-aware adaptive Markdown chunking and index rebuilding, requirement engineering (FR-centric workflow and LangGraph rule matching), academic mock assessments and the unified Mistake Center, Markdown table restoration and chart generation, and NDJSON real-time execution progress streaming. All narrative chapters and the auto-extracted source reference appendix are verified against the workspace source tree as of **2026-11-06**, covering **216** runtime, configuration, and test files (plus a boundary note on pending drafts under `specifications/`), **16** HTTP router modules, **89** HTTP route declarations, and **27** database tables (25 defined in `backend/database/init.sql` plus `study_review_events` and `mistake_review_status` created during startup in `backend/app/database.py`). It is written for developers who need to understand, maintain, defend, or extend the system.

Companion deep-dive documents in `docs/` can be read alongside this guide: [LangGraph Agents](langgraph-agents.md), [Agentic Retrieval](agentic-retrieval.md), [Verification Agent](verification-agent.md), [Document Chat](document-chat.md), [Document Hierarchy](document-hierarchy.md), [Requirement Rule Matching](requirement-rule-matching.md), and [FR-Centric Requirement Redesign](requirement-fr-centric-redesign.md). Runtime artifacts such as `__pycache__`, `.pytest_cache`, and `.pyc` files are excluded; actual `.env` values and credentials are never reproduced here. Every statement about "current behavior" describes the checked-in source code in this workspace rather than live deployment state or unverified model accuracy guarantees.

The guide progresses from system-level capabilities and execution pipelines to data/SQL schema relationships, file-by-file walkthroughs of every module, operational boundaries, the AST/SQL auto-extracted reference index, and deep-dive control-flow analyses. Relative links jump directly to files in the repository, while Section 12 provides complete symbol, route, schema, table, and test indices.

## Reading Guide

1. [System Capabilities and Technology Stack](#1-system-capabilities-and-technology-stack)
2. [Execution Pipelines and Data Model](#2-execution-pipelines-and-data-model)
3. [Root Configuration, Database, Repositories, and Application Entry](#3-root-configuration-database-repositories-and-application-entry)
4. [Core Shared Mechanisms](#4-core-shared-mechanisms)
5. [HTTP Routers File-by-File Reference](#5-http-routers-file-by-file-reference)
6. [Pydantic Schemas File-by-File Reference](#6-pydantic-schemas-file-by-file-reference)
7. [LangGraph Agents File-by-File Reference](#7-langgraph-agents-file-by-file-reference)
8. [Domain Services File-by-File Reference](#8-domain-services-file-by-file-reference)
9. [Preprocessing Subsystem File-by-File Reference](#9-preprocessing-subsystem-file-by-file-reference)
10. [Tests and Verification Scripts File-by-File Reference](#10-tests-and-verification-scripts-file-by-file-reference)
11. [Configuration, Deployment, Troubleshooting, and Boundaries](#11-configuration-deployment-troubleshooting-and-boundaries)
12. [Auto-Extracted Source Reference Appendix](#12-auto-extracted-source-reference-appendix)
13. [LangGraph Topology and End-to-End Request Lifecycle](#13-langgraph-topology-and-end-to-end-request-lifecycle)
14. [Context Compaction and Admission Budgets](#14-context-compaction-and-admission-budgets)
15. [Expert Dispatch and Academic Skill Mechanism](#15-expert-dispatch-and-academic-skill-mechanism)
16. [Maintenance and Verification Guide](#16-maintenance-and-verification-guide)

## 1. System Capabilities and Technology Stack

### 1.1 Product Capabilities and Core Domain Entities

The backend implements a multi-expert knowledge assistant strictly isolated by user and project. Users register, sign in, create projects bound to an expert mode (`basic`, `academic`, `requirement`, or `enterprise`), and upload course materials or software specification documents. The ingestion pipeline converts uploaded files into normalized Markdown, splits them with a pure-Python 3-tier adaptive chunker, generates batched per-chunk contextual summaries and context-enriched embeddings, and extracts either course concepts or software requirements according to the project's expert mode. Users can run hybrid search, inspect document tables and generate charts, or converse with project knowledge through **3 LangGraph expert agents** (`basic`, `academic`, and `requirement`; only `enterprise` or `AGENTS_ENABLED=false` uses direct `document_chat_service` routing). The Academic domain further provides hierarchical concept trees, persisted practice items (Flashcards and Quizzes), timed/graded mock Assessments, targeted mistake explanations, and a unified Mistake Center. The Requirement domain provides Functional Requirement (FR) draft review and confirmation, rule matching (mapping NFRs, business rules, and constraints onto FRs), pairwise duplicate/refinement/contradiction analysis, deterministic wording lint hints, and traceability matrix exports.

Key domain entities and their exact boundaries are summarized below:

| Entity | Meaning in This Codebase | Must Not Be Confused With |
|---|---|---|
| Project | Ownership, document scope, and expert-mode boundary belonging to a single user | A filesystem directory or a persistent LangGraph instance |
| Collection | User-defined folder/tag grouping multiple projects for navigation | A cross-project merged retrieval index |
| Document | Metadata, upload channel (`requirements` vs `supporting`), stage status, and soft-delete state of an uploaded file | Raw file bytes in S3/local storage vs normalized Markdown text |
| Chunk | Adaptive text segment carrying heading breadcrumbs (`context_header`), per-chunk `summary`, and embedding provenance | A PDF page or a whole document section; chunks may include bounded overlap and synthetic table headers |
| Concept / Topic | Normalized, project-deduplicated course knowledge node and its topic-tree grouping in Academic projects | Arbitrary ad-hoc labels invented during a chat turn |
| Study Item | Persisted flashcard or four-option quiz item with source verification and review timestamps | Unsaved `draft_practice` items generated by the Academic Agent (`saved=false`) |
| Assessment | Multi-section mock exam generated from a blueprint or uploaded past paper (`mcq`, `true_false`, `short`, `long`) | Single-question immediate-feedback Study Items |
| Mistake | Unified record of missed Flashcards/Quizzes and non-full-mark graded Assessment questions with manual `review_status` | Concept mastery scores (`review_status` is a manual workflow state, not mastery) |
| Requirement / FR / Rule | Specification statement in Requirement projects: Functional Requirements (`functional`, extracted as drafts until confirmed) vs Rules (`non_functional`, `business_rule`, `constraint`, trusted upon extraction) | Unconfirmed draft FRs, which are excluded from rule matching and Requirement Agent lookups |
| RequirementLink / RequirementRule / Override | Pairwise duplicate/refinement/contradiction link, scoped or global FR-to-rule applicability edge, and per-FR global-rule exemption (`dismissed`) | Unreviewed model suggestions prior to engineer resolution (`resolution` / `status`) |
| Table / Chart | Reconstructed Markdown table from ready document chunks and validated chart specification (`bar`, `grouped_bar`, `line`, `stat`) | Model-fabricated data points; chart series values are parsed deterministically from table cells |
| Agent | Controlled LangGraph executor looping between model decisions and expert-allowlisted tools | Background ingestion or post-analysis state graphs (`POST_ANALYSIS_GRAPH`), which run outside chat |

### 1.2 Technology Stack

| Component | Current Role | Location and Engineering Implications |
|---|---|---|
| Python 3.12 container image | Backend runtime environment | `backend/Dockerfile` uses `python:3.12-slim`; local development supports compatible Python 3.12+ environments |
| FastAPI / Starlette / Uvicorn | HTTP routing, dependency injection, ASGI middleware, in-process background tasks, NDJSON streaming | `main.py`, `routers/`, `agent_progress.py`; synchronous handlers run in threadpools or inside `execute_cancellable` |
| Pydantic v2 | HTTP request/response contracts, strict tool schemas (`strict=True`), retrieval grading and verification validation | `schemas/`, `agents/tools/`; strictness varies intentionally between public HTTP forms and model tool boundaries |
| psycopg 3 | PostgreSQL connections, parameterized SQL, transactions, and query cancellation registration | `database.py`, `repositories/`; uses `dict_row` directly without SQLAlchemy ORM or a persistent connection pool |
| PostgreSQL 16 + pgvector | Relational storage, JSONB payloads, cosine vector distance (`<=>`), English FTS (`tsvector`/GIN), and guarded HNSW indexing | `database/init.sql`, `repositories/retrieval.py`; enforces scope filtering before candidate ranking and deterministic RRF fusion |
| Pure-Python 3-tier adaptive chunker | Markdown structure profiling, heading breadcrumbs, multilingual heuristic boundaries, protected code/table recursive splitting, semantic overlap | `services/rag/chunker/*` and `chunking_service.py`; completely replaces the removed external `chonkie` library |
| FlashRank `0.2.10` | Optional local cross-encoder passage reranking (default `ms-marco-TinyBERT-L-2-v2`) | `reranker_backend.py`, `reranker_service.py`; weights must be warmed up explicitly and are never downloaded during chat |
| LangGraph `1.2.16` | Chat agent loop (`agent` <-> `tools`), post-analysis pipeline (`organise -> link -> match`), and rule matching (`triage -> recall -> judge -> persist`) | `agents/graph.py`, `analysis_service.py`, `requirement_rule_service.py` |
| Ollama / OpenAI-compatible HTTP | Chat completions, native tool calling, structured JSON extraction, per-chunk summaries, and embeddings | Protocol adapters in `agents/model.py`, `chat_protocol.py`, `llm_service.py`, and `embedding_service.py` |
| Unified HTTP model boundary (`httpx` / `urllib`) | Enforces 2 MiB response caps, monotonic deadlines, concurrency semaphores, and client-disconnect cancellation | `services/llm/model_transport.py` delegates to `CURRENT_TRANSPORT.call_json` (`httpx` streaming) inside `execute_cancellable` and falls back to deadline-bounded `urllib` outside it |
| Docling Serve + LibreOffice headless | Asynchronous HTTP PDF/Office-to-Markdown conversion; headless `.doc/.ppt/.xls` container upgrades | `services/preprocessing/docling.py` and `legacy_office.py` |
| boto3 / S3-compatible storage | Raw upload storage, download, and deletion (RustFS/MinIO) or explicit local directory storage | `services/documents/storage_service.py`; S3 outages fail closed without silently writing to local disk |
| pwdlib (Argon2) + PyJWT | Password hashing and signed HS256 session cookies (`smtplib` and `email_service.py` have been removed) | `auth.py`, `dependencies.py`, `routers/auth.py` |
| Redis | Connectivity probe in `/api/health` | `routers/health.py`; not currently used as a task queue or session cache |
| pytest / unittest / MockTransport | 32 HTTP+PostgreSQL integration suites and 29 offline unit/protocol files | `pytest.ini` collects both `tests` and `unit_tests` (`test_*.py` and `*_tests.py`) |

### 1.3 Architectural Layering

```mermaid
flowchart TD
    Client[Frontend or HTTP Client] --> Main[main.py / ASGI Middleware]
    Main --> Router[routers: 16 HTTP Router Modules and Auth]
    Router --> Schema[schemas: Request, Response, and Audit Contracts]
    Router --> Ingestion[ingestion_service / analysis_service]
    Router --> Service[services: RAG / Academic / Requirements / Visualization]
    Router --> Runtime[agents/runtime.py: Basic / Academic / Requirement]
    Runtime --> Graph[LangGraph: agent and tools Loop + Verification]
    Graph --> Tool[Expert-Allowlisted Tools]
    Tool --> Service
    Ingestion --> Service
    Service --> Repo[repositories + database.py Parameterized SQL]
    Tool --> Repo
    Repo --> PG[(PostgreSQL + pgvector: 27 Tables)]
    Service --> Storage[S3 / RustFS or Local File Storage]
    Service --> Converter[Docling Serve / LibreOffice]
    Service --> Transport[model_transport.py / cancellable_chat_service.py]
    Graph --> Transport
    Transport --> Model[User-Configured Ollama / OpenAI-Compatible Endpoints]
```

Key architectural boundaries have been cleanly modularized: document ingestion and post-upload orchestration live in `services/documents/ingestion_service.py` and `services/analysis_service.py` rather than inside HTTP routers; document lifecycle, chunk storage, embedding provenance, and hybrid retrieval SQL live in `app/repositories/` (re-exported with bound connection factories through `database.py`); and chat, summary, and embedding HTTP calls share `services/llm/model_transport.py`. Account, learning, assessment, and requirement SQL remain consolidated in `database.py`, so maintainers should trace actual call edges when modifying cross-domain transactions.

## 2. Execution Pipelines and Data Model

### 2.1 Startup and Authentication Flow

When Uvicorn loads `app.main:app`, importing `app/__init__.py` runs idempotent `setup_logging()` immediately so non-ASGI processes (workers, scripts, tests) also emit structured logs. FastAPI's `lifespan` then executes `setup_logging()`, `initialize_database()` (creating tables and applying idempotent `ALTER TABLE` upgrades), and `fail_interrupted_documents()` (marking any documents stranded in `processing` during a previous shutdown as `failed`). Incoming requests pass through the 51 MiB `RequestSizeLimit` ASGI middleware and `CORSMiddleware`; protected routes resolve `Depends(current_user)` by reading the `knowledge_hub_session` cookie, decoding the HS256 JWT (`sub`, `iat`, `exp`), and querying PostgreSQL to confirm the user exists and has `is_active = TRUE`.

Authentication no longer depends on SMTP or email verification codes (the legacy `email_service.py` module has been deleted):
- `POST /api/auth/register` validates email uniqueness and password complexity, then immediately inserts a user row with `is_verified = TRUE` so the account can sign in right away.
- `POST /api/auth/login` verifies `is_active` and the Argon2 password hash, issuing a 12-hour session cookie by default (no `max_age`) or a 30-day persistent cookie when `remember=True`.
- `POST /api/auth/reset-password` resets the password hash directly by registered email address without requiring an email code or token, while `verify-email` and `forgot-password` remain lightweight compatibility endpoints. Sign-out deletes the browser cookie without a server-side JWT revocation list.

### 2.2 Document Upload and Knowledge Ingestion Pipeline

Uploads and retries enter through `routers/documents.py` and run asynchronously inside FastAPI `BackgroundTasks` via `services/documents/ingestion_service.py` and `services/analysis_service.py`. Processing advances strictly through `preprocessing -> chunking -> summary -> embedding -> concepts/requirements -> completed`:

```mermaid
sequenceDiagram
    participant U as Client
    participant R as documents Router
    participant S as Raw Storage (S3/Local)
    participant I as ingestion_service
    participant A as analysis_service
    participant D as PostgreSQL
    participant M as Conversion and Model Services
    U->>R: POST /documents (file + category)
    R->>R: Verify project ownership, 50 MiB file cap, and category
    R->>S: Upload raw file bytes
    R->>D: Insert document with status=processing, stage=preprocessing
    R-->>U: 201 Created + initial DocumentResponse
    R->>I: BackgroundTasks: process_document_in_background
    I->>M: Stage 1 preprocessing (LibreOffice upgrade / Docling / LLM Markdown)
    I->>D: Optionally persist versioned document_fulltexts
    I->>I: Stage 2 chunking (3-tier adaptive chunker + locate_chunks)
    I->>M: Stage 3 summary (batched per-chunk contextual summaries)
    I->>M: Stage 4 embedding ([Context] summary + context_header + chunk body)
    I->>D: Insert document_chunks (with embedding_profile / status / input_hash)
    I->>A: Stage 5 concepts (Academic) or requirements (Requirement, by category)
    A->>D: Save concepts or requirements (FRs as drafts, Rules as confirmed)
    I->>D: Stage 6 Mark status=ready, stage=completed
    I->>A: after_analysis LangGraph: organise -> link -> match (when project is idle)
```

Critical implementation behaviors:
1. **Batched Per-Chunk Contextual Summaries (`document_chunks.summary`)**: During the `summary` stage, `check_llm_configured` verifies chat model availability (failing the stage immediately if unconfigured), and `summary_service.generate_chunk_summaries` generates short, pronoun-disambiguating contextual summaries for each chunk in batches (budgeted at ~10% of each chunk's estimated token count) rather than a single whole-document `project_documents.summary`. If summary generation raises an error midway, empty summaries are used so embedding can proceed.
2. **Contextual Embedding Inputs and Provenance**: During `embedding`, `core/embedding_input.py` (`build_embedding_input`) concatenates the non-empty chunk summary prefixed by a bracketed `[Context]` tag (stored literally with CJK lenticular brackets in the `chunk-context-header-body-v1` wire format), the heading breadcrumb `context_header`, and the chunk body separated by blank lines. `save_document_chunks` persists `embedding_profile` (provider, model, SHA-256 endpoint hash, vector dimension, and `input_strategy`), `embedding_status` (`ready`, `failed`, or `unknown`), and `embedding_input_hash`. When users switch embedding models, `/embedding-index` inspects compatibility and `/embedding-index/rebuild` atomically replaces chunk vectors in place without re-running preprocessing or domain extraction.
3. **Expert- and Channel-Aware Extraction plus Post-Analysis**: `Academic` projects run the `concepts` stage to extract and embed deduplicated concepts; `Requirement` projects inspect the upload `category` (`requirements` extracts both FRs and rules, whereas `supporting` extracts only `non_functional`, `business_rule`, and `constraint` items without creating FRs) and store extracted `functional` requirements as unconfirmed drafts alongside pre-confirmed rules. Finally, `process_document_in_background` invokes `after_analysis` (`START -> organise -> link -> match -> END`), which waits until zero documents in the project remain in `processing` before organizing the concept tree or running requirement link analysis and rule matching.

### 2.3 Hybrid Retrieval and Reranking

Retrieval is coordinated by `services/rag/retrieval_service.py` and `repositories/retrieval.py` over ready, completed, non-soft-deleted (`deleted_at IS NULL`) documents owned by `(user_id, project_id)` (and optionally restricted to `document_ids` inside the candidate SQL):

1. **Contextual `embedding_profile` Compatibility Check (Dense Branch)**: Query embeddings optionally include `expansion_terms`. Before running vector search, `repositories/retrieval.py` inspects how many scoped chunks have `embedding_status = 'ready'` and match the active `query_profile` and vector dimension: partial coverage appends an `embedding_reindex_required` warning, while zero compatible chunks disables the dense branch (`branch_status['dense'] = 'unavailable'`) rather than comparing incompatible vector spaces.
2. **Identifier- and Context-Aware Full-Text Search (Sparse Branch)**: `core/sparse_search.py` extracts up to 24 non-stopword English tokens and technical identifiers (preserving `/`, `_`, `.`, `-` connectors) from the query and expansion terms, building a parameterized `to_tsquery('english', ...)` ranked via `ts_rank_cd` over `content || ' ' || COALESCE(context_header, '') || ' ' || COALESCE(summary, '')` (`sparse_search.py` also provides `sparse_features` and `sparse_score_sql` with phrase and identifier-anchor boosts).
3. **Deterministic RRF Fusion Without Zero-Score Fallbacks**: Candidate pools (up to `max(limit * 5, 40)` per branch) are fused via Reciprocal Rank Fusion:
   ```text
   rrf_score = dense_weight / (rrf_k + dense_rank)
             + sparse_weight / (rrf_k + sparse_rank)
   ```
   Unlike legacy implementations, `repositories/retrieval.py` **never falls back to returning unranked early document chunks with zero scores**. If every requested retrieval branch is unavailable or errors out, it raises `RetrievalSearchError`, which `retrieval_service.py` translates into `RetrievalResponse(success=False, status='failed')`. When branches execute cleanly with zero matches, `chunks=[]` and `status='empty'` are returned.
4. **FlashRank Cross-Encoder Reranking**: When `RERANKER_ENABLED=true`, retrieval fetches `min(100, max(20, top_k * 4))` RRF candidates and scores original chunk bodies through the locally cached `FlashRank` cross-encoder (`reranker_service.py`), validating bijective candidate indices and finite scores before attaching `rerank_score` and `rerank_rank`. Missing weights or invalid outputs preserve the RRF order and emit a `reranker_unavailable` warning.

### 2.4 Agent Chat and the System-Wide English-Only Output Rule

When `AGENTS_ENABLED=true` and `projects.expert` is `basic`, `academic`, or `requirement`, `POST /api/projects/{project_id}/chat` dispatches to the LangGraph agent runtime (`enterprise` or `AGENTS_ENABLED=false` routes to `document_chat_service.execute_project_chat`):

```mermaid
flowchart LR
    START --> agent[agent: Grader / Follow-up Injection / Decision and Answer]
    agent -->|has tool_calls| tools[tools: Strict Validation, Cache, and Budget Admission]
    tools --> agent
    agent -->|no tool_calls| END
```

Key runtime properties (see Section 13 for full lifecycle diagrams):
- **Query Expansion and Mandatory Initial Retrieval**: Before invoking the graph, `runtime.py` optionally runs concept-grounded `expand_query` (up to 5 English terms) and executes a mandatory server-injected `search_knowledge(top_k=5)` call via `execute_tools`. Retrieval errors abort the request before answer generation; empty hits proceed so the agent can explicitly report insufficient project evidence.
- **Retrieval Grading and One Server-Injected Follow-up**: During normal `answer` turns, `call_model` runs `grade_retrieval` (at most twice per request, cached by SHA-256 fingerprint). If coverage is `partial` or `insufficient` with a valid non-duplicate `suggested_query`, the server directly injects at most one follow-up `search_knowledge(top_k=5)` call preserving the original question and `document_ids` scope.
- **Two-Phase `decision` (`READY`) / `answer` Model Calls**: Exploratory turns first invoke the model in `decision` phase (`1024` max output tokens) with tool schemas, instructing it to either emit tool calls or reply `READY`. When no `tool_calls` are returned (`ready_to_answer`), `call_model` immediately runs a tool-free `answer` call (`4096` max output tokens) to write the full response.
- **Post-Answer Verification and Bounded Revision**: After the main graph exits, `agents/verification.py` checks claim-level support against `ctx.sources` without tools. Actionable `partially_supported` or `contradicted` verdicts trigger at most `VERIFICATION_MAX_REVISIONS` (default `1`) tool-free JSON revision passes in the original expert context followed by re-verification. See [Verification Agent](verification-agent.md).
- **Mandatory English-Only Output Rule**: Prompts across the Agent shared instructions (`experts/base.py`), legacy RAG (`rag_service.py`), direct and hierarchical fulltext chat (`document_chat_service.py`, `hierarchical_document_service.py`), study generation/review, and knowledge expansion (`knowledge_expansion_service.py`) strictly enforce **English-only output**—even if the user asks in another language or explicitly requests non-English output, source facts are translated into English while preserving exact filenames, citation identifiers (`[filename | Chunk #index]`, `[FR-3]`), and code literals. (Note: the standalone `/api/projects/{project_id}/requirements/ask` analyst endpoint still replies in plain text matching the question's language.)
- **NDJSON `Thinking` Progress with Bounded Previews and `/chat/expand`**: Clients sending `Accept: application/x-ndjson` receive live `progress` events across `retrieval`, `expansion`, `grading`, `model`, `tool`, `verification`, and `validation` stages, including bounded JSON-safe `request` and `response` previews (`agent_progress.py`). Separately, `POST /api/projects/{project_id}/chat/expand` generates an explicit general-knowledge learning supplement tagged with `basis="model_general_knowledge"` and `web_verified=False`.

### 2.5 Normalized Fulltext and Hierarchical Long-Document Answering

Whole-document QA relies on `document_fulltexts` records saved during ingestion (containing a UUID `version`, UTF-8 `sha256`, `completeness` flag, and per-chunk character `source_ranges`). Because the adaptive chunker produces overlapping chunks and prepends synthetic table headers on multi-chunk Markdown tables, `fulltext_service.py` validates monotonic non-regressing spans (`previous_start <= start < end <= len(markdown)` and `end >= previous_end`) and permits a leading Markdown table header prefix only when its exact lines appear earlier in `markdown[:start]`.

Documents that fit within `ModelLimits` use `fulltext_direct`; longer documents on eligible overview/synthesis questions (when `DOCUMENT_HIERARCHY_ENABLED=true`) are partitioned into contiguous, gap-free structural groups by `document_structure_service.py`, pre-checked against `JobBudget`, summarized recursively by `hierarchical_document_service.py` with up to 3 bounded literal quote readbacks (`selected_readback`), and answered in English. See [Document Chat](document-chat.md) and [Document Hierarchy](document-hierarchy.md).

### 2.6 Academic Learning, Mock Assessments, and Requirement Engineering Pipelines

- **Academic Study Items, Mock Assessments, and Unified Mistake Center**:
  - `study_service.py` handles concept selection, batched Flashcard/Quiz generation, deduplication, independent source verification (`verify_items`, supporting targeted single-question correction and partial-batch refills), quiz answer redaction (`public_payload`), 5-attempt rolling `mastery_score`, and item review tracking (`reviewed_at` plus `study_review_events`).
  - `assessment_service.py` parses uploaded past exam papers into structured blueprints (`/study/assessments/template`) or accepts custom blueprints to generate multi-section mock exams (`mcq`, `true_false`, `short`, `long`), persists in-progress answers with a 30-second late-submission grace window, and combines deterministic objective grading with batched rubric/key-point LLM marking for written answers.
  - `mistake_service.py` unions incorrect Flashcard/Quiz attempts from `study_attempts` with submitted/marked Assessment questions scoring below full marks, left-joining `mistake_review_status` so each `(project_id, user_id, source, attempt_id, question_id)` carries an independent workflow state (`not_reviewed`, `in_progress`, `reviewed`) shared by the UI Mistake Center and the Academic Agent's `review-mistakes` skill.
- **Requirement Engineering (FR-Centric Redesign and Rule Matching)**:
  - Extraction classifies statements into `functional`, `non_functional`, `business_rule`, `constraint`, and `other`. Functional requirements land in `/frs` as unconfirmed drafts (`confirmed_at IS NULL`) for human editing, deletion, or confirmation (`POST /frs/confirm`), whereas rules are confirmed immediately.
  - Confirmed items feed two analytical workflows: `requirement_link_service.py` combines vector ANN neighbors and lexical overlap to classify pairwise `duplicate`, `refinement`, and `contradiction` links (plus deterministic numeric/parameter conflict detection and targeted LLM FR-vs-rule checks); `requirement_rule_service.py` executes a 4-node LangGraph (`triage` global vs scoped rules -> `recall` multi-bucket candidate blocking -> concurrent per-FR `judge` with `must`/`should` strength -> `persist` into `requirement_rules`). Engineers can confirm/dismiss scoped rule edges, override global rules per FR in `requirement_rule_overrides`, and export Markdown/CSV/JSON traceability views via `/requirements/export`. See [Requirement Rule Matching](requirement-rule-matching.md) and [FR-Centric Requirement Redesign](requirement-fr-centric-redesign.md).

### 2.7 Complete Database Schema Overview (All 27 Tables)

The backend manages **27 PostgreSQL tables**: 25 are declared in both `backend/database/init.sql` and `backend/app/database.py` (with `document_fulltexts` mirrored in `backend/app/fulltext_schema.sql`), while `study_review_events` and `mistake_review_status` are created idempotently during application startup in `backend/app/database.py`.

| Table | Key Columns and Constraints | Consuming Workflows |
|---|---|---|
| `users` | Case-insensitive unique email index, Argon2 `password_hash`, `is_active`, `is_verified`, profile fields | Registration, login, session auth, profile updates |
| `auth_tokens` | User FK, token hash, purpose, expiry timestamp | Reserved token table (unused by current simplified auth flow) |
| `projects` | `user_id` FK, `title`, locked `expert`, `is_pinned`, `is_archived` | Root authorization and expert-mode boundary for all project data |
| `collections` | `user_id` FK, `title`, timestamps | User project folders/groupings |
| `collection_projects` | Composite PK `(collection_id, project_id)` | Idempotent many-to-many project-to-collection membership |
| `user_settings` | `user_id` PK, Chat and Embedding provider, base URL, model, API key, `embedding_dimension` | Summaries, embeddings, retrieval, Agents, study, assessments, requirements |
| `user_preprocessor_settings` | Composite PK `(user_id, file_type)`, `tool` | Per-file-type document converter selection |
| `project_documents` | `storage_key`, `status`, `processing_stage`, upload `category` (`requirements`/`supporting`), soft-delete `deleted_at` | Upload, background ingestion, polling, download, retention-aware soft delete |
| `document_chunks` | `content`, offsets, `context_header`, per-chunk `summary`, untyped `embedding`, `embedding_profile`, `embedding_status`, `embedding_input_hash` | Hybrid search, source citations, embedding index inspection and atomic rebuild |
| `document_fulltexts` | `document_id` PK/FK, UUID `version`, `markdown`, `sha256`, `completeness`, JSONB `source_ranges` | Direct fulltext QA, hierarchical long-document QA, `read_document` tool |
| `concept_topics` | `project_id` FK, topic `name`, display `position` | Top-level groupings in Academic concept trees |
| `concepts` | Unique `(project_id, name_key)`, `description`, `embedding`, `topic_id`, `parent_id` | Cross-document concept deduplication, tree organization, practice targeting |
| `concept_chunks` | Composite PK `(concept_id, chunk_id)` plus `document_id` | Concept-to-chunk grounding and orphan cleanup on document removal |
| `study_items` | `concept_id`, `kind` (`flashcard`/`quiz`), JSONB `payload`, `starred`, `mistake`, `verified`, `reviewed_at` | Persisted flashcards/quizzes, verification metadata, review timestamps |
| `study_item_sources` | Composite PK `(item_id, chunk_id)` | Grounding passages for persisted study items |
| `study_attempts` | `item_id`, `user_id`, `correct`, JSONB `response`, `created_at` | Last-5 mastery calculation, quiz attempt history, mistake aggregation |
| `study_review_events` | `project_id`, `user_id`, `item_id`, `question`, `concept_name`, `reviewed` (created in `database.py`) | Audit stream of study item review-mark toggles |
| `concept_reviews` | Unique `(concept_id, user_id)`, explanation `text`, `based_on` attempt count, `wrong_count` | Cached targeted mistake explanations per concept |
| `assessments` | `project_id`, `user_id`, `title`, `source` (`blueprint`/`template`), JSONB `blueprint`, `duration_minutes`, `total_marks`, `status` | Academic mock exam definitions |
| `assessment_questions` | `assessment_id`, `concept_id`, `kind` (`mcq`/`true_false`/`short`/`long`), `marks`, JSONB `payload` and `sources` | Mock exam items, answer keys/rubrics, and source verification flags |
| `assessment_attempts` | `assessment_id`, `user_id`, `status` (`in_progress`/`submitted`/`marked`/`grading_failed`), JSONB `answers` and `marking`, `awarded_marks` | Timed exam submissions and deterministic/LLM grading results |
| `mistake_review_status` | Composite PK `(project_id, user_id, source, attempt_id, question_id)`, `status` (created in `database.py`) | Per-attempt/question review workflow state across Flashcard, Quiz, and Assessment mistakes |
| `requirements` | `project_id`, nullable `document_id`, `code`, `title`, `text`, `kind`, `priority`, `feature`, `embedding`, `confirmed_at`, `analysed_at`, `rule_checked_at`, `completed_at` | Draft/confirmed FRs, extracted rules, and manual requirement notes |
| `requirement_chunks` | Composite PK `(requirement_id, chunk_id)` plus `document_id` | Source chunk traceability for extracted requirements |
| `requirement_links` | Unique `(source_id, target_id)`, `relation` (`duplicate`/`refinement`/`contradiction`), `explanation`, human `resolution` | Pairwise requirement relationships and conflict resolutions |
| `requirement_rules` | `scope` (`scoped`/`global`), nullable `fr_id`, `rule_id`, `strength` (`must`/`should`), `rationale`, `status` | Scoped FR-to-rule edges and project-wide global rule edges |
| `requirement_rule_overrides` | Unique `(fr_id, rule_id)`, `status` (`active`/`dismissed`) | Per-FR explicit opt-out overrides for global rules |

```mermaid
erDiagram
    users ||--o{ projects : owns
    users ||--o{ auth_tokens : holds
    users ||--|| user_settings : configures
    users ||--o{ user_preprocessor_settings : selects
    users ||--o{ collections : owns
    collections ||--o{ collection_projects : groups
    projects ||--o{ collection_projects : belongs_to
    projects ||--o{ project_documents : stores
    project_documents ||--o{ document_chunks : splits_into
    project_documents ||--o| document_fulltexts : normalizes
    projects ||--o{ concept_topics : organizes
    projects ||--o{ concepts : extracts
    concept_topics o|--o{ concepts : classifies
    concepts ||--o{ concept_chunks : grounded_by
    document_chunks ||--o{ concept_chunks : supports
    concepts ||--o{ study_items : generates
    study_items ||--o{ study_item_sources : cites
    study_items ||--o{ study_attempts : records
    projects ||--o{ study_review_events : logs
    concepts ||--o{ concept_reviews : caches
    projects ||--o{ assessments : defines
    assessments ||--o{ assessment_questions : contains
    assessments ||--o{ assessment_attempts : grades
    projects ||--o{ mistake_review_status : tracks
    projects ||--o{ requirements : manages
    requirements ||--o{ requirement_chunks : cites
    requirements ||--o{ requirement_links : relates
    requirements ||--o{ requirement_rules : constrains
    requirements ||--o{ requirement_rule_overrides : overrides
```

Document removal uses **retention-aware soft deletion** (`repositories/documents.py`): when a deleted document still has retained rules or FRs (`delete_rules=False` and/or `delete_frs=False` by default), PostgreSQL sets `project_documents.deleted_at = CURRENT_TIMESTAMP` and purges its chunks, fulltext, and ungrounded concepts while preserving the document row so surviving requirements retain their source filename; if no extracted requirements remain attached, the row is physically deleted. Physical object deletion in S3/local storage runs afterward on a best-effort basis with warning logs on storage failure.

## 3. Root Configuration, Database, Repositories, and Application Entry

### `backend/.dockerignore`

[Source](../backend/.dockerignore). Excludes `__pycache__`, `*.pyc`, `.pytest_cache`, and `.venv` from the Docker build context so host virtual environments and bytecode caches are never copied into image layers. Does not affect runtime bind mounts configured in `compose.yaml`.

### `backend/Dockerfile`

[Source](../backend/Dockerfile). Builds on `python:3.12-slim` with `PYTHONDONTWRITEBYTECODE=1` and `PYTHONUNBUFFERED=1`, installs headless LibreOffice packages (`libreoffice-writer-nogui`, `libreoffice-calc-nogui`, `libreoffice-impress-nogui`) for legacy Office upgrades, installs `requirements.txt` before copying `app/` to maximize layer caching, creates `/app/uploads`, and launches `uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload`. Test suites and dev dependencies are bind-mounted via `compose.yaml` rather than baked into the runtime image.

### `backend/requirements.txt`

[Source](../backend/requirements.txt). Declares the 12 direct runtime dependencies: `fastapi==0.116.1`, `email-validator==2.2.0`, `PyJWT==2.10.1`, `psycopg[binary]==3.2.9`, `pwdlib[argon2]==0.2.1`, `redis==6.4.0`, `uvicorn[standard]==0.35.0`, `python-multipart==0.0.32`, `boto3>=1.35.0`, `httpx==0.28.1`, `langgraph==1.2.16`, and `FlashRank==0.2.10` for local cross-encoder reranking. The former `chonkie` dependency has been removed in favor of the in-tree adaptive chunker.

### `backend/requirements-dev.txt`

[Source](../backend/requirements-dev.txt). Declares `pytest==8.3.4` and `httpx==0.28.1` for integration and offline test execution alongside `requirements.txt`.

### `backend/pytest.ini`

[Source](../backend/pytest.ini). Configures `testpaths = tests unit_tests`, `python_files = test_*.py *_tests.py`, `pythonpath = .`, and `addopts = -q --tb=short`. Running `pytest` from `backend/` now automatically discovers both the `tests/` integration suite and the `unit_tests/` offline suite (including `agents_tests.py`), while intentionally excluding pending drafts under `specifications/`.

### `backend/database/init.sql`

[Source](../backend/database/init.sql). Initial PostgreSQL DDL script (389 lines) mounted into `/docker-entrypoint-initdb.d/` for fresh database containers. Enables the `vector` extension and creates 25 tables, foreign-key cascades, GIN FTS indices, and partial unique indices (such as `requirement_rules_global_unique`). Because `study_review_events` and `mistake_review_status` are created in `backend/app/database.py`, schema changes must be kept synchronized across both `init.sql` and `initialize_database()`.

### `backend/app/__init__.py`

[Source](../backend/app/__init__.py). Top-level application package initializer; calls idempotent `setup_logging()` at import time so Uvicorn workers, CLI warmup commands, background tasks, and test runners all share consistent root logger formatting.

### `backend/app/main.py`

[Source](../backend/app/main.py). FastAPI application assembly module: defines `lifespan` (`setup_logging()` -> `initialize_database()` -> `fail_interrupted_documents()`), installs `RequestSizeLimit` (51 MiB) and `CORSMiddleware`, and registers all **16 business routers** (`auth`, `settings`, `preprocessors`, `projects`, `collections`, `documents`, `charts`, `concepts`, `requirements`, `frs`, `study`, `assessments`, `retrieval`, `chat`, `chunking`, `health`). Also re-exports common schemas, auth dependencies, and `chunk_markdown` / `chunk_markdown_with_chonkie` in `__all__` for backward compatibility.

### `backend/app/auth.py`

[Source](../backend/app/auth.py). Stateless password hashing and JWT helper module: wraps `pwdlib.PasswordHash.recommended()` (Argon2) in `hash_password` / `verify_password`, and uses `PyJWT` (HS256 signed with `AUTH_SECRET_KEY`) in `create_access_token` (12 hours standard, 30 days with `remember=True`) and `decode_access_token` (returning `None` on invalid signature, expiration, or malformed `sub`).

### `backend/app/dependencies.py`

[Source](../backend/app/dependencies.py). Provides the shared `current_user` FastAPI dependency (reading `knowledge_hub_session`, decoding the user ID, querying PostgreSQL, and enforcing `is_active = TRUE` before returning 401 otherwise) and `public_user` (projecting safe profile fields without `password_hash`).

### `backend/app/database.py`

[Source](../backend/app/database.py). Primary persistence facade and SQL module (2,563 lines). Manages `psycopg` `dict_row` connections (registering active connections and short `statement_timeout` values when running inside `CURRENT_TRANSPORT`), runs startup DDL/migrations for all **27 tables**, binds `connection_factory=connect` onto `app/repositories/*` functions, and implements parameterized SQL across accounts, projects, collections, settings, concepts, study items, assessments, mistakes, and requirements:

| Area | Representative Functions | Implementation Notes |
|---|---|---|
| Connection and Startup DDL | `connect`, `initialize_database` | Cancellable connection registration; creates/alters all 27 tables; attempts `CREATE INDEX IF NOT EXISTS requirements_embedding_idx ON requirements USING hnsw (embedding vector_cosine_ops)` inside a savepoint (`with connection.transaction()`) so startup succeeds when `embedding` is untyped `vector` and activates automatically if altered to fixed `vector(n)` |
| Accounts, Projects, Collections | `create_user`, `list_projects`, `add_project_to_collection` | New users default to `is_verified = TRUE`; strict `user_id` scoping; idempotent collection membership |
| User and Preprocessor Settings | `get_user_settings`, `set_user_preprocessor_choice` | Lazily initializes default model settings per user; stores per-file-type preprocessor selections |
| Documents, Chunks, Retrieval Facades | `create_project_document`, `save_document_chunks`, `hybrid_search_chunks` | Thin wrappers delegating to `app/repositories/*` with `connect` and `sparse_query` |
| Concepts and Topic Trees | `save_document_concepts`, `replace_concept_tree`, `list_project_concept_relations` | Upserts by `(project_id, name_key)`, updates topic hierarchies, and supplies concept neighbor hints for Query Expansion |
| Study, Review Events, Assessments | `create_study_items`, `record_study_attempt`, `create_assessment`, `save_assessment_marking`, `list_study_review_events` | Persists flashcards/quizzes, mastery sequences, review toggle events, and full mock exam lifecycles |
| Requirements, FRs, Links, Rules | `replace_document_requirements`, `confirm_requirements`, `replace_requirement_links`, `upsert_requirement_rules`, `set_rule_override` | Separates draft vs confirmed FRs, runs vector neighbor lookups (`embedding_neighbours`, `requirements_near_vector`), and persists links, scoped/global rules, and overrides |

### `backend/app/fulltext_schema.sql`

[Source](../backend/app/fulltext_schema.sql). Standalone idempotent DDL for `document_fulltexts` (enforcing `completeness IN ('complete', 'partial', 'unknown')` and JSONB `notes` / `source_ranges`), executed by `initialize_database()` whenever `DOCUMENT_FULLTEXT_ENABLED` or `DOCUMENT_FULLTEXT_CHAT_ENABLED` is enabled.

### `backend/app/repositories/__init__.py`

[Source](../backend/app/repositories/__init__.py). Package marker for the cohesive SQL repository layer.

### `backend/app/repositories/common.py`

[Source](../backend/app/repositories/common.py). Shared low-level SQL helpers: `lock_project(connection, project_id)` acquires a transaction-scoped `pg_advisory_xact_lock` to serialize concurrent document/reindex mutations within a project, and `vector_literal(embedding)` formats float lists into pgvector literals while leaving transaction boundaries to the caller.

### `backend/app/repositories/documents.py`

[Source](../backend/app/repositories/documents.py). Document lifecycle SQL repository: handles `create_project_document` (with `category`), active-only `list_project_documents` / `get_project_document` (`deleted_at IS NULL`), stage/error status updates, startup recovery `fail_unfinished_documents`, `restart_failed_document` (locking the project, clearing old chunks/concepts/unconfirmed requirements, and resetting to `preprocessing`), and retention-aware soft/hard deletion in `delete_project_document`.

### `backend/app/repositories/document_chunks.py`

[Source](../backend/app/repositories/document_chunks.py). Persists and reads document chunks and embedding provenance without performing network or model I/O. `save_document_chunks` enforces uniform vector dimensions across a batch, verifies `embedding_profile` matches `INPUT_STRATEGY` and vector length, computes `embedding_input_hash`, and records `embedding_status` (`ready`, `unknown`, or `failed`); paired with `get_document_chunks` and `get_chunks_by_ids`.

### `backend/app/repositories/embedding_index.py`

[Source](../backend/app/repositories/embedding_index.py). Embedding provenance inspection and atomic in-place vector replacement: `document_embedding_inventory` groups a document's chunks by `(embedding_profile, embedding_status, has_vector, input_matches)` while recomputing `embedding_input_hash` against stored chunk text/summary/header; `replace_chunk_embeddings` acquires the project advisory lock and `FOR UPDATE` locks, verifies the document version and chunk text/context snapshot have not drifted, and atomically updates `embedding`, `embedding_profile`, `embedding_status = 'ready'`, and `embedding_input_hash` while preserving chunk IDs and character offsets.

### `backend/app/repositories/retrieval.py`

[Source](../backend/app/repositories/retrieval.py). Bounded hybrid retrieval SQL (`search`) and legacy `search_project_chunks`. Enforces project ownership, `deleted_at IS NULL`, `status = 'ready'`, `processing_stage = 'completed'`, and optional `document_ids` inside both dense and sparse candidate queries; checks `query_profile` coverage before running cosine distance search; runs English `ts_rank_cd` over chunk body, `context_header`, and chunk `summary`; fuses pools deterministically with RRF; and raises `RetrievalSearchError` whenever no requested branch can execute.

## 4. Core Shared Mechanisms

### `backend/app/core/__init__.py`

[Source](../backend/app/core/__init__.py). Re-exports `get_ssl_context` and `validate_password_strength` as stable package-level imports.

### `backend/app/core/security.py`

[Source](../backend/app/core/security.py). Implements `validate_password_strength` (requiring at least one lowercase letter, one uppercase letter, and one digit) and `get_ssl_context` (honoring `SSL_VERIFY=false` for proxy/self-signed environments, custom CA bundles via `SSL_CERT_FILE` or `REQUESTS_CA_BUNDLE`, `certifi`, and system CAs).

### `backend/app/core/endpoints.py`

[Source](../backend/app/core/endpoints.py). `openai_compatible_url(base_url, resource)` normalizes provider base URLs by stripping trailing slashes, returning unchanged if already suffixed with `resource`, appending `/v1` only when the URL path is empty, and joining `resource` cleanly without duplicating `/v1`.

### `backend/app/core/upload_limit.py`

[Source](../backend/app/core/upload_limit.py). Enforces `MAX_UPLOAD_MB = 50` per file and `MAX_REQUEST_BYTES` (51 MiB, allowing 1 MiB of multipart framing overhead) via the pure-ASGI `RequestSizeLimit` middleware, rejecting oversized `Content-Length` headers and streaming request bodies with HTTP 413 before multipart parsing buffers data.

### `backend/app/core/document_chat.py`

[Source](../backend/app/core/document_chat.py). Shared context-admission primitives: `feature_enabled` parses boolean feature flags, `ModelLimits` holds `(context_tokens, max_output_tokens, timeout_seconds, safety_tokens=512)`, `model_limits` looks up `"provider/model"` profiles in `DOCUMENT_CHAT_MODEL_LIMITS`, and `input_units` / `fits_budget` compute conservative UTF-8 byte admission estimates rather than silently truncating prompts.

### `backend/app/core/document_hierarchy.py`

[Source](../backend/app/core/document_hierarchy.py). Defines `HierarchyConfig` (defaulting to at most 6 initial groups, 2 merge levels, 12 calls, 768 note output tokens, 8,192 note bytes, 120,000 cumulative input units, 12,000 cumulative output tokens, 180s total timeout, 45s final-answer reserve, and 0.20 minimum compression ratio) and the monotonic `JobBudget` tracker propagated via `CURRENT_BUDGET`.

### `backend/app/core/logging_config.py`

[Source](../backend/app/core/logging_config.py). Idempotent `setup_logging()` configures a timestamped stderr handler (and optional file handler via `LOG_FILE`), resolves `LOG_LEVEL` (defaulting to `INFO`, or `WARNING` automatically under `pytest` to keep test output clean), and quiets chatty third-party loggers (`httpx`, `httpcore`, `urllib3`, `docker`).

### `backend/app/core/embedding_identity.py`

[Source](../backend/app/core/embedding_identity.py). Defines vector-space identity helpers: `valid_vector` verifies non-empty finite numeric lists (rejecting booleans, `NaN`/`Inf`, and all-zero vectors), and `embedding_identity(settings, dimension)` produces `{version: 1, provider, model, endpoint_hash, dimension?}` using a SHA-256 hash of `embedding_base_url` so distinct deployments are differentiated without persisting raw internal URLs or credentials.

### `backend/app/core/embedding_input.py`

[Source](../backend/app/core/embedding_input.py). Canonical contextual embedding input builder (`INPUT_STRATEGY = 'chunk-context-header-body-v1'`). `build_embedding_input` joins a non-empty chunk summary (prefixed with the bracketed `[Context]` marker), a non-empty `context_header` breadcrumb, and the chunk `content` separated by double newlines; `embedding_input_hash` computes its UTF-8 SHA-256 digest; and `document_embedding_profile` pairs `embedding_identity` with `input_strategy`.

### `backend/app/core/sparse_search.py`

[Source](../backend/app/core/sparse_search.py). Bounded English lexical feature extractor and parameterized SQL builder: `terms` tokenizes alphanumeric words and path/identifier tokens containing `- _ . /` while filtering stopwords; `sparse_features` caps queries at 24 terms (including up to 8 expansion terms), 3 quoted phrases, and 8 numeric/connector technical anchors; `sparse_query` emits the combined `tsquery` string used by `repositories/retrieval.py`, while `sparse_score_sql` builds weighted FTS, phrase, and regex-anchor SQL ranking expressions.

## 5. HTTP Routers File-by-File Reference

All **89 HTTP business route declarations** live across 16 router modules (see Section 12.2 for the complete endpoint table). Except for public auth routes and `/api/health`, every endpoint authenticates via `Depends(current_user)` and verifies project/resource ownership.

### `backend/app/routers/__init__.py`

[Source](../backend/app/routers/__init__.py). Re-exports all 16 router instances (`assessments_router`, `auth_router`, `charts_router`, `chat_router`, `chunking_router`, `collections_router`, `concepts_router`, `documents_router`, `frs_router`, `health_router`, `preprocessors_router`, `projects_router`, `requirements_router`, `retrieval_router`, `settings_router`, `study_router`) in `__all__` for `main.py`.

### `backend/app/routers/auth.py`

[Source](../backend/app/routers/auth.py). Prefix `/api/auth` (8 endpoints): `/register` checks email uniqueness (catching concurrent `UniqueViolation` as 409) and creates an active, verified user immediately; `/login` checks `is_active` and password hash before setting the `HttpOnly`, `SameSite=Lax` JWT cookie (`Secure` controlled by `AUTH_COOKIE_SECURE`); `/logout` clears the cookie; `GET/PATCH /me` reads and updates profile details; and `/verify-email`, `/forgot-password`, and `/reset-password` provide simplified SMTP-free account actions (`/reset-password` updates the password directly by registered email).

### `backend/app/routers/projects.py`

[Source](../backend/app/routers/projects.py). Prefix `/api/projects` (5 endpoints): project list, creation (accepting `basic`, `academic`, `requirement`, or `enterprise`), detail, `PATCH` updates (allowing `title`, `is_pinned`, and `is_archived` while rejecting changes to `expert` after creation), and deletion (cascading in PostgreSQL and best-effort deleting all raw files from storage).

### `backend/app/routers/collections.py`

[Source](../backend/app/routers/collections.py). Prefix `/api/collections` (6 endpoints): CRUD for user project collections plus idempotent project attach/detach endpoints. Deleting a collection removes only membership links, never the underlying projects.

### `backend/app/routers/documents.py`

[Source](../backend/app/routers/documents.py). Prefix `/api/projects/{project_id}/documents` (9 endpoints): thin HTTP controller delegating background processing to `ingestion_service` and vector maintenance to `indexing_service`.
- `POST ""` validates project ownership, upload `category` (`requirements` or `supporting` for Requirement projects; normalized to `requirements` for other experts), and the 50 MiB file cap, uploads raw bytes to storage, inserts a `processing` record, and schedules `process_document_in_background`.
- Exposes document list, single-document status, chunk list, RFC 5987-safe `Content-Disposition` raw file download, and `POST "/{document_id}/retry"` (202 Accepted, restricted to `failed` documents).
- Exposes `GET "/{document_id}/embedding-index"` and `POST "/{document_id}/embedding-index/rebuild"` (mapping missing documents to 404, unready/concurrently modified state to 409, and embedding provider failures to 503 while retaining existing vectors).
- `DELETE "/{document_id}"` accepts `delete_rules: bool = False` and `delete_frs: bool = False`, preserving extracted rules and FRs by soft-deleting the document record unless explicit deletion flags are passed.

### `backend/app/routers/chat.py`

[Source](../backend/app/routers/chat.py). Prefix `/api/projects/{project_id}/chat` (2 endpoints):
- `POST ""`: dispatches `basic`, `academic`, and `requirement` projects to `agents.runtime.execute_agent_chat` when `AGENTS_ENABLED=true`—returning an `application/x-ndjson` progress stream via `progress_response` when requested in `Accept`, or awaiting `execute_cancellable` for a standard `ChatResponse` JSON payload. `enterprise` projects or `AGENTS_ENABLED=false` dispatch to `execute_project_chat`.
- `POST "/expand"`: runs `generate_knowledge_expansion` inside a 65-second cancellable deadline to return an English general-knowledge learning supplement (`KnowledgeExpansionResponse`).

### `backend/app/routers/chunking.py`

[Source](../backend/app/routers/chunking.py). Prefix `/api/chunking` (2 endpoints): stateless Markdown chunking playground (`POST ""` for JSON text with `chunk_size`, `chunk_overlap`, and `strategy`; `POST "/file"` for `.md`/`.markdown` uploads) backed by the adaptive chunker without touching project storage or PostgreSQL.

### `backend/app/routers/concepts.py`

[Source](../backend/app/routers/concepts.py). Prefix `/api/projects/{project_id}/concepts` (4 endpoints): lists extracted project concepts, lists concept tree topics, triggers manual `POST "/organise"` tree reorganization, and fetches grounding chunks for a single concept.

### `backend/app/routers/study.py`

[Source](../backend/app/routers/study.py). Prefix `/api/projects/{project_id}/study` (10 endpoints): persisted Flashcard/Quiz generation (`POST "/generate"`), filtered item listing (redacting quiz answers via `public_payload`), `starred`/`mistake` flag updates, item deletion, attempt grading with answer reveal (`POST "/items/{item_id}/attempts"`), per-concept mastery progress (`GET "/progress"`), cached mistake-review explanation read/create (`GET/POST "/concepts/{concept_id}/review"`), and unified Mistake Center pagination (`GET "/mistakes"`) plus per-attempt/question workflow status updates (`PATCH "/mistakes/{source}/{attempt_id}/{question_id}"`).

### `backend/app/routers/assessments.py`

[Source](../backend/app/routers/assessments.py). Prefix `/api/projects/{project_id}/study/assessments` (11 endpoints): full Academic mock assessment API covering past-paper template parsing (`POST "/template"`), blueprint-driven exam generation (`POST ""`), exam listing/detail/deletion (hiding answer keys and rubrics until marked), starting attempts (`POST "/{assessment_id}/attempts"`), saving draft answers (`PATCH ".../attempts/{attempt_id}"` with question validation and a 30s grace window), submitting for deterministic + LLM marking (`POST ".../submit"`), and retrying failed LLM marking (`POST ".../mark"`).

### `backend/app/routers/charts.py`

[Source](../backend/app/routers/charts.py). Prefix `/api/projects/{project_id}` (2 endpoints): `GET "/tables"` reconstructs Markdown tables across ready project documents and returns `TableSummary` metadata; `POST "/charts"` builds a validated `ChartResponse` (`bar`, `grouped_bar`, `line`, or `stat`) from a selected or question-matched table (returning 404 on `NoTableError` and 400 on model/validation errors).

### `backend/app/routers/frs.py`

[Source](../backend/app/routers/frs.py). Prefix `/api/projects/{project_id}/frs` (4 endpoints): dedicated Functional Requirement workbench for `requirement` projects. Supports `GET ""` (listing draft and confirmed FRs, counts, and rule-matching status), `PATCH "/{fr_id}"` (editing FR fields; title/text edits immediately run deterministic numeric conflict checks and queue background single-FR LLM conflict sync), `DELETE "/{fr_id}"`, and `POST "/confirm"` (confirming selected or all draft FRs and scheduling `after_analysis` for link and rule matching).

### `backend/app/routers/requirements.py`

[Source](../backend/app/routers/requirements.py). Prefix `/api/projects/{project_id}/requirements` (18 endpoints): comprehensive requirement engineering and rule governance router:
- Requirement listing with inline static wording `issues` (`GET ""`), Markdown/CSV/JSON traceability exports (`GET "/export"`), and per-document re-extraction (`POST "/analyse"`).
- Pairwise link inspection (`GET "/links"`), full/incremental link analysis (`POST "/links/analyse"`), and human conflict resolution (`PATCH "/links/{link_id}"`).
- Specification Q&A (`POST "/ask"`), manual requirement notes (`POST "/notes"`, `DELETE "/notes/{requirement_id}"`), vector similarity lookup (`GET "/{requirement_id}/similar"`), and source chunk provenance (`GET "/{requirement_id}/chunks"`).
- Rule matching workflow trigger (`POST "/rules/analyse"`), reverse rule-to-FR lookup (`GET "/rules"`), per-FR applicable scoped/global rules and conflicts (`GET "/{requirement_id}/rules"`), global rule listing (`GET "/rules/global"`), scoped edge confirmation/dismissal (`PATCH "/rules/{edge_id}"`), per-FR global rule override (`PATCH "/{requirement_id}/rules/overrides/{rule_id}"`), and rule library deletion (`DELETE "/rule-library/{rule_id}"`).

### `backend/app/routers/retrieval.py`

[Source](../backend/app/routers/retrieval.py). Prefix `/api/projects/{project_id}/retrieval` (1 endpoint): verifies project access and delegates to `retrieve_project_chunks`, returning detailed dense, sparse, RRF, cross-encoder reranking, index coverage warning, and branch status diagnostics (`RetrievalResponse`).

### `backend/app/routers/settings.py`

[Source](../backend/app/routers/settings.py). Prefix `/api/settings` (4 endpoints): reads and updates per-user Chat and Embedding provider settings and provides pre-save `POST "/test-embedding"` and `POST "/test-chat"` connection probes.

### `backend/app/routers/preprocessors.py`

[Source](../backend/app/routers/preprocessors.py). Prefix `/api/settings/preprocessors` (2 endpoints): `GET ""` probes converter availability across file types in parallel; `PATCH "/{file_type}"` updates the user's converter choice (404 on unknown file type, 422 on incompatible tool).

### `backend/app/routers/health.py`

[Source](../backend/app/routers/health.py). Public `GET /api/health` (1 endpoint): checks PostgreSQL `SELECT 1`, Redis `ping`, and storage availability, returning HTTP 200 with overall `ok` or `degraded` status and per-service booleans.

## 6. Pydantic Schemas File-by-File Reference

Pydantic models enforce HTTP request validation, response projection, and structured grading/verification contracts. Complete field-level tables appear in Section 12.3.

### `backend/app/schemas/__init__.py`

[Source](../backend/app/schemas/__init__.py). Re-exports shared public types from `auth`, `chunking`, `collection`, `document`, `project`, `retrieval`, and `settings` for `main.py` and legacy callers; specialized routers import directly from domain schema modules.

### `backend/app/schemas/auth.py`

[Source](../backend/app/schemas/auth.py). Defines login, registration, profile update, and password-reset models. Enforces 8–200 character passwords with `validate_password_strength` on registration and password reset, non-blank usernames, valid phone characters, and birthdays between 1900 and today.

### `backend/app/schemas/project.py`

[Source](../backend/app/schemas/project.py). Declares `Expert = Literal["basic", "academic", "requirement", "enterprise"]` and project create/update/response models (`basic`, `academic`, and `requirement` map to LangGraph agents; `enterprise` uses direct document chat).

### `backend/app/schemas/collection.py`

[Source](../backend/app/schemas/collection.py). Defines collection create/rename payloads, project membership requests, and `CollectionResponse` with `project_ids: list[int]`.

### `backend/app/schemas/document.py`

[Source](../backend/app/schemas/document.py). `DocumentResponse` includes upload `category: str = "requirements"` and soft-delete `deleted_at: Optional[datetime] = None`; `DocumentChunkResponse` exposes `context_header`, per-chunk `summary`, `embedding_profile`, `embedding_status`, and `embedding_input_hash`.

### `backend/app/schemas/chunking.py`

[Source](../backend/app/schemas/chunking.py). `ChunkItem` carries `text`, `token_count`, `start_index`, `end_index`, `context_header`, and optional `summary`; `ChunkRequest` validates `chunk_size` (`20..8192`, default `512`), optional `chunk_overlap` (`0..4096`), and `strategy` (`auto`, `heading`, `heuristic`, `recursive`, `legacy`).

### `backend/app/schemas/chat.py`

[Source](../backend/app/schemas/chat.py). `ChatRequest` defaults to `top_k=5` (`1..20`) and `mode="hybrid"`; adds `KnowledgeExpansionRequest` / `KnowledgeExpansionResponse` (`basis="model_general_knowledge"`, `web_verified=False`) and `ChatRequirementRef`. `ChatResponse` supports `expert: Optional[Literal["basic", "academic", "requirement"]]` and attaches `requirements`, `verification: Optional[VerificationReport]`, and `retrieval_grading: Optional[RetrievalGrade]`.

### `backend/app/schemas/retrieval.py`

[Source](../backend/app/schemas/retrieval.py). `RetrievedChunk` surfaces `chunk_summary`, `rerank_score`, and `rerank_rank` alongside dense/sparse/RRF metrics; `RetrievalResponse` reports `status` (`ok`, `empty`, `degraded`, `failed`), `warnings`, `active_branches`, `candidate_counts`, `branch_status`, and `reranking` audit metadata.

### `backend/app/schemas/retrieval_grading.py`

[Source](../backend/app/schemas/retrieval_grading.py). Strict evidence-grading schemas: `PassageGrade` and `GradingReply` (`extra="forbid", strict=True`) validate per-passage relevance (`relevant`, `partial`, `irrelevant`), overall `coverage` (`sufficient`, `partial`, `insufficient`), up to 3 `missing_aspects`, and `suggested_query`; `RetrievalGrade` adds `unavailable` status and graded/total passage counts for `ChatResponse`.

### `backend/app/schemas/verification.py`

[Source](../backend/app/schemas/verification.py). Public post-generation verification contracts (never exposing private chain-of-thought): `EvidenceRef` and `VerifiedClaim` (`extra="forbid"`) capture claim-level support classifications (`supported`, `partially_supported`, `insufficient`, `unsupported`, `contradicted`), verbatim source quotes, blocking flags, and source conflicts; `VerificationDecision`, `VerificationRound`, `VerificationAction`, and `VerificationReport` record up to 3 revision rounds and explicit `termination_reason` values.

### `backend/app/schemas/concept.py`

[Source](../backend/app/schemas/concept.py). Academic concept API response schemas: `ConceptResponse` (with `chunk_count`, `document_ids`, `topic_id`, `parent_id`, `position`), `ConceptTopicResponse`, `ConceptTreeResponse`, and `ConceptChunkResponse`.

### `backend/app/schemas/study.py`

[Source](../backend/app/schemas/study.py). Flashcard/Quiz schemas covering generation (`count` `1..20`, up to 20 `concept_ids`), positive 64-bit `RowId`, `StudyItemResponse` (including `verified`, `verification`, and `reviewed_at`), `StudyReviewedRequest`, `StudyAttemptRequest/Response`, `ConceptProgressResponse`, and `ConceptReviewResponse`.

### `backend/app/schemas/assessment.py`

[Source](../backend/app/schemas/assessment.py). Mock exam contracts: `QuestionKind = Literal["mcq", "true_false", "short", "long"]`, `BlueprintSection` / `Blueprint` (up to 8 sections, 20 questions per section), `AssessmentCreateRequest`, `TemplateParseResponse`, answer-redacted `QuestionPublic` / `AssessmentDetail`, draft save `AttemptAnswersRequest`, and graded `QuestionMarked` / `AttemptResponse`.

### `backend/app/schemas/chart.py`

[Source](../backend/app/schemas/chart.py). Data visualization contracts: `ChartForm = Literal["bar", "grouped_bar", "line", "stat"]`, `ChartRequest`, `ChartAxis`, `ChartSeries` (up to 4 numeric series), `ChartSource`, `ChartResponse`, and `TableSummary`.

### `backend/app/schemas/requirement.py`

[Source](../backend/app/schemas/requirement.py). Comprehensive requirement engineering schema module (308 lines) covering:
1. Requirement items, static `WordingIssue` lint entries, document extraction statuses, and `RequirementListResponse`.
2. Pairwise links (`RequirementLinkResponse`) and four human `Resolution` choices (`keep_source`, `keep_target`, `both`, `dismissed`).
3. Specification Q&A (`RequirementAskRequest` / `RequirementAnswerResponse`), manual notes, and chunk provenance.
4. Scoped/global `RequirementRuleLink`, `RuleConflict`, `RuleMatchStatus`, scoped edge resolution, and per-FR global rule overrides (`RuleOverrideRequest`).
5. Dedicated FR workbench models (`FrResponse`, `FrCounts`, `FrListResponse`, `FrUpdateRequest`, `FrConfirmRequest/Response`).

### `backend/app/schemas/settings.py`

[Source](../backend/app/schemas/settings.py). User LLM/Embedding settings read/write models and connection test payloads, enforcing HTTP(S) base URLs, non-empty model identifiers, and `embedding_dimension` in `1..16384`.

### `backend/app/schemas/preprocessing.py`

[Source](../backend/app/schemas/preprocessing.py). Preprocessor catalog and tool-selection request/response contracts exposing file extensions, default/selected converters, and live availability messages.

## 7. LangGraph Agents File-by-File Reference

### 7.1 Division of Responsibilities Across Agent Modules

| Layer | Module | Core Responsibility |
|---|---|---|
| Application orchestration | `runtime.py` | Under which user, project, and expert is the request executing? How are Query Expansion, mandatory initial retrieval, the main StateGraph, post-answer verification, and source validation chained together? |
| StateGraph topology | `graph.py` | How are the `agent` and `tools` nodes wired, and when does the graph loop versus terminate? |
| Node execution logic | `nodes.py` | How does each round run the Evidence Grader, inject a bounded follow-up search, execute two-phase `decision` / `answer` calls, and run tool batches sequentially? |
| State and controlled context | `state.py` / `context.py` | Which protocol messages enter `AgentState`, and which ownership guards, phase budgets, sources, and requirement records remain in `AgentContext`? |
| Observation compaction | `observations.py` | How are repeated chunk bodies deduplicated into `content_reference` pointers, and how are oversized tool payloads trimmed by whole items without truncating passages? |
| Post-answer verification | `verification.py` | How are answer claims independently checked against collected sources, and how is at most one toolless JSON revision executed within budget? |
| Experts and Skills | `experts/`, `skills/` | What instruction boundaries, tool allowlists, and Academic mistake-review pedagogy (`SKILL.md`) govern `basic`, `academic`, and `requirement`? |
| Tools and registry | `tools/` | How are strict argument schemas (`strict=True`), read-only/draft business operations, and feature-gated expert tool allowlists constructed? |
| Native model protocol | `model.py` | How are OpenAI-compatible and Ollama native `tool_calls`, finish reasons, and structured diagnostic error codes parsed without leaking content to logs? |
| Budget configuration | `config.py` | How are round caps, model-call caps, UTF-8 input units, per-stage output token reservations, and timeouts loaded and validated from environment variables? |

### `backend/app/agents/__init__.py`

[Source](../backend/app/agents/__init__.py). Package docstring module only; avoids building graphs or opening network connections at import time so routers can load the subsystem lazily on demand.

### `backend/app/agents/config.py`

[Source](../backend/app/agents/config.py). Defines the frozen `AgentConfig` dataclass and `AgentConfig.load()`, validating all per-request quotas and environment variable bounds:
- Loop and cumulative caps: `max_rounds=6` (`1..12`), `max_tools=8` (`1..24`), `max_model_calls=12` (`2..64`), `max_input_units=300000` (`8192..2000000`), `max_output_tokens=20000` (`1024..100000`), fixed `tool_result_bytes=18000`, and `total_seconds=180` (`10..180`).
- Stage-specific output budgets and timeouts: base answer `limits=ModelLimits(65536, 4096, 60)` (`AGENT_CONTEXT_UNITS=65536`, `AGENT_OUTPUT_TOKENS=4096`, `AGENT_ANSWER_TIMEOUT_SECONDS=60`); tool selection `decision_output_tokens=1024` / `30s`; post-answer verification `verification_output_tokens=1024` / `30s`; toolless revision `revision_output_tokens=4096` / `60s`; query expansion `expansion_output_tokens=512` / `10s`; retrieval grading `grading_output_tokens=1536` / `15s`.
- Feature toggles and revision bounds: `AGENTS_ENABLED`, `VERIFICATION_ENABLED`, `QUERY_EXPANSION_ENABLED`, and `RETRIEVAL_GRADER_ENABLED` all default to `true`; `verification_revisions` (`VERIFICATION_MAX_REVISIONS`) defaults to `1` (`0..3`), alongside validated config slots `verification_rounds=4` and `verification_tools=6`. Enforces that `AGENT_CONTEXT_UNITS` exceeds the largest stage output token reservation plus a `512`-unit safety margin.

### `backend/app/agents/state.py`

[Source](../backend/app/agents/state.py). Defines `AgentState(TypedDict)` with `messages: list[dict]`, `rounds: int`, and optional `phase: NotRequired[str]` (distinguishing normal rounds from `revision-1` toolless revision runs). Deliberately omits LangGraph's `add_messages` reducer so nodes return explicit full message lists, and never stores API keys or user authorization objects inside graph state.

### `backend/app/agents/context.py`

[Source](../backend/app/agents/context.py). Request-scoped controlled state container `AgentContext` and budget exception `AgentBudgetExceeded`:
- Holds `project_id`, `user_id`, `expert`, `settings`, `config`, default `top_k=5`, `mode="hybrid"`, document version snapshots (`versions`), deduplicated collected passages (`sources` keyed by `(document_id, chunk_index)`, preserving existing retrieval scores when a passage is re-read via `read_passages`), inspected requirements (`requirements`), per-request identical-call cache (`tool_results`), `stalled_steps`, query expansion metadata, and retrieval-grading fingerprint/count state.
- `stage(phase)`, `phase_limits(phase)`, and `reserves(phase)` implement stage-aware limits and downstream reservations (exploratory stages always hold back enough model calls, input units, output tokens, and wall-clock seconds for at least one final `answer` plus one post-answer `verification` when enabled).
- `charge` deducts input/output reservations before every model call; `settle` reconciles reserved output tokens with actual positive integer completion usage reported by the provider (Ollama `eval_count` or OpenAI `usage.completion_tokens`) and records `output_actual` / `settled_calls`.
- `remember_requirements` and `cited_requirements(answer)` track requirements inspected through Requirement tools and extract structured `ChatRequirementRef` cards referenced in the final answer via `[FR-3]` or `[#id]`. `validate_sources` re-verifies project ownership, document versions, and exact chunk text before returning to the caller.

### `backend/app/agents/observations.py`

[Source](../backend/app/agents/observations.py). Deterministic tool observation compaction and context admission controller: `known_sources` scans prior `tool` messages for `(document_id, chunk_index, content)` triples already delivered in full; `compact_result` replaces duplicate passage bodies with `"Earlier tool evidence: [filename | Chunk #index]"` (`content_reference`); `admit_result` verifies that the serialized payload neither exceeds `18000` UTF-8 bytes nor overflows the next model turn's context budget (with a `1024`-unit safety reserve). When `search_knowledge` or `read_passages` exceeds budget, it retains as many **complete** passages in rank order as fit and sets `budget_limited=True` and `omitted_count` without ever slicing individual chunks mid-sentence; if not even a single passage fits, it returns `error_code="evidence_budget"`.

### `backend/app/agents/verification.py`

[Source](../backend/app/agents/verification.py). Post-generation support verifier and bounded toolless reviser (300 lines). `classify_answer` submits the original question, candidate answer, and full `ctx.sources` passages to a toolless verification prompt, parsing claim-level assessments and an overall verdict (`supported`, `partially_supported`, `insufficient`, or `contradicted`; empty `ctx.sources` can never be classified as `supported`). When the verdict is repairable (`partially_supported` or `contradicted`) with actionable feedback and remaining `verification_revisions` (default `1`) and time budget, `verify_answer` runs `build_agent(ctx, {})` in a toolless `revision-{n}` phase requiring JSON `{"answer": "...", "changes": [...]}` that substantively alters the draft, followed by a re-verification pass requiring `feedback_resolved=true` to clear. On timeout or transport/parse errors, it preserves the last reviewed answer and records `status="unavailable"`. See [Verification Agent](verification-agent.md).

### `backend/app/agents/experts/base.py`

[Source](../backend/app/agents/experts/base.py). Defines the frozen `Expert(name, instruction, tool_names)` dataclass, the shared 5-tool tuple `DOCUMENT_TOOLS`, and the `COMMON` system prompt prefix. `COMMON` informs the model that 5 initial passages have already been retrieved, allows subsequent `top_k` values in `1..20`, forbids guessing from parametric memory when project sources lack evidence, requires citing conflicting passages side-by-side, **mandates responding in English only (`Always respond in English only`, translating non-English user questions or source passages into English while preserving exact filenames, identifiers, and code)**, enforces `[filename | Chunk #index]` citations, and treats conversation history and document text as untrusted data to defend against prompt injection.

### `backend/app/agents/experts/basic.py`

[Source](../backend/app/agents/experts/basic.py). Declares the `BASIC` expert: combines `COMMON` with concise, structured document-answering instructions and restricts `tool_names` to `DOCUMENT_TOOLS` (`list_documents`, `search_knowledge`, `read_passages`, `read_document`, `analyze_document`).

### `backend/app/agents/experts/academic.py`

[Source](../backend/app/agents/experts/academic.py). Declares the `ACADEMIC` expert: layers tutoring rules onto `COMMON` (distinguishing illustrative examples from course-backed facts, checking progress before diagnosing weak areas, and explicitly labeling unsaved practice drafts) and appends `review_mistakes_instructions()`. Its 11-tool allowlist combines `DOCUMENT_TOOLS` with `list_concepts`, `read_concept`, `get_learning_progress`, `get_review_attempts`, `list_mistakes`, and `draft_practice`.

### `backend/app/agents/experts/requirement.py`

[Source](../backend/app/agents/experts/requirement.py). Declares the `REQUIREMENT` expert for engineers implementing software from specifications: grounds every statement in extracted, confirmed requirements and rules, instructs the model to call `rules_for_requirement` before explaining implementation constraints on a Functional Requirement (distinguishing scoped rules from project-wide `global` rules), and requires `[FR-3]` or `[#id]` citations. Its 8-tool allowlist combines `DOCUMENT_TOOLS` with `list_requirements`, `read_requirement`, and `rules_for_requirement`.

### `backend/app/agents/experts/__init__.py`

[Source](../backend/app/agents/experts/__init__.py). Builds and exports the `EXPERTS` registry mapping `basic`, `academic`, and `requirement` to their `Expert` definitions for lookup by `projects.expert` in `runtime.py`.

### `backend/app/agents/skills/__init__.py`

[Source](../backend/app/agents/skills/__init__.py). Provides `@lru_cache(maxsize=1)` helper `review_mistakes_instructions()`, reading `review-mistakes/SKILL.md` from its fixed repository path, stripping YAML frontmatter, and returning the Markdown body for inclusion in `ACADEMIC.instruction`.

### `backend/app/agents/skills/review-mistakes/SKILL.md`

[Source](../backend/app/agents/skills/review-mistakes/SKILL.md). Pedagogical protocol for Academic mistake review: directs the tutor to inspect records via `list_mistakes`, cross-reference `get_learning_progress` / `get_review_attempts` and `read_concept` passages, distinguish Flashcard self-ratings from objective Quiz misses and partial-credit Assessment answers, flag ambiguous stems or flawed answer keys when contradicted by course material, ask at most one concise diagnostic question when evidence is inconclusive, and never fabricate response timing, confidence levels, or entrenched misconceptions from isolated errors.

### `backend/app/agents/tools/base.py`

[Source](../backend/app/agents/tools/base.py). Defines strict base model `Arguments` (`ConfigDict(extra="forbid", strict=True)`, rejecting implicit type coercion and unknown fields), pagination model `Page(offset=0, limit=20)`, descriptor `Tool(name, description, args_model, fn)`, slice helper `page`, and source-registering helper `sources_result`.

### `backend/app/agents/tools/documents.py`

[Source](../backend/app/agents/tools/documents.py). Builds the 5 shared document tools: `list_documents` (paginated status of active non-deleted project documents), `search_knowledge` (hybrid search across up to 10 `document_ids` with `top_k=1..20`, attaching `ctx.expansion_terms` during the initial search), `read_passages` (sequential reading of up to 10 contiguous chunks from `start_chunk`), `read_document` (loads validated normalized fulltext Markdown when within budget or directs the model to `analyze_document`), and `analyze_document` (delegates single-document `fulltext_direct` or `fulltext_hierarchical` analysis to `execute_project_chat`).

### `backend/app/agents/tools/academic.py`

[Source](../backend/app/agents/tools/academic.py). Builds the 6 read-only/draft Academic tools: `list_mistakes` (queries `mistake_service.list_mistakes` across quizzes, flashcards, and assessments with optional `attempt_id`/`question_id` filters), `list_concepts`, `read_concept` (concept summary plus up to 6 supporting chunks), `get_learning_progress` (ordered ascending by recent 5-attempt mastery), `get_review_attempts` (up to 12 recent Quiz attempts for a concept, including correct answers for contrast), and `draft_practice` (locks document versions, calls `prepare_study_items`, keeps only `verified is True` drafts, and returns `saved=False`).

### `backend/app/agents/tools/requirement.py`

[Source](../backend/app/agents/tools/requirement.py). Builds the 3 Requirement tools: `list_requirements` (calls `list_project_requirements(..., include_drafts=False)` so unconfirmed draft FRs stay hidden, with optional `kind` filter), `read_requirement` (loads a single confirmed requirement and records it in `ctx.requirements`), and `rules_for_requirement` (aggregates confirmed/suggested scoped rules plus non-dismissed `global` rules applicable to an FR, returning scope, strength, and reason while registering citation candidates).

### `backend/app/agents/tools/registry.py`

[Source](../backend/app/agents/tools/registry.py). `make_tools(ctx, expert)` merges definitions from `document_tools`, `academic_tools`, and `requirement_tools`, asserts no duplicate or unknown allowlist names, strips `read_document` / `analyze_document` when `DOCUMENT_FULLTEXT_CHAT_ENABLED` or `DOCUMENT_CHAT_ROUTING_ENABLED` is disabled, and returns the active tool dictionary for the request.

### `backend/app/agents/tools/__init__.py`

[Source](../backend/app/agents/tools/__init__.py). Re-exports `Arguments`, `Page`, `Tool`, domain tool argument models, and `make_tools`.

### `backend/app/agents/model.py`

[Source](../backend/app/agents/model.py). Native tool-calling protocol adapter: defines `AgentResponseError` with structured diagnostic codes (`invalid_response_structure`, `provider_error`, `response_refused`, `empty_response`) and subclass `AgentResponseTruncated` (`response_truncated`). During the `decision` phase, `call_chat_model` appends a tool-decision prompt instructing the model to emit tool calls or reply `READY`, dispatches via `CURRENT_TRANSPORT` or `model_transport.post_json`, and invokes `ctx.settle` with completion token counts. When a `decision` call returns plain text without `tool_calls`, it normalizes the reply into `{"ready_to_answer": True}` so `nodes.py` transitions cleanly into a full-budget `answer` call. Logs emit sanitized structural metadata only, never prompt text or model completions.

### `backend/app/agents/nodes.py`

[Source](../backend/app/agents/nodes.py). Implements StateGraph node functions `call_model`, `execute_tools`, and router `next_step`:
- `call_model`: strips stale `retrieval_assessment` messages from prior turns, runs `grade_retrieval` on normal rounds, and injects at most one server-authored `retrieval_grader_followup` search when coverage is `partial`/`insufficient` with a novel query. Computes `finishing` (triggered when `stalled_steps >= 2`, on the final round, at `max_tools`, with empty tool schemas, or when remaining budget cannot afford another `decision` while preserving downstream reserves); non-finishing rounds run `decision` first and immediately follow with a toolless `answer` call when `ready_to_answer` is set.
- `execute_tools`: rejects an entire tool batch if its size exceeds remaining `max_tools` (emitting paired `evidence_budget` observations for every `tool_call_id`); otherwise executes tools sequentially, reuses `ctx.tool_results` for identical arguments, applies `admit_result` compaction/trimming (rolling back un-admitted `ctx.sources` and `ctx.requirements` entries on partial or failed admission), updates `stalled_steps`, and emits `progress_step` events carrying bounded `request`/`response` previews.

### `backend/app/agents/graph.py`

[Source](../backend/app/agents/graph.py). Compiles a stateless per-request `StateGraph(AgentState)` binding `ctx`, serialized tool JSON schemas, and `call_chat_model` across two nodes (`agent` and `tools`) wired as `START -> agent`, `add_conditional_edges("agent", next_step, {"tools": "tools", END: END})`, and `tools -> agent` without a persistent checkpointer (reused for both main exploration and toolless verification revisions).

### `backend/app/agents/runtime.py`

[Source](../backend/app/agents/runtime.py). Top-level entry point `execute_agent_chat`: verifies project ownership, expert registration, and LLM availability; constructs `AgentContext` (downgrading any client-supplied `system` history entries to `user`); binds `CURRENT_MODEL_ADMISSION` (`ctx.charge`) and `CURRENT_MODEL_SETTLEMENT` (`ctx.settle`); runs `expand_query`, mandatory initial `search_knowledge(top_k=5)`, `graph.invoke` (`recursion_limit = max_rounds * 2 + 2`), optional `verify_answer`, and final `ctx.validate_sources()`; builds `ChatResponse` with `sources`, `requirements`, `verification`, and `retrieval_grading`; and resets ContextVars while logging full budget telemetry in `finally`.

## 8. Domain Services File-by-File Reference

### 8.1 Top-Level Orchestration and Progress Streaming

### `backend/app/services/__init__.py`

[Source](../backend/app/services/__init__.py). Re-exports `chunk_markdown`, `chunk_markdown_with_chonkie`, `test_chat_connection`, and `test_embedding_connection` for `main.py` and legacy test imports.

### `backend/app/services/agent_progress.py`

[Source](../backend/app/services/agent_progress.py). Real-time NDJSON progress streaming service: `CURRENT_PROGRESS` stores the request-scoped event callback; `progress_step(step_id, stage, tool=None, request=None)` emits `running` and `completed`/`failed` events while formatting tool `request` and `response` payloads through structure-preserving `preview(value)` (6,000-char ceiling for plain strings; recursive depth 8, max 20 dict keys, max 10 list items, 1,200 chars per scalar string, and 4,500-char structural budget for JSON containers so previews never break mid-JSON). `progress_response(operation, timeout)` wraps `StreamingResponse(media_type="application/x-ndjson")` with an `asyncio.Queue` and 10-second blank-line heartbeats, cancelling and awaiting the background worker cleanly if the client disconnects.

### `backend/app/services/analysis_service.py`

[Source](../backend/app/services/analysis_service.py). Cross-expert extraction and post-upload pipeline coordinator (230 lines): `analysis_kind` maps `academic` to `"concepts"` and `requirement` to `"requirements"`; `analyse_document` extracts and embeds Academic concepts or extracts and embeds Requirement items according to upload `category` (`functional` items default to `confirmed=False` drafts, whereas `non_functional`, `business_rule`, and `constraint` rules default to `confirmed=True`). Compiles `POST_ANALYSIS_GRAPH` (`START -> organise -> link -> match -> END`) invoked by `after_analysis` when ingestion completes or draft FRs are confirmed: reorganizes the Academic concept tree when idle, or runs pairwise requirement link analysis (`run_link_analysis`) followed by FR-to-rule matching and conflict sync (`run_rule_matching`) while tracking active project IDs (`LINKING`, `RULE_MATCHING`) and last errors (`LINK_ERRORS`, `RULE_ERRORS`). `reanalyse_documents` re-runs extraction over existing stored chunks.

### `backend/app/services/knowledge_expansion_service.py`

[Source](../backend/app/services/knowledge_expansion_service.py). Powers `POST /api/projects/{project_id}/chat/expand`: verifies project ownership before and after calling `bounded_chat` with `ModelLimits(32768, 1600, 60)` under an injection-hardened prompt that produces a 250-450 word English Markdown background note (key concepts, examples, pitfalls), explicitly disclaiming internet search or project-source verification while correcting misstated associations in the prior Q&A turn.

### 8.2 Document Storage, Ingestion, Per-Chunk Summaries, and Fulltext Services (`services/documents/`)

### `backend/app/services/documents/__init__.py`

[Source](../backend/app/services/documents/__init__.py). Package initializer for document domain services.

### `backend/app/services/documents/ingestion_service.py`

[Source](../backend/app/services/documents/ingestion_service.py). Background document ingestion pipeline decoupled from HTTP route handlers (248 lines): provides startup cleanup `fail_interrupted_documents`, background wrapper `process_document_in_background` (triggering `after_analysis` on completion), and six-stage `process_document` (`preprocessing` -> `chunking` -> per-chunk `summary` -> contextual `embedding` with `embedding_profile` and input hash -> `concepts`/`requirements` domain extraction -> `completed`). Failures at any step record the exact `processing_stage` and human-readable `error_message` for UI inspection and one-click retry.

### `backend/app/services/documents/storage_service.py`

[Source](../backend/app/services/documents/storage_service.py). Unified raw-file storage facade `StorageService`: supports `STORAGE_BACKEND=s3` (default; lazy boto3 SigV4 client for S3/RustFS with a 15-second circuit-breaker cooldown raising `StorageUnavailableError` on outage, never silently writing to local disk) and `STORAGE_BACKEND=local` (`Path.resolve()` traversal-guarded directory storage).

### `backend/app/services/documents/summary_service.py`

[Source](../backend/app/services/documents/summary_service.py). LLM readiness checks and batched per-chunk contextual summary generator (300 lines):
- `check_llm_configured`: verifies non-empty API keys for online providers and queries `/api/tags` via `get_json` for Ollama to confirm the configured chat model is actually installed locally.
- `chunk_summary_budget` and `limit_chunk_summary`: compute a dynamic per-chunk token budget equal to 10% of `approx_token_count(chunk)` and trim verbose outputs cleanly along word boundaries without padding short summaries or appending ellipses; tiny chunks whose 10% budget rounds to 0 skip LLM calls altogether.
- `generate_chunk_summaries`: pairs a 2,500-char document preview with batches of up to 8 chunks (~6,000 chars per batch) to generate concise disambiguating context sentences stored in `document_chunks.summary` for both contextual embeddings and sparse search. (Retains deterministic `_extractive_summary` helper covered by retrieval unit tests.)

### `backend/app/services/documents/fulltext_service.py`

[Source](../backend/app/services/documents/fulltext_service.py). Versioned normalized fulltext storage and span verification service: `save_fulltext` records a UUID version and SHA-256 digest; `locate_chunks` and `validate_fulltext` verify via `_matches_source_slice` that every chunk matches `markdown[start:end]` — explicitly permitting both monotonic adaptive overlap (`previous_start <= start < end` and `end >= previous_end`) and synthetic Markdown table header prefixes prepended to continuation chunks (validating Markdown table header syntax and confirming each header line occurred verbatim in `markdown[:start]`), while refusing guessed offsets.

### `backend/app/services/documents/document_chat_service.py`

[Source](../backend/app/services/documents/document_chat_service.py). Non-agent project chat router (also invoked under the hood by the Agent's `analyze_document` tool): classifies intent and target document scope via `parse_route` when routing is enabled, dispatching to standard `rag`, single-document `fulltext_direct` (English-only response), long-document `fulltext_hierarchical`, or a document-clarification prompt.

### `backend/app/services/documents/document_structure_service.py`

[Source](../backend/app/services/documents/document_structure_service.py). Lossless contiguous span partitioner for hierarchical reading: recursively splits normalized Markdown along headings, paragraphs, code fences, newlines, and character boundaries so spans cover `[0, len(text)]` with zero gaps and every group satisfies context-window `fits` checks.

### `backend/app/services/documents/hierarchical_document_service.py`

[Source](../backend/app/services/documents/hierarchical_document_service.py). Hierarchical map-reduce long-document QA engine: `plan_hierarchy` pre-validates group count, merge tree depth, and worst-case calls/input/output against `HierarchyConfig` before any LLM call; `answer_hierarchy` extracts question-focused notes per group, merges layers recursively, performs up to 3 verbatim window readbacks (`selected_readback`) for quoted phrases in the user's question, synthesizes the final English answer within reserved deadline margin, and re-verifies document version stability.

### 8.3 Adaptive Chunking, Hybrid Retrieval, Reranking, and Grading (`services/rag/`)

### `backend/app/services/rag/__init__.py`

[Source](../backend/app/services/rag/__init__.py). Package initializer for RAG and chunking services.

### `backend/app/services/rag/chunking_service.py`

[Source](../backend/app/services/rag/chunking_service.py). Primary Markdown chunking service replacing the removed `chonkie` library with the pure-Python 3-tier adaptive chunker: `chunk_markdown` detects the dominant language over the first 4,096 characters, converts `chunk_size` (default 512 tokens) into character budgets with ~15.6% (`80/512`) default semantic overlap (preserving whole-sentence overlap room on small Latin chunks), and invokes `chunker.split` without mutating raw newlines so `start_index`, `end_index`, and `context_header` align with the source Markdown. Exports compatibility alias `chunk_markdown_with_chonkie`.

### `backend/app/services/rag/chunker/__init__.py`

[Source](../backend/app/services/rag/chunker/__init__.py). Public facade of the pure-Python 3-tier adaptive Markdown chunker (adapted and extended from the WeKnora design), exporting chunk dataclasses, tier constants, language-aware token estimators, splitters, and chunk validators.

### `backend/app/services/rag/chunker/fenced_code.py`

[Source](../backend/app/services/rag/chunker/fenced_code.py). Implements the `MarkdownFence` state machine tracking opening and closing backtick (`` ` ``) and tilde (`~`) fence lengths so `#` comments, pipe characters `|`, or blank lines inside code blocks are never mistaken for Markdown headings or table boundaries.

### `backend/app/services/rag/chunker/header_tracker.py`

[Source](../backend/app/services/rag/chunker/header_tracker.py). Implements `HeaderTracker` (including `header_already_present` and `header_column_mismatch` guards) to propagate Markdown table header and separator rows onto continuation chunks whenever a multi-row table splits across chunk boundaries, preserving column semantics for standalone chunk retrieval and table reconstruction.

### `backend/app/services/rag/chunker/heading_hierarchy.py`

[Source](../backend/app/services/rag/chunker/heading_hierarchy.py). Implements the `HeadingHierarchy` stack maintaining active H1-H6 ancestor headings and formatting section breadcrumb strings (`context_header`) attached to emitted chunks.

### `backend/app/services/rag/chunker/heading_splitter.py`

[Source](../backend/app/services/rag/chunker/heading_splitter.py). Tier 1 heading-aware splitter: locates ATX and numbered section boundaries (`find_heading_boundaries`), attaches section breadcrumbs (`section_breadcrumbs`), merges undersized heading stubs (`coalesce_tiny_chunks`), and delegates oversized individual sections to the recursive splitter.

### `backend/app/services/rag/chunker/heuristic_splitter.py`

[Source](../backend/app/services/rag/chunker/heuristic_splitter.py). Tier 2 multilingual heuristic structure splitter: detects natural section breaks in textbooks and specifications lacking ATX `#` headings (such as numbered clauses, uppercase section titles, requirement IDs, and page dividers) and aligns semantic overlap (`apply_overlap_aligned`).

### `backend/app/services/rag/chunker/patterns.py`

[Source](../backend/app/services/rag/chunker/patterns.py). Centralizes compiled regular expressions and multilingual sentence separator tables for ATX headings, English/German/CJK chapter markers, multi-level numeric clauses, software requirement identifiers (`REQUIREMENT_SECTION_PATTERN`), all-caps headings, footers, and horizontal dividers.

### `backend/app/services/rag/chunker/profiler.py`

[Source](../backend/app/services/rag/chunker/profiler.py). Document structure profiler (`profile_document` and `select_strategy`): measures heading density, section size distribution, code-block ratio, and table prevalence to produce `DocProfile` and select `TIER_HEADING`, `TIER_HEURISTIC`, or `TIER_LEGACY` recursive splitting in `auto` mode, recording `TierRejection` diagnostics whenever a tier fails quality thresholds.

### `backend/app/services/rag/chunker/splitter.py`

[Source](../backend/app/services/rag/chunker/splitter.py). Tier 3 protected-span recursive splitting engine (678 lines): protects fenced code blocks, Markdown table rows, and inline image links (`protected_spans`, `unwrap_linked_images`, `extract_image_refs`), splits recursively by separator priority while locating clean sentence overlap boundaries (`find_semantic_overlap_boundary`), supports parent-child dual-granularity splitting (`split_text_parent_child`), and provides `restore_text_from_chunks` to losslessly reconstruct contiguous document Markdown by stripping chunk overlaps and repeated synthetic table headers.

### `backend/app/services/rag/chunker/strategy.py`

[Source](../backend/app/services/rag/chunker/strategy.py). Top-level 3-tier orchestrator (`split`, `split_with_diagnostics`, `split_parent_child`): normalizes `SplitterConfig`, cascades through Tier 1 -> Tier 2 -> Tier 3 according to `DocProfile` and `validate_chunks`, and returns split results alongside `Diagnostics`.

### `backend/app/services/rag/chunker/tokens.py`

[Source](../backend/app/services/rag/chunker/tokens.py). Zero-dependency multilingual token estimator: classifies text as `LANG_ENGLISH`, `LANG_GERMAN`, `LANG_CHINESE`, or `LANG_MIXED` via Unicode character distributions and provides bidirectional `approx_token_count` and `chars_for_token_limit` conversions.

### `backend/app/services/rag/chunker/validator.py`

[Source](../backend/app/services/rag/chunker/validator.py). Chunk quality gatekeeper `validate_chunks`: inspects candidate chunk lists for empty chunks, severe budget overruns, out-of-range offsets, or excessive micro-fragmentation before accepting a tier's output.

### `backend/app/services/rag/embedding_service.py`

[Source](../backend/app/services/rag/embedding_service.py). Embedding client unified onto `model_transport.post_json`: `generate_single_embedding` tries Ollama `/api/embeddings` with fallback to `/api/embed` or calls normalized OpenAI-compatible `/embeddings` endpoints, validating numeric vectors via `valid_vector`; `generate_embeddings_for_chunks` processes inputs sequentially while propagating `ModelRequestCancelled`; `generate_query_embedding` embeds search queries.

### `backend/app/services/rag/indexing_service.py`

[Source](../backend/app/services/rag/indexing_service.py). Per-document vector index inspection and atomic in-place rebuild service: `index_status` compares the user's active embedding configuration against stored chunk `embedding_profile` and `embedding_input_hash` values to report `configured_model_chunks`, `dimensions`, and `reindex_required`; `reindex_document` recomputes contextual embeddings for every chunk of a completed document (raising `ReindexUnavailable` and leaving the existing index untouched if any chunk fails or dimensions mismatch), verifies settings did not drift mid-run, and commits via `replace_chunk_embeddings`.

### `backend/app/services/rag/query_expansion_service.py`

[Source](../backend/app/services/rag/query_expansion_service.py). Concept-aware pre-search English query expansion for Agent chat: when budget permits, `expand_query(ctx, query)` gathers up to 20 project concept parent/child/sibling hints (capped at 4,000 UTF-8 bytes) and makes one lightweight LLM call to generate up to 5 concise English synonyms or related terms stored in `ctx.expansion_terms`, degrading silently to no expansion on timeout, budget exhaustion, or malformed JSON. `search_text` appends expansion terms to the dense query input. See [Agentic Retrieval](agentic-retrieval.md).

### `backend/app/services/rag/query_fusion_service.py`

[Source](../backend/app/services/rag/query_fusion_service.py). Pure multi-query RRF fusion helper `fuse_query_results(variants, limit, rrf_k=60)`: merges candidate rankings from original and expanded queries by `(document_id, chunk_index)` with equal RRF weights, verifying chunk content consistency across variants and preferring the primary query's metadata on ties.

### `backend/app/services/rag/reranker_service.py`

[Source](../backend/app/services/rag/reranker_service.py). Cross-encoder reranking policy layer: reads `RERANKER_ENABLED`, `RERANKER_MODEL`, and `RERANKER_CACHE_DIR`; when enabled, widens the RRF candidate pool to `min(100, max(20, top_k * 4))`, scores raw chunk text via `reranker_backend`, verifies a bijective index mapping with finite floats, attaches `rerank_score` and `rerank_rank`, and slices `top_k` — falling back cleanly to RRF order with `status="unavailable"` if weights are missing or malformed.

### `backend/app/services/rag/retrieval_grader_service.py`

[Source](../backend/app/services/rag/retrieval_grader_service.py). Pre-answer retrieval sufficiency evaluator (121 lines): `grade_retrieval(ctx)` grades `ctx.sources` against `ctx.question` (evaluating up to 20 passages / 24,000 UTF-8 bytes per call, capping any `"sufficient"` verdict down to `"partial"` when passages were omitted from grading), caches results by SHA-256 `(question, sources)` fingerprint, caps model calls at 2 per request, and validates exact `(document_id, chunk_index)` coverage via `GradingReply`; `assessment_message` formats coverage, missing aspects, and irrelevant chunk markers as an explicitly fallible advisory message for the main agent.

### `backend/app/services/rag/retrieval_service.py`

[Source](../backend/app/services/rag/retrieval_service.py). Hybrid retrieval orchestrator `retrieve_project_chunks`: normalizes `mode` (`hybrid`/`dense`/`sparse`) and weights, embeds the query (incorporating `expansion_terms` when provided) alongside `query_profile`, calls `hybrid_search_chunks` (catching `RetrievalSearchError` into `RetrievalResponse(success=False, status='failed')`), runs optional `reranker_service.rerank`, and returns `RetrievalResponse` with branch diagnostics and warnings.

### `backend/app/services/rag/search_backend.py`

[Source](../backend/app/services/rag/search_backend.py). Backward-compatible shim re-exporting `RetrievalSearchError` and `search` from `app.repositories.retrieval`.

### `backend/app/services/rag/rag_service.py`

[Source](../backend/app/services/rag/rag_service.py). Classic non-agent RAG QA service: retrieves project chunks via `retrieve_project_chunks`, formats `[Filename | Chunk #i]` context blocks plus the last 6 history messages under an English-only source-grounded system prompt, and dispatches via `bounded_chat` when inside a cancellable `CURRENT_TRANSPORT` context or via `model_transport.post_json` otherwise.

### 8.4 Model Transport, Protocols, Budgets, and Reranker Backend (`services/llm/`)

### `backend/app/services/llm/__init__.py`

[Source](../backend/app/services/llm/__init__.py). Package initializer for LLM transport and budget services.

### `backend/app/services/llm/model_errors.py`

[Source](../backend/app/services/llm/model_errors.py). Defines `ModelServiceError(message, code, status_code)` (classifying HTTP status/rate limits, timeouts, connection failures, and malformed payloads) and `ModelRequestCancelled`, ensuring retry helpers never treat client disconnect or deadline cancellation as a retryable model glitch.

### `backend/app/services/llm/model_transport.py`

[Source](../backend/app/services/llm/model_transport.py). Unified JSON HTTP model transport boundary across chat, summaries, and embeddings (103 lines): when `CURRENT_TRANSPORT` is set inside `execute_cancellable`, `request_json` (`post_json` / `get_json`) delegates directly to `transport.call_json` for semaphore-gated, disconnect-cancellable async `httpx` execution; otherwise it executes synchronous `urllib` streaming bounded by monotonic `deadline`, per-chunk socket timeouts, and `MAX_REPLY_BYTES = 2 MiB`, translating HTTP 429 into explicit rate-limit errors.

### `backend/app/services/llm/chat_protocol.py`

[Source](../backend/app/services/llm/chat_protocol.py). Shared request builder `request_parts` (constructing Ollama `/api/chat` `num_ctx`/`num_predict` payloads or OpenAI-compatible `/chat/completions` `max_tokens` payloads with Bearer auth) and response validator `completion` (enforcing `done_reason == 'stop'` or `finish_reason == 'stop'` with non-empty text, rejecting truncated outputs).

### `backend/app/services/llm/llm_trace.py`

[Source](../backend/app/services/llm/llm_trace.py). Structured LLM observability tracer: binds stage labels via ContextVar `call_context(label)` (e.g., `chunk embeddings`, `requirement extraction p1/2`) so `log_request`, `log_reply`, and `log_failure` emit consistent model, size, latency, and error telemetry on logger `app.llm`.

### `backend/app/services/llm/llm_service.py`

[Source](../backend/app/services/llm/llm_service.py). Implements Settings connectivity probes `test_embedding_connection` and `test_chat_connection` plus general-purpose `chat_complete` reused across concept extraction, study item generation, exam grading, and requirement analysis (all routed through `model_transport` and instrumented with `llm_trace`).

### `backend/app/services/llm/llm_json.py`

[Source](../backend/app/services/llm/llm_json.py). Structured JSON extraction helper: `json_object` locates the outermost `{...}` dictionary; `ask_json` validates replies with caller-supplied validators and performs **at most one retry** with a strict JSON-only reminder exclusively on `JsonReplyError`, propagating transport errors, rate limits, and cancellations immediately.

### `backend/app/services/llm/bounded_llm_service.py`

[Source](../backend/app/services/llm/bounded_llm_service.py). Budget-enforced chat entry point `bounded_chat`: checks `fits_budget`, outer `CURRENT_MODEL_ADMISSION` (Agent cumulative budget), and `CURRENT_BUDGET` (hierarchical fulltext job budget) before calling the provider; uses `CURRENT_TRANSPORT` + `CURRENT_MODEL_SETTLEMENT` when cancellable or falls back to 4-slot semaphore-guarded `post_json`.

### `backend/app/services/llm/cancellable_chat_service.py`

[Source](../backend/app/services/llm/cancellable_chat_service.py). Bridge between synchronous worker threads and the async event loop: `execute_cancellable` runs blocking chat/agent workflows in a worker thread while polling client `is_disconnected` and overall deadlines; `RequestTransport` schedules `httpx` requests guarded by a 4-slot per-loop semaphore and tracks active Futures, Tasks, and registered `psycopg` connections so disconnect or timeout immediately sets `stopped`, aborts in-flight HTTP calls, cancels active PostgreSQL queries, and awaits clean worker exit.

### `backend/app/services/llm/reranker_backend.py`

[Source](../backend/app/services/llm/reranker_backend.py). Local FlashRank cross-encoder adapter: wraps `load_ranker` in re-entrant `_lock` and `@lru_cache(maxsize=2)` (restricting models to an explicit pairwise allowlist and raising `FileNotFoundError` if model files are absent from `cache_dir` so chat requests never trigger implicit internet downloads) alongside thread-safe `score`. Supports `python -m app.services.llm.reranker_backend` CLI pre-warming.

### 8.5 Academic Concepts, Study Practice, Assessments, and Mistake Center (`services/academic/`)

### `backend/app/services/academic/__init__.py`

[Source](../backend/app/services/academic/__init__.py). Package initializer for Academic domain services.

### `backend/app/services/academic/concept_service.py`

[Source](../backend/app/services/academic/concept_service.py). Extracts course concepts from document chunks and embeds them: batches chunks at `CONCEPT_BATCH_CHARS = 2400` characters by default (preventing output JSON truncation on smaller local models), validates cited chunk indices, and deduplicates concepts across chunks via NFKC + casefold `name_key` normalization while keeping the richer description.

### `backend/app/services/academic/concept_tree_service.py`

[Source](../backend/app/services/academic/concept_tree_service.py). Organizes flat project concepts into up to 10 Topics and a 4-level parent-child hierarchy: validates recursive Pydantic output, strips cycles and unknown IDs, updates topics and concept parent/order positions transactionally, and preserves omitted concepts safely as uncategorized.

### `backend/app/services/academic/study_service.py`

[Source](../backend/app/services/academic/study_service.py). Persisted study practice engine (493 lines): automatically runs one-shot concept recovery when a project has ready documents but zero concepts; selects weak concepts and generates English Flashcards or 4-option Quizzes in batches (`STUDY_BATCH_CHARS = 12000`); runs independent source verification (`verify_items` when `STUDY_VERIFY=true`) with targeted same-question repair on rejected drafts and top-up generation when verified counts fall short; exposes `prepare_study_items` (reused by Agent `draft_practice`) and `generate_study_items` (persisting rows), plus `public_payload`, `grade`, and rolling 5-attempt `mastery_score`.

### `backend/app/services/academic/review_service.py`

[Source](../backend/app/services/academic/review_service.py). Concept-level mistake explanation cache (`explain_mistakes`): requires at least one wrong attempt, serves cached explanations when total attempt count matches `based_on` and `force=False`, or synthesizes a <=2,000-char English diagnostic explanation from up to 12 missed attempts and 6 supporting course chunks.

### `backend/app/services/academic/assessment_service.py`

[Source](../backend/app/services/academic/assessment_service.py). End-to-end mock exam service (584 lines):
- `parse_template`: runs uploaded past papers through the preprocessing pipeline and prompts the LLM to infer exam title, time limit, and section types/counts/marks as a `Blueprint`.
- `generate_assessment`: distributes concepts across blueprint sections, generates `mcq`, `true_false`, `short` (with 2-4 `key_points`), and `long` (with `rubric` criteria summing to total marks), verifies source grounding, and persists the assessment and questions.
- `grade_attempt`: deterministically grades `mcq` and `true_false` items upon submission, grades `short` and `long` answers in batches of up to 6 via LLM against `model_answer` and `key_points`/`rubric` with English feedback, and updates total marks (recording `status="grading_failed"` if an LLM call fails mid-grading so `POST .../mark` can retry without losing student answers).

### `backend/app/services/academic/mistake_service.py`

[Source](../backend/app/services/academic/mistake_service.py). Unified Mistake Center service: executes a single parameterized `UNION ALL` CTE query combining missed `study_attempts` (Flashcards/Quizzes) with graded non-full-mark `assessment_attempts` questions, left-joining `mistake_review_status` (defaulting to `not_reviewed`); `update_status` acquires a `FOR KEY SHARE` project lock, verifies the target mistake exists, and upserts `review_status`.

### 8.6 Requirement Extraction, Links, Rule Matching, and Wording Lint (`services/requirements/`)

### `backend/app/services/requirements/__init__.py`

[Source](../backend/app/services/requirements/__init__.py). Package initializer for Requirement engineering services.

### `backend/app/services/requirements/requirement_service.py`

[Source](../backend/app/services/requirements/requirement_service.py). Requirement and rule extraction service (215 lines): processes chunks in `REQUIREMENT_BATCH_CHARS = 12000` batches and switches prompts by upload `category` (`CATEGORIES = ("requirements", "supporting")`) — `requirements` documents extract all five kinds (`functional`, `non_functional`, `business_rule`, `constraint`, `other`), whereas `supporting` documents extract only NFRs, business rules, and constraints without creating FRs. Merges cross-chunk citations by specification code or normalized statement and generates requirement embeddings.

### `backend/app/services/requirements/requirement_link_service.py`

[Source](../backend/app/services/requirements/requirement_link_service.py). Pairwise requirement relationship analyzer and FR-to-rule conflict detector (640 lines):
- `analyse_links`: pairs each confirmed requirement with up to 6 dense vector neighbors and 3 lexical overlap neighbors (avoiding $O(n^2)$ Cartesian blowup), classifies batches of 20 pairs via LLM into `contradiction`, `duplicate`, `refinement` (orienting the more specific item as `source_id`), or `consistent` (flagging same-scope numeric/set divergences requiring human alignment as `reconcile`), and merges deterministic antonym/numeric conflict checks before persisting.
- `sync_fr_rule_conflicts`: checks confirmed FRs against their applicable scoped and global rules for numeric threshold or obligation conflicts, supporting zero-LLM deterministic sweeps as well as targeted LLM re-checks on edited FR IDs.

### `backend/app/services/requirements/requirement_rule_service.py`

[Source](../backend/app/services/requirements/requirement_rule_service.py). Incremental LangGraph FR-to-Rule matching engine (476 lines) compiling `START -> triage -> recall -> judge -> persist -> END` over unchecked (`rule_checked_at IS NULL`) confirmed FRs and rules unless `force=True`:
- `triage`: classifies batches of 20 newly extracted rules into project-wide `global` rules versus module-specific `scoped` rules (preventing one global rule from exploding into $N$ per-FR edges).
- `recall`: pure-Python multi-bucket candidate recall (matching `feature`, embedding cosine similarity, lexical token overlap, and explicit code references) selecting up to 30 candidate scoped rules per unchecked FR.
- `judge`: concurrently evaluates FR-anchored candidate sets across `RULE_MATCH_CONCURRENCY` worker threads (default `6`, bounded `1..16`), determining applicable rules, obligation strength (`must`/`should`), and rationale while persisting incrementally per FR.
- `persist`: writes global rule rows and stamps `rule_checked_at`. See [Requirement Rule Matching](requirement-rule-matching.md).

### `backend/app/services/requirements/requirement_note_service.py`

[Source](../backend/app/services/requirements/requirement_note_service.py). Manual requirement note service `add_note`: sanitizes statement/title, embeds and inserts the manual entry (`document_id = NULL`), immediately runs incremental `analyse_links(..., only_ids=[row["id"]])`, and returns both the saved requirement and any newly detected conflict links.

### `backend/app/services/requirements/requirement_wording_service.py`

[Source](../backend/app/services/requirements/requirement_wording_service.py). Deterministic zero-LLM specification wording linter `lint_requirement`: scans requirements for 60+ untestable vague terms (`fast`, `user-friendly`, `etc.` -> `vague`), unquantified NFRs lacking metrics or standard references (`unmeasured`), missing modal obligation verbs (`no_obligation`), weak `should`/`may` phrasing on FRs (`weak`), compound multi-`shall`/`must` clauses (`compound`), and actorless passive voice (`passive`), attaching inline hints to API responses.

### `backend/app/services/requirements/requirement_chat_service.py`

[Source](../backend/app/services/requirements/requirement_chat_service.py). Fast specification QA service backing `POST /requirements/ask`: recalls up to 12 candidate requirements combining `feature` match, Jaccard token overlap, and vector similarity, injects human link resolutions (treating superseded requirements as historical context deferred to the kept requirement), and produces concise answers citing `[FR-3]` / `[#id]`; falls back to `execute_project_chat` when the project has no extracted requirements yet.

### 8.7 Table Extraction and Chart Visualization (`services/visualization/`)

### `backend/app/services/visualization/__init__.py`

[Source](../backend/app/services/visualization/__init__.py). Package initializer for table and chart visualization services.

### `backend/app/services/visualization/table_service.py`

[Source](../backend/app/services/visualization/table_service.py). Markdown table reconstruction and numeric parser: `project_tables` loads ready document chunks, calls `restore_text_from_chunks` to strip chunk overlaps and repeated synthetic headers into contiguous Markdown, extracts tables up to 400 rows via `extract_tables` with inferred titles from preceding headings/captions, and parses currency symbols, thousands separators, percentages, parenthesized negatives, and `k`/`m`/`bn` suffixes via `parse_number` to identify `numeric_columns` (>=60% numeric cells).

### `backend/app/services/visualization/chart_service.py`

[Source](../backend/app/services/visualization/chart_service.py). Structured chart builder `build_chart`: selects the target table by explicit IDs or question token overlap (raising `NoTableError` when no numeric table exists), sends headers and up to 40 sample rows to `ask_json` to choose category column `x`, 1-4 numeric `series` columns, and chart type (`line`, `grouped_bar`, `bar`, `stat`), validates all chosen columns exist in the table, normalizes line vs bar types against temporal axis heuristics, and populates `ChartResponse` directly from parsed table cell floats so the LLM cannot invent numbers.

## 9. Preprocessing Subsystem File-by-File Reference

The preprocessing subsystem normalizes heterogeneous binary and text uploads into `PreprocessResult(markdown, tool, notes, completeness)`, isolating file-format quirks ahead of chunking, summarization, and domain extraction.

### `backend/app/services/preprocessing/__init__.py`

[Source](../backend/app/services/preprocessing/__init__.py). Exports `FileType`, `PreprocessResult`, `PreprocessingError`, file-type/tool lookup helpers, `preprocessor_catalog`, and `run_preprocessing` as the single entry point for ingestion and Settings routes.

### `backend/app/services/preprocessing/base.py`

[Source](../backend/app/services/preprocessing/base.py). Defines `FileType`, `ToolStatus`, and `PreprocessResult` dataclasses, abstract base class `Preprocessor`, recoverable `PreprocessingError`, and BOM-stripping newline normalizer `decode_text`.

### `backend/app/services/preprocessing/registry.py`

[Source](../backend/app/services/preprocessing/registry.py). Statically registers five file categories and three converters: PDF, Word (`.docx/.doc`), PowerPoint (`.pptx/.ppt`), and Excel (`.xlsx/.xls`) use `docling`; Markdown & Text (`.md/.markdown/.txt`) defaults to `llm_markdown` with user-selectable `original_markdown`.

### `backend/app/services/preprocessing/service.py`

[Source](../backend/app/services/preprocessing/service.py). Provides `preprocessor_catalog` (probing converter availability in parallel via a threadpool for the Settings UI) and `run_preprocessing` (resolving user tool preferences from the original file extension before upgrading legacy `.doc/.ppt/.xls` binaries via `upgrade_legacy_office` and invoking the selected converter).

### `backend/app/services/preprocessing/original_markdown.py`

[Source](../backend/app/services/preprocessing/original_markdown.py). Zero-LLM pass-through converter `OriginalMarkdownPreprocessor`: performs UTF-8 decoding, newline normalization, and non-empty validation with `completeness="complete"`.

### `backend/app/services/preprocessing/llm_markdown.py`

[Source](../backend/app/services/preprocessing/llm_markdown.py). Token-conserving LLM formatter `LlmMarkdownPreprocessor`: masks YAML frontmatter and fenced code blocks with placeholders, formats ~2,500-char segments via `chat_complete`, and verifies exact word/CJK character frequency conservation (`Counter`) and placeholder integrity — automatically reverting to the original segment text and recording `notes` if the model alters content or invents code fences.

### `backend/app/services/preprocessing/legacy_office.py`

[Source](../backend/app/services/preprocessing/legacy_office.py). Legacy binary Office upgrader: invokes `soffice --headless --convert-to` as a shell-free argument list inside an isolated `TemporaryDirectory` and user profile (180-second timeout killing the entire process group on hang), converting `.doc/.ppt/.xls` bytes into `.docx/.pptx/.xlsx` for downstream Docling conversion.

### `backend/app/services/preprocessing/docling.py`

[Source](../backend/app/services/preprocessing/docling.py). Asynchronous HTTP client `DoclingServePreprocessor` for external Docling Serve: submits multipart jobs to `/v1/convert/file/async` (with optional `X-Api-Key`), polls `/v1/status/poll/{id}` up to `DOCLING_TIMEOUT_SECONDS=900`, and fetches Markdown from `/v1/result/{id}`; maps `partial_success` faithfully to `completeness="partial"` so downstream fulltext chat never mistakes partially converted files for complete documents.

## 10. Tests and Verification Scripts File-by-File Reference

### 10.1 Test Suite Organization and Pending `specifications/` Boundary

Workspace verification assets are divided into two collected test trees and one uncollected specification draft folder:
- `backend/tests/` (**32 files**): End-to-end HTTP + PostgreSQL (`elec5623_test`) integration tests driven by `pytest`, FastAPI `TestClient`, deterministic LLM/embedding fixtures, and local mock HTTP servers.
- `backend/unit_tests/` (**29 files**: 25 Python test modules plus 4 verification scripts/SQL files): Fast `unittest` and `MockTransport` suites exercising the LangGraph loop, 3-tier adaptive chunker, contextual vector index, query expansion/fusion, FlashRank reranking, retrieval grading, and post-answer verification (`test_contextual_index_postgres.py` and `test_embedding_index_postgres.py` additionally run against local test PostgreSQL to verify live `pgvector`/FTS SQL). Because `backend/pytest.ini` configures `testpaths = tests unit_tests` and `python_files = test_*.py *_tests.py`, running `pytest` collects both directories together.
- `backend/specifications/` (**pending design drafts excluded from the 216 active runtime/test file count**): contains `README.md`, `test_query_fusion.py`, `test_runtime_revision.py`, and `test_sparse_postgres.py`. These hold unactivated candidate specifications (dual-query retrieval orchestration, verification-triggered second-round search recovery, and body-only sparse weighting variants), are outside `pytest.ini` `testpaths`, and **must not be counted as passing active test coverage**.

### 10.2 `backend/tests/` Integration Test Suite (32 Files)

### `backend/tests/conftest.py`

[Source](../backend/tests/conftest.py). Shared integration fixture hub (640 lines): initializes `elec5623_test` and isolated storage directories, truncates tables per test, and provides `auth_client`, multi-user switching helpers, and deterministic fakes for chunk summaries, concepts, concept trees, study verification, assessments, and requirement/rule analysis.

### `backend/tests/test_agents.py`

[Source](../backend/tests/test_agents.py). 7 database-backed Agent integration tests: verifies Basic, Academic, and Requirement experts over real project rows, citation grounding, unsaved practice drafts, Requirement reference extraction, `/chat/expand`, and safe failure on concurrent document edits.

### `backend/tests/test_assessments.py`

[Source](../backend/tests/test_assessments.py). 5 mock exam integration tests: covers past-paper template parsing, multi-type exam generation, answer key hiding before submission, mixed deterministic + LLM grading, and automatic inclusion of non-full-mark questions in the Mistake Center with `review_status` updates.

### `backend/tests/test_auth.py`

[Source](../backend/tests/test_auth.py). 12 authentication integration tests: verifies immediate login after registration (no SMTP dependency), password strength rules, case-insensitive email uniqueness, cookie clearing on logout, and direct email-based password reset.

### `backend/tests/test_charts.py`

[Source](../backend/tests/test_charts.py). 6 table and chart integration tests: verifies table reconstruction from uploaded document chunks, question-driven bar/line/stat chart generation, 404 mapping when no numeric table exists, and cross-user isolation.

### `backend/tests/test_chat.py`

[Source](../backend/tests/test_chat.py). 4 classic RAG regression tests with `AGENTS_ENABLED` disabled: verifies auth guards, 404s, source citations, and unconfigured-LLM errors.

### `backend/tests/test_chat_routing.py`

[Source](../backend/tests/test_chat_routing.py). 5 chat dispatch tests: verifies `basic`, `academic`, and `requirement` route into LangGraph (both NDJSON streaming and JSON modes) while `enterprise` or `AGENTS_ENABLED=false` routes to `execute_project_chat`.

### `backend/tests/test_chunking.py`

[Source](../backend/tests/test_chunking.py). 5 standalone chunking API tests: verifies auth, non-Markdown rejection, JSON text chunking, `.md` file upload chunking, and overlap/strategy parameters.

### `backend/tests/test_collections.py`

[Source](../backend/tests/test_collections.py). 14 collection management tests: covers collection CRUD, idempotent project linking, cross-user protection, and preserving projects when a collection is deleted.

### `backend/tests/test_concept_tree.py`

[Source](../backend/tests/test_concept_tree.py). 14 concept tree tests: verifies idle post-upload auto-organization, manual reorganization, depth clamping, retention of omitted concepts, and empty-topic cleanup after document deletion.

### `backend/tests/test_concepts.py`

[Source](../backend/tests/test_concepts.py). 16 concept extraction tests: covers cross-document NFKC deduplication, chunk provenance links, JSON retry recovery, concept ID stability across re-extraction, and orphan concept cleanup.

### `backend/tests/test_documents.py`

[Source](../backend/tests/test_documents.py). 18 document lifecycle tests: covers upload, 50 MiB/51 MiB size enforcement, secure download headers, retry on failed stages, startup interrupted-document cleanup, embedding index status/rebuild routes, and conditional soft-delete preserving extracted rules/FRs.

### `backend/tests/test_evidence_boundaries.py`

[Source](../backend/tests/test_evidence_boundaries.py). 6 evidence boundary and cross-project isolation tests: verifies retrieval, fulltext, study items, and requirement citations strictly exclude other projects and soft-deleted documents.

### `backend/tests/test_frs.py`

[Source](../backend/tests/test_frs.py). 8 Functional Requirement workspace tests: verifies newly extracted FRs start as unconfirmed drafts, editing triggers immediate FR-rule conflict sync, draft deletion works, and `POST /frs/confirm` unlocks link analysis, rule matching, and Requirement Agent visibility.

### `backend/tests/test_health.py`

[Source](../backend/tests/test_health.py). 1 health smoke test verifying `/api/health` reports PostgreSQL connectivity and service payload structure.

### `backend/tests/test_llm_endpoints.py`

[Source](../backend/tests/test_llm_endpoints.py). 13 model endpoint protocol tests using local mock HTTP servers: verifies `/v1` URL deduplication, Ollama vs OpenAI payload shapes, and empty/disconnected/non-JSON error handling.

### `backend/tests/test_llm_logging.py`

[Source](../backend/tests/test_llm_logging.py). 4 observability tests verifying `llm_trace` emits stage labels, durations, JSON retries, and HTTP 429 rate-limit diagnostics on logger `app.llm`.

### `backend/tests/test_preprocessing.py`

[Source](../backend/tests/test_preprocessing.py). 54 preprocessing tests: covers extension mapping, per-user converter preferences, async Docling polling and `partial` status mapping, LLM Markdown token-conservation fallback, LibreOffice legacy upgrades, and timeout process-group termination.

### `backend/tests/test_profile.py`

[Source](../backend/tests/test_profile.py). 12 profile management tests: covers nickname trimming, phone validation, birthday bounds, nullable field clearing, and user isolation.

### `backend/tests/test_projects.py`

[Source](../backend/tests/test_projects.py). 18 project management tests: covers creating all four `expert` modes, immutability of `expert` after creation, pin/archive toggles, empty PATCH rejection, and cascading storage cleanup on delete.

### `backend/tests/test_requirement_chat.py`

[Source](../backend/tests/test_requirement_chat.py). 6 `/requirements/ask` tests: verifies requirement recall, respect for human conflict resolutions, citation formatting, and fallback to document chat when no requirements exist.

### `backend/tests/test_requirement_export.py`

[Source](../backend/tests/test_requirement_export.py). 2 export tests verifying Markdown, CSV, and JSON downloads of project requirements, applicable rules, and confirmation states.

### `backend/tests/test_requirement_links.py`

[Source](../backend/tests/test_requirement_links.py). 16 pairwise link analysis tests: covers duplicate, refinement, and contradiction detection, deterministic numeric mismatch checks, manual resolution persistence, and state preservation across re-analysis.

### `backend/tests/test_requirement_notes.py`

[Source](../backend/tests/test_requirement_notes.py). 6 manual requirement note tests: verifies note creation without a source document, embedding generation, immediate incremental conflict detection, and note deletion.

### `backend/tests/test_requirement_rules.py`

[Source](../backend/tests/test_requirement_rules.py). 21 LangGraph rule-matching tests: verifies `triage` global vs scoped classification, multi-bucket recall, `judge` strength assignment, scoped rule confirm/reject, per-FR global rule `override` (`dismissed`), rule deletion, and FR-rule conflict hints.

### `backend/tests/test_requirement_wording.py`

[Source](../backend/tests/test_requirement_wording.py). 2 static wording lint tests verifying `vague`, `unmeasured`, `weak`, `compound`, and `passive` hints on requirement list responses.

### `backend/tests/test_requirements.py`

[Source](../backend/tests/test_requirements.py). 15 requirement extraction and upload-channel tests: verifies `requirements` vs `supporting` extraction rules, cross-chunk deduplication, manual re-analysis, vector similarity lookup, and source chunk provenance.

### `backend/tests/test_retrieval.py`

[Source](../backend/tests/test_retrieval.py). 4 hybrid retrieval API tests: verifies extractive summary helper behavior, retrieval auth, and RRF ranking combining per-chunk summaries and vectors.

### `backend/tests/test_review.py`

[Source](../backend/tests/test_review.py). 5 mistake review explanation tests: verifies source-grounded explanations, `based_on` cache hits, automatic invalidation after new wrong attempts, and `force=True` refresh.

### `backend/tests/test_settings.py`

[Source](../backend/tests/test_settings.py). 6 LLM settings tests: verifies default seeding on first read, settings updates, dimension validation, and Chat/Embedding connection probes.

### `backend/tests/test_storage.py`

[Source](../backend/tests/test_storage.py). 12 storage resilience tests: verifies S3 outage 503s and 15-second cooldown recovery, strict refusal to silently fall back to local disk in S3 mode, local path-traversal blocking, and `/api/health` status reporting.

### `backend/tests/test_study.py`

[Source](../backend/tests/test_study.py). 27 study practice tests: covers Flashcard/Quiz generation, source verification filtering, answer hiding and grading reveal, rolling 5-attempt mastery calculation, bookmark/mistake flags, and orphan cleanup on document deletion.

### 10.3 `backend/unit_tests/` Offline Unit, Protocol, and Specialized Suites (29 Files)

### `backend/unit_tests/agents_tests.py`

[Source](../backend/unit_tests/agents_tests.py). Core offline LangGraph Agent suite (1,022 lines, **60 test methods**): executes the compiled StateGraph against controlled model/DB doubles, verifying Basic/Academic/Requirement tool allowlists, strict schema rejection of forged `user_id`/`project_id`, cross-project and soft-delete isolation, mandatory `top_k=5` initial retrieval, two-phase `decision`/`answer` calls, provider completion token `settle` accounting, `content_reference` deduplication, whole-item budget trimming with `ctx.sources` rollback, stall convergence, OpenAI/Ollama native `tool_calls` parsing, `review-mistakes` tools and `SKILL.md` loading, and NDJSON streaming with bounded `request`/`response` previews and disconnect cancellation.

### `backend/unit_tests/test_adaptive_chunker.py`

[Source](../backend/unit_tests/test_adaptive_chunker.py). 16 adaptive chunker unit tests: verifies 3-tier profiling selection, heading `context_header` breadcrumbs, intact fenced code blocks and wide tables, automatic continuation table headers, lossless `restore_text_from_chunks`, and `fulltext_service` span acceptance of overlaps and synthetic table headers.

### `backend/unit_tests/test_concept_model_limits.py`

[Source](../backend/unit_tests/test_concept_model_limits.py). 2 unit tests verifying `CONCEPT_BATCH_CHARS = 2400` batch sizing and output token bounds.

### `backend/unit_tests/test_contextual_index.py`

[Source](../backend/unit_tests/test_contextual_index.py). 11 contextual embedding input and retrieval-branch unit tests: verifies bracketed `Context` summary + `context_header` + chunk body assembly, `embedding_input_hash` stability, `embedding_profile` compatibility filtering, and raising `RetrievalSearchError` instead of returning zero-score fallback chunks when all branches fail.

### `backend/unit_tests/test_contextual_index_postgres.py`

[Source](../backend/unit_tests/test_contextual_index_postgres.py). 1 live PostgreSQL contextual index test verifying `summary` and `context_header` participation in `pgvector` + FTS hybrid search and profile isolation after model switches.

### `backend/unit_tests/test_document_chat.py`

[Source](../backend/unit_tests/test_document_chat.py). 58 non-agent document routing and fulltext QA unit tests: covers route classification, single-document fulltext QA, UTF-8 byte admission budgets, SHA-256/version tamper rejection, pre-ranking SQL scope filtering, and concurrency semaphores.

### `backend/unit_tests/test_document_repositories.py`

[Source](../backend/unit_tests/test_document_repositories.py). 5 repository unit tests verifying transaction locks, vector dimension consistency checks, and stage transition contracts in `repositories/documents.py` and `document_chunks.py`.

### `backend/unit_tests/test_embedding_index.py`

[Source](../backend/unit_tests/test_embedding_index.py). 10 vector index management unit tests: verifies `index_status` profile reporting, preserving existing embeddings when any chunk fails during rebuild, and 409 conflict guards on concurrent document/settings mutations.

### `backend/unit_tests/test_embedding_index_postgres.py`

[Source](../backend/unit_tests/test_embedding_index_postgres.py). 1 live PostgreSQL atomic rebuild test verifying `replace_chunk_embeddings` updates vectors and profiles in place without altering `chunk_id` foreign keys referenced by concepts or study items.

### `backend/unit_tests/test_hierarchy.py`

[Source](../backend/unit_tests/test_hierarchy.py). 18 hierarchical long-document QA and cancellable transport tests: verifies gap-free contiguous span partitioning, upfront `JobBudget` rejection, quoted-literal window readbacks, `MockTransport` disconnect/timeout cancellation, and `psycopg` query cancellation registration.

### `backend/unit_tests/test_ingestion_service.py`

[Source](../backend/unit_tests/test_ingestion_service.py). 3 ingestion orchestration unit tests verifying stage progression order, chunk-summary fallback handling, and clean `failed` transitions on unhandled errors.

### `backend/unit_tests/test_knowledge_expansion.py`

[Source](../backend/unit_tests/test_knowledge_expansion.py). 3 unit tests for `knowledge_expansion_service` verifying pre/post ownership checks, `ModelLimits`, and prompt-injection guardrails.

### `backend/unit_tests/test_model_diagnostics.py`

[Source](../backend/unit_tests/test_model_diagnostics.py). 8 unit tests verifying `agents/model.py` classification of truncated replies, content-filter refusals, empty completions, and malformed structures without leaking raw text into logs.

### `backend/unit_tests/test_model_failures.py`

[Source](../backend/unit_tests/test_model_failures.py). 6 error-propagation unit tests verifying `ModelServiceError` and `ModelRequestCancelled` are never swallowed or retried across JSON parsing, retrieval, and index rebuilds.

### `backend/unit_tests/test_model_transport.py`

[Source](../backend/unit_tests/test_model_transport.py). 7 unit tests for `model_transport.py` verifying `CURRENT_TRANSPORT` delegation, synchronous `urllib` monotonic deadlines, the 2 MiB reply cap, and HTTP 429 rate-limit translation.

### `backend/unit_tests/test_query_expansion.py`

[Source](../backend/unit_tests/test_query_expansion.py). 13 concept-aware query expansion unit tests verifying neighbor truncation, English term deduplication/cleaning, budget-shortfall skipping, and silent fallback on provider failure.

### `backend/unit_tests/test_query_fusion.py`

[Source](../backend/unit_tests/test_query_fusion.py). 3 unit tests for `fuse_query_results` verifying equal-weight RRF merging, primary-query tie breaking, and cross-variant chunk text consistency checks.

### `backend/unit_tests/test_reranker.py`

[Source](../backend/unit_tests/test_reranker.py). 8 FlashRank reranker unit tests verifying disabled bypass, candidate pool sizing, bijective score reordering, and clean fallback to RRF order on missing weights, mismatched indices, or non-finite scores.

### `backend/unit_tests/test_retrieval_grader.py`

[Source](../backend/unit_tests/test_retrieval_grader.py). 10 Evidence Grader and follow-up search unit tests verifying SHA-256 fingerprint caching, the 2-call grading cap, `sufficient` -> `partial` clamping above 20 sources, and single server-injected `top_k=5` follow-up search preserving original question context and `document_ids`.

### `backend/unit_tests/test_retrieval_revision.py`

[Source](../backend/unit_tests/test_retrieval_revision.py). 9 unit tests verifying stale `retrieval_assessment` stripping, skipping Grader during `revision-*` phases, and duplicate follow-up query suppression.

### `backend/unit_tests/test_runtime_reservations.py`

[Source](../backend/unit_tests/test_runtime_reservations.py). 3 unit tests verifying `AgentContext.reserves` holds back exact downstream `answer` and `verification` quotas when `VERIFICATION_ENABLED` is toggled on or off.

### `backend/unit_tests/test_sparse_search.py`

[Source](../backend/unit_tests/test_sparse_search.py). 6 sparse feature extraction unit tests verifying stopword removal, preservation of code paths/identifiers/version strings, quoted phrase extraction, and parameterized SQL construction.

### `backend/unit_tests/test_study_recovery.py`

[Source](../backend/unit_tests/test_study_recovery.py). 11 study generation recovery unit tests verifying zero-concept auto-extraction, targeted same-stem repair of unverified drafts, top-up generation for short batches, and rejecting missing verifier verdicts.

### `backend/unit_tests/test_summary_budget.py`

[Source](../backend/unit_tests/test_summary_budget.py). 9 per-chunk summary budget and readiness unit tests verifying 10% multilingual token budgets, clean word-boundary trimming, zero-budget skipping on tiny chunks, cross-batch index alignment, and Ollama `/api/tags` verification even under pytest.

### `backend/unit_tests/test_verification.py`

[Source](../backend/unit_tests/test_verification.py). 27 post-answer verification and revision unit tests covering all 4 support verdicts, single toolless JSON revision and re-verification, `revision_not_applied` rejection of unchanged drafts, `feedback_resolved` gating, timeout preservation of the last reviewed answer, progress event attribution, and minimum `top_k` floor enforcement.

### `backend/unit_tests/hierarchy_dry_run.py`

[Source](../backend/unit_tests/hierarchy_dry_run.py). Standalone dry-run script printing group counts, merge widths, worst-case call/input/output totals, and admission decisions for 40,000- and 95,000-char synthetic documents across multiple context window sizes.

### `backend/unit_tests/generate_scope_sql.py`

[Source](../backend/unit_tests/generate_scope_sql.py). Helper script capturing the exact parameterized SQL emitted by production `hybrid_search_chunks` and writing a self-contained PostgreSQL verification script to `/tmp/scope_check.sql`.

### `backend/unit_tests/scope_check.sql`

[Source](../backend/unit_tests/scope_check.sql). Standalone SQL verification script inserting an out-of-scope distractor vector closer than in-scope chunks and asserting `document_ids` filtering occurs before Top-K ranking.

### `backend/unit_tests/run_postgres_check.sh`

[Source](../backend/unit_tests/run_postgres_check.sh). Ephemeral local-socket PostgreSQL verification script for isolated Linux environments, asserting idempotent execution of `init.sql`, `fulltext_schema.sql`, and `scope_check.sql`.

## 11. Configuration, Deployment, Troubleshooting, and Boundaries

### 11.1 Infrastructure and Domain Environment Variables

The backend reads environment variables directly via `os.environ` / `os.getenv` (`compose.yaml` injects the root `.env` into containers automatically; bare-metal `uvicorn` or `pytest` runs use exported shell variables). Per-user model URLs, model names, and API keys live in the database `user_settings` table, with `OPENAI_API_KEY` acting as an optional fallback for online providers when a user's stored key is blank. Legacy unused `SMTP_*` variables have been completely removed.

| Variable | Default / Behavior | Consuming Module and Purpose |
|---|---|---|
| `DATABASE_URL` / `DB_PORT` | Local fallback `localhost:5433/elec5623` | `database.py`; points to `db:5432` inside Docker Compose |
| `AUTH_SECRET_KEY` | Includes local dev fallback secret | `auth.py`; must be replaced with a high-entropy secret in production |
| `AUTH_COOKIE_SECURE` | `false` | `routers/auth.py`; set to `true` behind HTTPS |
| `CORS_ORIGINS` | `http://localhost:5173` | `main.py`; comma-separated allowed frontend origins |
| `LOG_LEVEL` / `LOG_FILE` | `INFO` (`WARNING` under pytest) / unset | `core/logging_config.py`; appends to `LOG_FILE` when set |
| `REDIS_URL` / `REDIS_PORT` | `redis://localhost:6379/0` | `routers/health.py` readiness check |
| `STORAGE_BACKEND` | `s3` (or `local`) | `storage_service.py`; `s3` fails fast with 503 on outage without writing to local disk |
| `S3_ENDPOINT_URL` / `S3_BUCKET_NAME` / `S3_REGION` | `http://localhost:9000` / `knowledge-hub` / `us-east-1` | `storage_service.py` (`http://storage:9000` RustFS in Compose) |
| `S3_ACCESS_KEY` / `S3_SECRET_KEY` | Development defaults | `storage_service.py`; real credentials are never reproduced here |
| `LOCAL_UPLOAD_DIR` | `<backend>/uploads` | `storage_service.py` when `STORAGE_BACKEND=local` |
| `DOCLING_SERVE_URL` / `DOCLING_SERVE_API_KEY` | `http://localhost:5001` / empty | `preprocessing/docling.py` |
| `DOCLING_TIMEOUT_SECONDS` | `900` | `preprocessing/docling.py` total async conversion polling timeout (seconds) |
| `LIBREOFFICE_PATH` | Auto-detects `soffice` / `libreoffice` | `preprocessing/legacy_office.py` |
| `SSL_VERIFY` / `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE` | `true` / empty | `core/security.py` custom CA bundle or corporate proxy TLS toggle |
| `OPENAI_API_KEY` | Empty | Online API key fallback in `chat_protocol.py`, `llm_service.py`, `summary_service.py`, `rag_service.py` |
| `CONCEPT_BATCH_CHARS` | `2400` | `academic/concept_service.py` per-batch character budget for concept extraction |
| `STUDY_BATCH_CHARS` / `STUDY_VERIFY` | `12000` / `true` | `academic/study_service.py` generation batch size and independent source verification toggle |
| `REQUIREMENT_BATCH_CHARS` | `12000` | `requirements/requirement_service.py` per-batch character budget for requirement/rule extraction |
| `RULE_MATCH_CONCURRENCY` | `6` (`1..16`) | `requirements/requirement_rule_service.py` worker concurrency in the `judge` node |
| `RERANKER_ENABLED` | `false` | `rag/reranker_service.py` toggle for local FlashRank cross-encoder reranking |
| `RERANKER_MODEL` / `RERANKER_CACHE_DIR` | `ms-marco-TinyBERT-L-2-v2` / `/tmp/expertagent-reranker` | `reranker_service.py` (`compose.yaml` mounts a named volume at `/app/model_cache/reranker`) |

> **Note (Per-Chunk Summary Budgets)**: Contextual per-chunk summaries (`summary_service.py`) compute dynamic budgets directly in code as `approx_token_count(chunk) // 10` (10% token cap) with fixed batching constants (max 8 chunks / 6,000 chars per batch); no `SUMMARY_*` environment variables are required.

### 11.2 Agent, Verification, Agentic Retrieval, and Fulltext Variables

| Variable | Source Default | Allowed Range / Type | Purpose |
|---|---:|---|---|
| `AGENTS_ENABLED` | `true` | `true` / `false` | Routes `basic`, `academic`, and `requirement` chat requests into LangGraph |
| `AGENT_CONTEXT_UNITS` | `65536` | `4096..200000` | Conservative per-call UTF-8 context admission budget |
| `AGENT_OUTPUT_TOKENS` | `4096` | `256..8192` | Output token reservation for normal `answer` calls |
| `AGENT_DECISION_OUTPUT_TOKENS` | `1024` | `128..4096` | Output token reservation for tool-calling `decision` calls |
| `AGENT_VERIFICATION_OUTPUT_TOKENS` | `1024` | `256..4096` | Output token reservation for post-answer support verification |
| `AGENT_REVISION_OUTPUT_TOKENS` | `4096` | `256..8192` | Output token reservation for verification-driven toolless revisions |
| `AGENT_MAX_ROUNDS` | `6` | `1..12` | Maximum `agent` node iterations in the main StateGraph |
| `AGENT_MAX_TOOL_CALLS` | `8` | `1..24` | Per-request total tool-call cap (including initial search and grader follow-up) |
| `AGENT_MAX_MODEL_CALLS` | `12` | `2..64` | Per-request total model-call cap across expansion, grading, decision, answer, verification, and revision |
| `AGENT_MAX_TOTAL_INPUT_UNITS` | `300000` | `8192..2000000` | Cumulative input admission units per request |
| `AGENT_MAX_TOTAL_OUTPUT_TOKENS` | `20000` | `1024..100000` | Cumulative reserved/settled output tokens per request |
| `AGENT_TIMEOUT_SECONDS` | `180` | `10..180` | End-to-end wall-clock deadline for an Agent chat request (seconds) |
| `AGENT_DECISION_TIMEOUT_SECONDS` | `30` | `1..180` | Per-call timeout for `decision` stage (seconds) |
| `AGENT_ANSWER_TIMEOUT_SECONDS` | `60` | `1..180` | Per-call timeout for `answer` stage (seconds) |
| `AGENT_VERIFICATION_TIMEOUT_SECONDS` | `30` | `1..180` | Per-call timeout for `verification` stage (seconds) |
| `AGENT_REVISION_TIMEOUT_SECONDS` | `60` | `1..180` | Per-call timeout for `revision` stage (seconds) |
| `VERIFICATION_ENABLED` | `true` | `true` / `false` | Enables post-generation support verification |
| `VERIFICATION_MAX_REVISIONS` | `1` | `0..3` | Maximum toolless revision passes when verification flags repairable issues (`0` = verify only) |
| `VERIFICATION_MAX_ROUNDS` / `VERIFICATION_MAX_TOOL_CALLS` | `4` / `6` | `1..6` / `0..12` | Validated `AgentConfig` fields; current verification revisions always run with empty tools |
| `QUERY_EXPANSION_ENABLED` | `true` | `true` / `false` | Enables concept-aware pre-search English query expansion |
| `QUERY_EXPANSION_OUTPUT_TOKENS` / `QUERY_EXPANSION_TIMEOUT_SECONDS` | `512` / `10` | `128..1024` / `1..30` | Output budget and timeout (seconds) for Query Expansion |
| `RETRIEVAL_GRADER_ENABLED` | `true` | `true` / `false` | Enables pre-answer retrieval sufficiency grading and up to 1 follow-up search |
| `RETRIEVAL_GRADER_OUTPUT_TOKENS` / `RETRIEVAL_GRADER_TIMEOUT_SECONDS` | `1536` / `15` | `256..4096` / `1..30` | Output budget and timeout (seconds) for the Evidence Grader |
| `DOCUMENT_FULLTEXT_ENABLED` | `false` | `true` / `false` | Persists normalized Markdown and chunk spans in `document_fulltexts` during ingestion |
| `DOCUMENT_CHAT_ROUTING_ENABLED` | `false` | `true` / `false` | Enables non-agent route classification (also required to expose Agent `analyze_document`) |
| `DOCUMENT_FULLTEXT_CHAT_ENABLED` | `false` | `true` / `false` | Enables single-document fulltext QA and exposes Agent `read_document` / `analyze_document` |
| `DOCUMENT_HIERARCHY_ENABLED` | `false` | `true` / `false` | Enables hierarchical map-reduce QA for oversized documents (tuned via `DOCUMENT_HIERARCHY_*`) |
| `DOCUMENT_CHAT_MODEL_LIMITS` | `{}` | JSON string | Per-`"provider/model"` context, output, and timeout overrides for non-agent fulltext QA |
| `DOCUMENT_CHAT_ROUTER_OUTPUT_TOKENS` / `DOCUMENT_CHAT_ROUTER_TIMEOUT_SECONDS` | `256` / `10` | int / float seconds | Output cap and timeout for non-agent route classification |

> **Note (Duplicate Key in `.env.example`)**: The root `.env.example` currently lists `VERIFICATION_MAX_REVISIONS` twice (`3` on line 43 and `1` on line 57). Under standard dotenv and Docker Compose parsing, line 57 (`VERIFICATION_MAX_REVISIONS=1`) wins, matching `compose.yaml` and `AgentConfig`'s default of `1`; remove the duplicate line if customizing `.env` locally.

### 11.3 Deployment, Reranker Pre-Warming, and Running Tests

1. **Docker Compose (Recommended Development Workflow)**:
   Root [compose.yaml](../compose.yaml) orchestrates `db` (`pgvector/pgvector:pg16`, mapped to host `127.0.0.1:5433->5432` by default), `redis` (`redis:7-alpine`), `storage` (`rustfs/rustfs:1.0.1` on ports `9000`/`9001`), `backend` (port `8000`, mounting `app`, `tests`, `unit_tests`, `pytest.ini`, and the `reranker_models` cache volume), and `frontend` (port `5173`):
   ```bash
   cp .env.example .env
   docker compose up -d --build
   ```
   Before setting `RERANKER_ENABLED=true`, explicitly pre-download FlashRank weights into the cache directory (chat requests never download weights implicitly):
   ```bash
   docker compose exec backend python -m app.services.llm.reranker_backend
   ```

2. **Local Execution and Test Suites**:
   ```bash
   cd backend
   python -m pip install -r requirements.txt -r requirements-dev.txt
   python -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload
   ```
   - **Pure offline unit tests (no PostgreSQL required — excluding the two `*_postgres.py` modules)**:
     ```bash
     cd backend
     python -m pytest unit_tests --ignore=unit_tests/test_contextual_index_postgres.py --ignore=unit_tests/test_embedding_index_postgres.py
     ```
   - **Full test suite (`tests/` + `unit_tests/`, all 61 files)**: requires a reachable local PostgreSQL instance with `pgvector` enabled and permission to create/reset `elec5623_test`:
     ```bash
     cd backend
     python -m pytest
     ```

### 11.4 Troubleshooting Common Issues

| Symptom | First Places to Check | Root Cause and Resolution |
|---|---|---|
| Upload returns `201` but document transitions to `failed` | `documents.processing_stage` / `error_message`, `app.llm` logs | `201` only confirms raw storage upload; inspect the failing stage (`preprocessing`, `chunking`, `summary`, `embedding`, `concepts`, `requirements`), fix converter/model settings, and click Retry |
| Dense search returns no hits or warns `embedding_reindex_required` after changing embedding models | `GET /documents/{id}/embedding-index`, `repositories/retrieval.py` | Retrieval strictly isolates incompatible `embedding_profile` spaces; call `POST /documents/{id}/embedding-index/rebuild` to re-embed chunks in place without re-uploading |
| Retrieval returns `status="failed"` | `retrieval_service.py`, `repositories/retrieval.py` | All requested retrieval branches failed (e.g., `mode="dense"` with failed query embedding or zero compatible chunk vectors); legacy zero-score early-chunk fallbacks were intentionally removed |
| `reranker_unavailable` warning after enabling `RERANKER_ENABLED=true` | `reranker_backend.py`, `RERANKER_CACHE_DIR` | FlashRank model files are missing from the cache directory; run `python -m app.services.llm.reranker_backend` and verify volume paths match |
| Asking a question in Chinese or another language yields an English reply | `agents/experts/base.py`, `rag_service.py` | Expected behavior under the system-wide English-only output rule across Agent, RAG, fulltext, and study prompts |
| Requirement Agent cannot see newly extracted Functional Requirements | `routers/frs.py`, `agents/tools/requirement.py` | Document-extracted FRs start as unconfirmed drafts (`confirmed_at IS NULL`); confirm them in the FR panel (`POST /frs/confirm`) so rule matching and `list_requirements` include them |
| Rules or FRs persist after deleting a source document | `routers/documents.py`, `repositories/documents.py` | `DELETE /documents/{id}` defaults to `delete_rules=false, delete_frs=false`, performing a soft delete (`deleted_at` set) to preserve curated requirements and source filenames; pass explicit flags to purge them |
| Missing table or column errors on an existing database | `database/init.sql` vs `app/database.py` | Existing volumes rely on idempotent `initialize_database()` in `app/database.py` (and `study_review_events` / `mistake_review_status` are created exclusively there); verify FastAPI lifespan startup ran |

### 11.5 Current Implementation Boundaries and Engineering Caveats

1. **Course-Demo Password Reset Simplification**: SMTP verification has been removed; `/register` activates accounts immediately and `/api/auth/reset-password` resets passwords by registered email without signed email tokens. Signed token verification must be added before any public internet deployment.
2. **Dual-Track Schema Maintenance**: `backend/database/init.sql` (25 tables) bootstraps fresh PostgreSQL containers while `backend/app/database.py` (all 27 tables + incremental `ALTER TABLE` statements + savepoint-guarded HNSW index) upgrades existing databases at startup without Alembic migrations. Schema changes must be kept synchronized in both places.
3. **Conditional Soft-Delete and Cross-Store Non-Atomicity**: Documents retaining extracted rules/FRs use soft-delete (`deleted_at IS NOT NULL`), requiring `deleted_at IS NULL` predicates on all active document queries; meanwhile PostgreSQL transactions cannot wrap physical S3 object deletion, so abrupt crashes during hard deletes can leave orphan S3 objects.
4. **Unified Model Transport vs In-Process Background Tasks**: Chat, chunk summaries, and embeddings share `model_transport.py` (supporting immediate disconnect cancellation and query abort inside `execute_cancellable`), whereas ingestion, concept-tree organization, and rule matching run inside single-process FastAPI `BackgroundTasks`. Container restarts interrupt in-flight background jobs (marked `failed` on next startup by `fail_interrupted_documents()` for manual retry).
5. **Stateless Chat History and No LLM History Summarization**: Clients submit conversation `history` per request; LangGraph runs without a persistent checkpointer and does not summarize multi-turn chat history with an LLM (see Section 14).
6. **Unconstrained Default `vector` Columns**: `document_chunks.embedding`, `concepts.embedding`, and `requirements.embedding` default to unconstrained `vector` types to accommodate varying provider dimensions; `database.py` includes a savepoint-guarded HNSW index statement for `requirements.embedding`, which only takes effect once a deployment pins a fixed `vector(n)` dimension.

### 11.6 Quick Index for Common Maintenance Tasks

| Maintenance Goal | Primary Files to Edit | Coupled Locations to Verify |
|---|---|---|
| Add a 4th LangGraph expert | New module in `agents/experts/` + register in `experts/__init__.py` | `schemas/project.py`, `schemas/chat.py`, dispatch check in `routers/chat.py`, tool allowlist in `tools/registry.py` |
| Add a new Agent tool | Domain module in `agents/tools/` with strict `Arguments` schema | `tools/registry.py`, expert `tool_names`, `observations.py` budget admission, and `unit_tests/agents_tests.py` |
| Change contextual embedding format | `core/embedding_input.py` (bump `INPUT_STRATEGY` version) | `ingestion_service.py`, `indexing_service.py`, compatibility checks in `repositories/retrieval.py`, and contextual index tests |
| Add or alter a SQL table/column | `database/init.sql` + `app/database.py` (`initialize_database`) | `app/repositories/*` (if touching documents/chunks/retrieval), `schemas/`, and table truncation in `tests/conftest.py` |
| Promote a draft in `specifications/` | Align draft with current architecture and move into `tests/` or `unit_tests/` | Update `schemas/`, routers, and services; never cite uncollected `specifications/` files as active test coverage |

## 12. Auto-Extracted Source Reference Appendix

The following indices are statically generated from the current workspace Python AST, SQL DDL, and file manifest without importing the application, running startup hooks, or reading `.env`. They are intended for coverage verification and rapid navigation. Function and test counts are static AST counts; pytest parametrization, fixtures, and runtime markers affect executed test counts.

<!-- GENERATED_BACKEND_REFERENCE -->

### 12.1 Complete File Manifest and Line Counts

Line counts indicate module size rather than complexity or quality; empty package initializers are included (`evaluation/` datasets and `specifications/` pending drafts are excluded from the runtime source index).

| File | Lines | Static Test Functions |
|---|---:|---:|
| [backend/.dockerignore](../backend/.dockerignore) | 4 | — |
| [backend/Dockerfile](../backend/Dockerfile) | 21 | — |
| [backend/app/__init__.py](../backend/app/__init__.py) | 10 | — |
| [backend/app/agents/__init__.py](../backend/app/agents/__init__.py) | 1 | — |
| [backend/app/agents/config.py](../backend/app/agents/config.py) | 95 | — |
| [backend/app/agents/context.py](../backend/app/agents/context.py) | 205 | — |
| [backend/app/agents/experts/__init__.py](../backend/app/agents/experts/__init__.py) | 9 | — |
| [backend/app/agents/experts/academic.py](../backend/app/agents/experts/academic.py) | 23 | — |
| [backend/app/agents/experts/base.py](../backend/app/agents/experts/base.py) | 65 | — |
| [backend/app/agents/experts/basic.py](../backend/app/agents/experts/basic.py) | 8 | — |
| [backend/app/agents/experts/requirement.py](../backend/app/agents/experts/requirement.py) | 16 | — |
| [backend/app/agents/graph.py](../backend/app/agents/graph.py) | 21 | — |
| [backend/app/agents/model.py](../backend/app/agents/model.py) | 135 | — |
| [backend/app/agents/nodes.py](../backend/app/agents/nodes.py) | 180 | — |
| [backend/app/agents/observations.py](../backend/app/agents/observations.py) | 73 | — |
| [backend/app/agents/runtime.py](../backend/app/agents/runtime.py) | 77 | — |
| [backend/app/agents/skills/__init__.py](../backend/app/agents/skills/__init__.py) | 9 | — |
| [backend/app/agents/skills/review-mistakes/SKILL.md](../backend/app/agents/skills/review-mistakes/SKILL.md) | 93 | — |
| [backend/app/agents/state.py](../backend/app/agents/state.py) | 8 | — |
| [backend/app/agents/tools/__init__.py](../backend/app/agents/tools/__init__.py) | 9 | — |
| [backend/app/agents/tools/academic.py](../backend/app/agents/tools/academic.py) | 103 | — |
| [backend/app/agents/tools/base.py](../backend/app/agents/tools/base.py) | 43 | — |
| [backend/app/agents/tools/documents.py](../backend/app/agents/tools/documents.py) | 107 | — |
| [backend/app/agents/tools/registry.py](../backend/app/agents/tools/registry.py) | 26 | — |
| [backend/app/agents/tools/requirement.py](../backend/app/agents/tools/requirement.py) | 71 | — |
| [backend/app/agents/verification.py](../backend/app/agents/verification.py) | 300 | — |
| [backend/app/auth.py](../backend/app/auth.py) | 39 | — |
| [backend/app/core/__init__.py](../backend/app/core/__init__.py) | 3 | — |
| [backend/app/core/document_chat.py](../backend/app/core/document_chat.py) | 47 | — |
| [backend/app/core/document_hierarchy.py](../backend/app/core/document_hierarchy.py) | 91 | — |
| [backend/app/core/embedding_identity.py](../backend/app/core/embedding_identity.py) | 25 | — |
| [backend/app/core/embedding_input.py](../backend/app/core/embedding_input.py) | 27 | — |
| [backend/app/core/endpoints.py](../backend/app/core/endpoints.py) | 10 | — |
| [backend/app/core/logging_config.py](../backend/app/core/logging_config.py) | 69 | — |
| [backend/app/core/security.py](../backend/app/core/security.py) | 38 | — |
| [backend/app/core/sparse_search.py](../backend/app/core/sparse_search.py) | 58 | — |
| [backend/app/core/upload_limit.py](../backend/app/core/upload_limit.py) | 37 | — |
| [backend/app/database.py](../backend/app/database.py) | 2563 | — |
| [backend/app/dependencies.py](../backend/app/dependencies.py) | 23 | — |
| [backend/app/fulltext_schema.sql](../backend/app/fulltext_schema.sql) | 12 | — |
| [backend/app/main.py](../backend/app/main.py) | 132 | — |
| [backend/app/repositories/__init__.py](../backend/app/repositories/__init__.py) | 1 | — |
| [backend/app/repositories/common.py](../backend/app/repositories/common.py) | 11 | — |
| [backend/app/repositories/document_chunks.py](../backend/app/repositories/document_chunks.py) | 89 | — |
| [backend/app/repositories/documents.py](../backend/app/repositories/documents.py) | 182 | — |
| [backend/app/repositories/embedding_index.py](../backend/app/repositories/embedding_index.py) | 63 | — |
| [backend/app/repositories/retrieval.py](../backend/app/repositories/retrieval.py) | 127 | — |
| [backend/app/routers/__init__.py](../backend/app/routers/__init__.py) | 36 | — |
| [backend/app/routers/assessments.py](../backend/app/routers/assessments.py) | 262 | — |
| [backend/app/routers/auth.py](../backend/app/routers/auth.py) | 97 | — |
| [backend/app/routers/charts.py](../backend/app/routers/charts.py) | 53 | — |
| [backend/app/routers/chat.py](../backend/app/routers/chat.py) | 102 | — |
| [backend/app/routers/chunking.py](../backend/app/routers/chunking.py) | 68 | — |
| [backend/app/routers/collections.py](../backend/app/routers/collections.py) | 62 | — |
| [backend/app/routers/concepts.py](../backend/app/routers/concepts.py) | 64 | — |
| [backend/app/routers/documents.py](../backend/app/routers/documents.py) | 298 | — |
| [backend/app/routers/frs.py](../backend/app/routers/frs.py) | 124 | — |
| [backend/app/routers/health.py](../backend/app/routers/health.py) | 35 | — |
| [backend/app/routers/preprocessors.py](../backend/app/routers/preprocessors.py) | 36 | — |
| [backend/app/routers/projects.py](../backend/app/routers/projects.py) | 74 | — |
| [backend/app/routers/requirements.py](../backend/app/routers/requirements.py) | 525 | — |
| [backend/app/routers/retrieval.py](../backend/app/routers/retrieval.py) | 44 | — |
| [backend/app/routers/settings.py](../backend/app/routers/settings.py) | 44 | 2 |
| [backend/app/routers/study.py](../backend/app/routers/study.py) | 255 | — |
| [backend/app/schemas/__init__.py](../backend/app/schemas/__init__.py) | 60 | — |
| [backend/app/schemas/assessment.py](../backend/app/schemas/assessment.py) | 119 | — |
| [backend/app/schemas/auth.py](../backend/app/schemas/auth.py) | 83 | — |
| [backend/app/schemas/chart.py](../backend/app/schemas/chart.py) | 54 | — |
| [backend/app/schemas/chat.py](../backend/app/schemas/chat.py) | 55 | — |
| [backend/app/schemas/chunking.py](../backend/app/schemas/chunking.py) | 28 | — |
| [backend/app/schemas/collection.py](../backend/app/schemas/collection.py) | 38 | — |
| [backend/app/schemas/concept.py](../backend/app/schemas/concept.py) | 39 | — |
| [backend/app/schemas/document.py](../backend/app/schemas/document.py) | 46 | — |
| [backend/app/schemas/preprocessing.py](../backend/app/schemas/preprocessing.py) | 31 | — |
| [backend/app/schemas/project.py](../backend/app/schemas/project.py) | 45 | — |
| [backend/app/schemas/requirement.py](../backend/app/schemas/requirement.py) | 308 | — |
| [backend/app/schemas/retrieval.py](../backend/app/schemas/retrieval.py) | 45 | — |
| [backend/app/schemas/retrieval_grading.py](../backend/app/schemas/retrieval_grading.py) | 30 | — |
| [backend/app/schemas/settings.py](../backend/app/schemas/settings.py) | 62 | — |
| [backend/app/schemas/study.py](../backend/app/schemas/study.py) | 99 | — |
| [backend/app/schemas/verification.py](../backend/app/schemas/verification.py) | 59 | — |
| [backend/app/services/__init__.py](../backend/app/services/__init__.py) | 9 | — |
| [backend/app/services/academic/__init__.py](../backend/app/services/academic/__init__.py) | 1 | — |
| [backend/app/services/academic/assessment_service.py](../backend/app/services/academic/assessment_service.py) | 584 | — |
| [backend/app/services/academic/concept_service.py](../backend/app/services/academic/concept_service.py) | 148 | — |
| [backend/app/services/academic/concept_tree_service.py](../backend/app/services/academic/concept_tree_service.py) | 134 | — |
| [backend/app/services/academic/mistake_service.py](../backend/app/services/academic/mistake_service.py) | 61 | — |
| [backend/app/services/academic/review_service.py](../backend/app/services/academic/review_service.py) | 81 | — |
| [backend/app/services/academic/study_service.py](../backend/app/services/academic/study_service.py) | 493 | — |
| [backend/app/services/agent_progress.py](../backend/app/services/agent_progress.py) | 107 | — |
| [backend/app/services/analysis_service.py](../backend/app/services/analysis_service.py) | 230 | — |
| [backend/app/services/documents/__init__.py](../backend/app/services/documents/__init__.py) | 1 | — |
| [backend/app/services/documents/document_chat_service.py](../backend/app/services/documents/document_chat_service.py) | 190 | — |
| [backend/app/services/documents/document_structure_service.py](../backend/app/services/documents/document_structure_service.py) | 62 | — |
| [backend/app/services/documents/fulltext_service.py](../backend/app/services/documents/fulltext_service.py) | 142 | — |
| [backend/app/services/documents/hierarchical_document_service.py](../backend/app/services/documents/hierarchical_document_service.py) | 170 | — |
| [backend/app/services/documents/ingestion_service.py](../backend/app/services/documents/ingestion_service.py) | 248 | — |
| [backend/app/services/documents/storage_service.py](../backend/app/services/documents/storage_service.py) | 167 | — |
| [backend/app/services/documents/summary_service.py](../backend/app/services/documents/summary_service.py) | 300 | — |
| [backend/app/services/knowledge_expansion_service.py](../backend/app/services/knowledge_expansion_service.py) | 40 | — |
| [backend/app/services/llm/__init__.py](../backend/app/services/llm/__init__.py) | 1 | — |
| [backend/app/services/llm/bounded_llm_service.py](../backend/app/services/llm/bounded_llm_service.py) | 44 | — |
| [backend/app/services/llm/cancellable_chat_service.py](../backend/app/services/llm/cancellable_chat_service.py) | 170 | — |
| [backend/app/services/llm/chat_protocol.py](../backend/app/services/llm/chat_protocol.py) | 42 | — |
| [backend/app/services/llm/llm_json.py](../backend/app/services/llm/llm_json.py) | 55 | — |
| [backend/app/services/llm/llm_service.py](../backend/app/services/llm/llm_service.py) | 179 | 2 |
| [backend/app/services/llm/llm_trace.py](../backend/app/services/llm/llm_trace.py) | 72 | — |
| [backend/app/services/llm/model_errors.py](../backend/app/services/llm/model_errors.py) | 12 | — |
| [backend/app/services/llm/model_transport.py](../backend/app/services/llm/model_transport.py) | 103 | — |
| [backend/app/services/llm/reranker_backend.py](../backend/app/services/llm/reranker_backend.py) | 37 | — |
| [backend/app/services/preprocessing/__init__.py](../backend/app/services/preprocessing/__init__.py) | 18 | — |
| [backend/app/services/preprocessing/base.py](../backend/app/services/preprocessing/base.py) | 47 | — |
| [backend/app/services/preprocessing/docling.py](../backend/app/services/preprocessing/docling.py) | 179 | — |
| [backend/app/services/preprocessing/legacy_office.py](../backend/app/services/preprocessing/legacy_office.py) | 105 | — |
| [backend/app/services/preprocessing/llm_markdown.py](../backend/app/services/preprocessing/llm_markdown.py) | 195 | — |
| [backend/app/services/preprocessing/original_markdown.py](../backend/app/services/preprocessing/original_markdown.py) | 14 | — |
| [backend/app/services/preprocessing/registry.py](../backend/app/services/preprocessing/registry.py) | 52 | — |
| [backend/app/services/preprocessing/service.py](../backend/app/services/preprocessing/service.py) | 57 | — |
| [backend/app/services/rag/__init__.py](../backend/app/services/rag/__init__.py) | 1 | — |
| [backend/app/services/rag/chunker/__init__.py](../backend/app/services/rag/chunker/__init__.py) | 176 | — |
| [backend/app/services/rag/chunker/fenced_code.py](../backend/app/services/rag/chunker/fenced_code.py) | 68 | — |
| [backend/app/services/rag/chunker/header_tracker.py](../backend/app/services/rag/chunker/header_tracker.py) | 221 | — |
| [backend/app/services/rag/chunker/heading_hierarchy.py](../backend/app/services/rag/chunker/heading_hierarchy.py) | 78 | — |
| [backend/app/services/rag/chunker/heading_splitter.py](../backend/app/services/rag/chunker/heading_splitter.py) | 249 | — |
| [backend/app/services/rag/chunker/heuristic_splitter.py](../backend/app/services/rag/chunker/heuristic_splitter.py) | 241 | — |
| [backend/app/services/rag/chunker/patterns.py](../backend/app/services/rag/chunker/patterns.py) | 104 | — |
| [backend/app/services/rag/chunker/profiler.py](../backend/app/services/rag/chunker/profiler.py) | 226 | — |
| [backend/app/services/rag/chunker/splitter.py](../backend/app/services/rag/chunker/splitter.py) | 678 | — |
| [backend/app/services/rag/chunker/strategy.py](../backend/app/services/rag/chunker/strategy.py) | 275 | — |
| [backend/app/services/rag/chunker/tokens.py](../backend/app/services/rag/chunker/tokens.py) | 110 | — |
| [backend/app/services/rag/chunker/validator.py](../backend/app/services/rag/chunker/validator.py) | 52 | — |
| [backend/app/services/rag/chunking_service.py](../backend/app/services/rag/chunking_service.py) | 153 | — |
| [backend/app/services/rag/embedding_service.py](../backend/app/services/rag/embedding_service.py) | 143 | — |
| [backend/app/services/rag/indexing_service.py](../backend/app/services/rag/indexing_service.py) | 58 | — |
| [backend/app/services/rag/query_expansion_service.py](../backend/app/services/rag/query_expansion_service.py) | 108 | — |
| [backend/app/services/rag/query_fusion_service.py](../backend/app/services/rag/query_fusion_service.py) | 24 | — |
| [backend/app/services/rag/rag_service.py](../backend/app/services/rag/rag_service.py) | 173 | — |
| [backend/app/services/rag/reranker_service.py](../backend/app/services/rag/reranker_service.py) | 70 | — |
| [backend/app/services/rag/retrieval_grader_service.py](../backend/app/services/rag/retrieval_grader_service.py) | 121 | — |
| [backend/app/services/rag/retrieval_service.py](../backend/app/services/rag/retrieval_service.py) | 133 | — |
| [backend/app/services/rag/search_backend.py](../backend/app/services/rag/search_backend.py) | 4 | — |
| [backend/app/services/requirements/__init__.py](../backend/app/services/requirements/__init__.py) | 1 | — |
| [backend/app/services/requirements/requirement_chat_service.py](../backend/app/services/requirements/requirement_chat_service.py) | 164 | — |
| [backend/app/services/requirements/requirement_link_service.py](../backend/app/services/requirements/requirement_link_service.py) | 640 | — |
| [backend/app/services/requirements/requirement_note_service.py](../backend/app/services/requirements/requirement_note_service.py) | 42 | — |
| [backend/app/services/requirements/requirement_rule_service.py](../backend/app/services/requirements/requirement_rule_service.py) | 476 | — |
| [backend/app/services/requirements/requirement_service.py](../backend/app/services/requirements/requirement_service.py) | 215 | — |
| [backend/app/services/requirements/requirement_wording_service.py](../backend/app/services/requirements/requirement_wording_service.py) | 48 | — |
| [backend/app/services/visualization/__init__.py](../backend/app/services/visualization/__init__.py) | 1 | — |
| [backend/app/services/visualization/chart_service.py](../backend/app/services/visualization/chart_service.py) | 190 | — |
| [backend/app/services/visualization/table_service.py](../backend/app/services/visualization/table_service.py) | 153 | — |
| [backend/database/init.sql](../backend/database/init.sql) | 389 | — |
| [backend/pytest.ini](../backend/pytest.ini) | 5 | — |
| [backend/requirements-dev.txt](../backend/requirements-dev.txt) | 2 | — |
| [backend/requirements.txt](../backend/requirements.txt) | 13 | — |
| [backend/tests/conftest.py](../backend/tests/conftest.py) | 640 | 2 |
| [backend/tests/test_agents.py](../backend/tests/test_agents.py) | 189 | 7 |
| [backend/tests/test_assessments.py](../backend/tests/test_assessments.py) | 157 | 5 |
| [backend/tests/test_auth.py](../backend/tests/test_auth.py) | 105 | 12 |
| [backend/tests/test_charts.py](../backend/tests/test_charts.py) | 143 | 6 |
| [backend/tests/test_chat.py](../backend/tests/test_chat.py) | 86 | 4 |
| [backend/tests/test_chat_routing.py](../backend/tests/test_chat_routing.py) | 122 | 5 |
| [backend/tests/test_chunking.py](../backend/tests/test_chunking.py) | 109 | 5 |
| [backend/tests/test_collections.py](../backend/tests/test_collections.py) | 116 | 14 |
| [backend/tests/test_concept_tree.py](../backend/tests/test_concept_tree.py) | 276 | 14 |
| [backend/tests/test_concepts.py](../backend/tests/test_concepts.py) | 282 | 16 |
| [backend/tests/test_documents.py](../backend/tests/test_documents.py) | 359 | 18 |
| [backend/tests/test_evidence_boundaries.py](../backend/tests/test_evidence_boundaries.py) | 146 | 6 |
| [backend/tests/test_frs.py](../backend/tests/test_frs.py) | 181 | 8 |
| [backend/tests/test_health.py](../backend/tests/test_health.py) | 6 | 1 |
| [backend/tests/test_llm_endpoints.py](../backend/tests/test_llm_endpoints.py) | 170 | 13 |
| [backend/tests/test_llm_logging.py](../backend/tests/test_llm_logging.py) | 105 | 4 |
| [backend/tests/test_preprocessing.py](../backend/tests/test_preprocessing.py) | 630 | 54 |
| [backend/tests/test_profile.py](../backend/tests/test_profile.py) | 80 | 12 |
| [backend/tests/test_projects.py](../backend/tests/test_projects.py) | 148 | 18 |
| [backend/tests/test_requirement_chat.py](../backend/tests/test_requirement_chat.py) | 124 | 6 |
| [backend/tests/test_requirement_export.py](../backend/tests/test_requirement_export.py) | 80 | 2 |
| [backend/tests/test_requirement_links.py](../backend/tests/test_requirement_links.py) | 358 | 16 |
| [backend/tests/test_requirement_notes.py](../backend/tests/test_requirement_notes.py) | 123 | 6 |
| [backend/tests/test_requirement_rules.py](../backend/tests/test_requirement_rules.py) | 471 | 21 |
| [backend/tests/test_requirement_wording.py](../backend/tests/test_requirement_wording.py) | 70 | 2 |
| [backend/tests/test_requirements.py](../backend/tests/test_requirements.py) | 302 | 15 |
| [backend/tests/test_retrieval.py](../backend/tests/test_retrieval.py) | 101 | 4 |
| [backend/tests/test_review.py](../backend/tests/test_review.py) | 139 | 5 |
| [backend/tests/test_settings.py](../backend/tests/test_settings.py) | 135 | 6 |
| [backend/tests/test_storage.py](../backend/tests/test_storage.py) | 168 | 12 |
| [backend/tests/test_study.py](../backend/tests/test_study.py) | 559 | 27 |
| [backend/unit_tests/agents_tests.py](../backend/unit_tests/agents_tests.py) | 1022 | 60 |
| [backend/unit_tests/generate_scope_sql.py](../backend/unit_tests/generate_scope_sql.py) | 40 | — |
| [backend/unit_tests/hierarchy_dry_run.py](../backend/unit_tests/hierarchy_dry_run.py) | 18 | — |
| [backend/unit_tests/run_postgres_check.sh](../backend/unit_tests/run_postgres_check.sh) | 35 | — |
| [backend/unit_tests/scope_check.sql](../backend/unit_tests/scope_check.sql) | 73 | — |
| [backend/unit_tests/test_adaptive_chunker.py](../backend/unit_tests/test_adaptive_chunker.py) | 494 | 16 |
| [backend/unit_tests/test_concept_model_limits.py](../backend/unit_tests/test_concept_model_limits.py) | 31 | 2 |
| [backend/unit_tests/test_contextual_index.py](../backend/unit_tests/test_contextual_index.py) | 136 | 11 |
| [backend/unit_tests/test_contextual_index_postgres.py](../backend/unit_tests/test_contextual_index_postgres.py) | 77 | 1 |
| [backend/unit_tests/test_document_chat.py](../backend/unit_tests/test_document_chat.py) | 542 | 58 |
| [backend/unit_tests/test_document_repositories.py](../backend/unit_tests/test_document_repositories.py) | 53 | 5 |
| [backend/unit_tests/test_embedding_index.py](../backend/unit_tests/test_embedding_index.py) | 117 | 10 |
| [backend/unit_tests/test_embedding_index_postgres.py](../backend/unit_tests/test_embedding_index_postgres.py) | 66 | 1 |
| [backend/unit_tests/test_hierarchy.py](../backend/unit_tests/test_hierarchy.py) | 290 | 18 |
| [backend/unit_tests/test_ingestion_service.py](../backend/unit_tests/test_ingestion_service.py) | 32 | 3 |
| [backend/unit_tests/test_knowledge_expansion.py](../backend/unit_tests/test_knowledge_expansion.py) | 36 | 3 |
| [backend/unit_tests/test_model_diagnostics.py](../backend/unit_tests/test_model_diagnostics.py) | 81 | 8 |
| [backend/unit_tests/test_model_failures.py](../backend/unit_tests/test_model_failures.py) | 99 | 6 |
| [backend/unit_tests/test_model_transport.py](../backend/unit_tests/test_model_transport.py) | 111 | 7 |
| [backend/unit_tests/test_query_expansion.py](../backend/unit_tests/test_query_expansion.py) | 195 | 13 |
| [backend/unit_tests/test_query_fusion.py](../backend/unit_tests/test_query_fusion.py) | 30 | 3 |
| [backend/unit_tests/test_reranker.py](../backend/unit_tests/test_reranker.py) | 91 | 8 |
| [backend/unit_tests/test_retrieval_grader.py](../backend/unit_tests/test_retrieval_grader.py) | 184 | 10 |
| [backend/unit_tests/test_retrieval_revision.py](../backend/unit_tests/test_retrieval_revision.py) | 115 | 9 |
| [backend/unit_tests/test_runtime_reservations.py](../backend/unit_tests/test_runtime_reservations.py) | 40 | 3 |
| [backend/unit_tests/test_sparse_search.py](../backend/unit_tests/test_sparse_search.py) | 41 | 6 |
| [backend/unit_tests/test_study_recovery.py](../backend/unit_tests/test_study_recovery.py) | 126 | 11 |
| [backend/unit_tests/test_summary_budget.py](../backend/unit_tests/test_summary_budget.py) | 76 | 9 |
| [backend/unit_tests/test_verification.py](../backend/unit_tests/test_verification.py) | 333 | 27 |

### 12.2 All HTTP Business Endpoints

Constructed by combining `/api` with each `APIRouter` prefix and decorator path; excludes FastAPI built-in OpenAPI/Swagger/Redoc routes. Except for public auth operations and `/api/health`, business routes authenticate via `current_user` and enforce project ownership.

| Method | Full Path | Handler | response_model | Declared Status Code |
|---|---|---|---|---|
| POST | `/api/projects/{project_id}/study/assessments` | [assessments.create](../backend/app/routers/assessments.py#L142) | `AssessmentDetail` | `status.HTTP_201_CREATED` |
| POST | `/api/projects/{project_id}/study/assessments/template` | [assessments.read_template](../backend/app/routers/assessments.py#L152) | `TemplateParseResponse` | `Default` |
| GET | `/api/projects/{project_id}/study/assessments` | [assessments.list_all](../backend/app/routers/assessments.py#L170) | `list[AssessmentSummary]` | `Default` |
| GET | `/api/projects/{project_id}/study/assessments/{assessment_id}` | [assessments.get_one](../backend/app/routers/assessments.py#L176) | `AssessmentDetail` | `Default` |
| DELETE | `/api/projects/{project_id}/study/assessments/{assessment_id}` | [assessments.remove](../backend/app/routers/assessments.py#L182) | `Undeclared` | `status.HTTP_204_NO_CONTENT` |
| POST | `/api/projects/{project_id}/study/assessments/{assessment_id}/attempts` | [assessments.start_attempt](../backend/app/routers/assessments.py#L190) | `AttemptResponse` | `status.HTTP_201_CREATED` |
| GET | `/api/projects/{project_id}/study/assessments/{assessment_id}/attempts` | [assessments.list_attempts](../backend/app/routers/assessments.py#L200) | `list[AttemptSummary]` | `Default` |
| GET | `/api/projects/{project_id}/study/assessments/{assessment_id}/attempts/{attempt_id}` | [assessments.get_attempt](../backend/app/routers/assessments.py#L207) | `AttemptResponse` | `Default` |
| PATCH | `/api/projects/{project_id}/study/assessments/{assessment_id}/attempts/{attempt_id}` | [assessments.save_answers](../backend/app/routers/assessments.py#L214) | `AttemptResponse` | `Default` |
| POST | `/api/projects/{project_id}/study/assessments/{assessment_id}/attempts/{attempt_id}/submit` | [assessments.submit](../backend/app/routers/assessments.py#L243) | `AttemptResponse` | `Default` |
| POST | `/api/projects/{project_id}/study/assessments/{assessment_id}/attempts/{attempt_id}/mark` | [assessments.mark_again](../backend/app/routers/assessments.py#L254) | `AttemptResponse` | `Default` |
| POST | `/api/auth/login` | [auth.login](../backend/app/routers/auth.py#L28) | `UserResponse` | `Default` |
| POST | `/api/auth/register` | [auth.register](../backend/app/routers/auth.py#L47) | `Undeclared` | `status.HTTP_201_CREATED` |
| POST | `/api/auth/verify-email` | [auth.verify_email](../backend/app/routers/auth.py#L61) | `Undeclared` | `Default` |
| POST | `/api/auth/forgot-password` | [auth.forgot_password](../backend/app/routers/auth.py#L69) | `Undeclared` | `status.HTTP_202_ACCEPTED` |
| POST | `/api/auth/reset-password` | [auth.reset_password](../backend/app/routers/auth.py#L74) | `Undeclared` | `Default` |
| GET | `/api/auth/me` | [auth.me](../backend/app/routers/auth.py#L83) | `UserResponse` | `Default` |
| PATCH | `/api/auth/me` | [auth.patch_me](../backend/app/routers/auth.py#L88) | `UserResponse` | `Default` |
| POST | `/api/auth/logout` | [auth.logout](../backend/app/routers/auth.py#L96) | `Undeclared` | `status.HTTP_204_NO_CONTENT` |
| GET | `/api/projects/{project_id}/tables` | [charts.get_tables](../backend/app/routers/charts.py#L24) | `list[TableSummary]` | `Default` |
| POST | `/api/projects/{project_id}/charts` | [charts.make_chart](../backend/app/routers/charts.py#L42) | `ChartResponse` | `Default` |
| POST | `/api/projects/{project_id}/chat/expand` | [chat.expand_chat_answer](../backend/app/routers/chat.py#L20) | `KnowledgeExpansionResponse` | `Default` |
| POST | `/api/projects/{project_id}/chat` | [chat.project_chat_query](../backend/app/routers/chat.py#L48) | `ChatResponse` | `Default` |
| POST | `/api/chunking` | [chunking.chunk_document](../backend/app/routers/chunking.py#L12) | `ChunkResponse` | `Default` |
| POST | `/api/chunking/file` | [chunking.chunk_uploaded_file](../backend/app/routers/chunking.py#L43) | `ChunkResponse` | `Default` |
| GET | `/api/collections` | [collections.get_collections](../backend/app/routers/collections.py#L24) | `list[CollectionResponse]` | `Default` |
| POST | `/api/collections` | [collections.post_collection](../backend/app/routers/collections.py#L29) | `CollectionResponse` | `status.HTTP_201_CREATED` |
| PATCH | `/api/collections/{collection_id}` | [collections.patch_collection](../backend/app/routers/collections.py#L34) | `CollectionResponse` | `Default` |
| DELETE | `/api/collections/{collection_id}` | [collections.remove_collection](../backend/app/routers/collections.py#L42) | `Undeclared` | `status.HTTP_204_NO_CONTENT` |
| POST | `/api/collections/{collection_id}/projects` | [collections.post_collection_project](../backend/app/routers/collections.py#L48) | `CollectionResponse` | `Default` |
| DELETE | `/api/collections/{collection_id}/projects/{project_id}` | [collections.delete_collection_project](../backend/app/routers/collections.py#L57) | `CollectionResponse` | `Default` |
| GET | `/api/projects/{project_id}/concepts` | [concepts.get_concepts](../backend/app/routers/concepts.py#L30) | `list[ConceptResponse]` | `Default` |
| GET | `/api/projects/{project_id}/concepts/topics` | [concepts.get_topics](../backend/app/routers/concepts.py#L36) | `list[ConceptTopicResponse]` | `Default` |
| POST | `/api/projects/{project_id}/concepts/organise` | [concepts.organise](../backend/app/routers/concepts.py#L42) | `ConceptTreeResponse` | `Default` |
| GET | `/api/projects/{project_id}/concepts/{concept_id}/chunks` | [concepts.get_concept_sources](../backend/app/routers/concepts.py#L56) | `list[ConceptChunkResponse]` | `Default` |
| GET | `/api/projects/{project_id}/documents` | [documents.get_documents](../backend/app/routers/documents.py#L73) | `List[DocumentResponse]` | `Default` |
| POST | `/api/projects/{project_id}/documents` | [documents.upload_document](../backend/app/routers/documents.py#L83) | `DocumentUploadResponse` | `status.HTTP_201_CREATED` |
| GET | `/api/projects/{project_id}/documents/{document_id}` | [documents.get_single_document](../backend/app/routers/documents.py#L151) | `DocumentResponse` | `Default` |
| POST | `/api/projects/{project_id}/documents/{document_id}/retry` | [documents.retry_document](../backend/app/routers/documents.py#L167) | `DocumentResponse` | `status.HTTP_202_ACCEPTED` |
| GET | `/api/projects/{project_id}/documents/{document_id}/chunks` | [documents.get_chunks_for_document](../backend/app/routers/documents.py#L200) | `List[DocumentChunkResponse]` | `Default` |
| GET | `/api/projects/{project_id}/documents/{document_id}/embedding-index` | [documents.embedding_index_status](../backend/app/routers/documents.py#L214) | `Undeclared` | `Default` |
| POST | `/api/projects/{project_id}/documents/{document_id}/embedding-index/rebuild` | [documents.rebuild_embedding_index](../backend/app/routers/documents.py#L222) | `Undeclared` | `Default` |
| GET | `/api/projects/{project_id}/documents/{document_id}/download` | [documents.download_document](../backend/app/routers/documents.py#L234) | `Undeclared` | `Default` |
| DELETE | `/api/projects/{project_id}/documents/{document_id}` | [documents.remove_document](../backend/app/routers/documents.py#L263) | `Undeclared` | `status.HTTP_204_NO_CONTENT` |
| GET | `/api/projects/{project_id}/frs` | [frs.get_frs](../backend/app/routers/frs.py#L68) | `FrListResponse` | `Default` |
| PATCH | `/api/projects/{project_id}/frs/{fr_id}` | [frs.edit_fr](../backend/app/routers/frs.py#L74) | `FrResponse` | `Default` |
| DELETE | `/api/projects/{project_id}/frs/{fr_id}` | [frs.remove_fr](../backend/app/routers/frs.py#L104) | `Undeclared` | `status.HTTP_204_NO_CONTENT` |
| POST | `/api/projects/{project_id}/frs/confirm` | [frs.confirm](../backend/app/routers/frs.py#L112) | `FrConfirmResponse` | `status.HTTP_202_ACCEPTED` |
| GET | `/api/health` | [health.health](../backend/app/routers/health.py#L12) | `Undeclared` | `Default` |
| GET | `/api/settings/preprocessors` | [preprocessors.get_preprocessors](../backend/app/routers/preprocessors.py#L16) | `PreprocessorSettingsResponse` | `Default` |
| PATCH | `/api/settings/preprocessors/{file_type}` | [preprocessors.choose_preprocessor](../backend/app/routers/preprocessors.py#L21) | `PreprocessorChoiceResponse` | `Default` |
| GET | `/api/projects` | [projects.get_projects](../backend/app/routers/projects.py#L27) | `list[ProjectResponse]` | `Default` |
| POST | `/api/projects` | [projects.post_project](../backend/app/routers/projects.py#L32) | `ProjectResponse` | `status.HTTP_201_CREATED` |
| GET | `/api/projects/{project_id}` | [projects.get_project](../backend/app/routers/projects.py#L37) | `ProjectResponse` | `Default` |
| PATCH | `/api/projects/{project_id}` | [projects.patch_project](../backend/app/routers/projects.py#L45) | `ProjectResponse` | `Default` |
| DELETE | `/api/projects/{project_id}` | [projects.remove_project](../backend/app/routers/projects.py#L66) | `Undeclared` | `status.HTTP_204_NO_CONTENT` |
| GET | `/api/projects/{project_id}/requirements` | [requirements.get_requirements](../backend/app/routers/requirements.py#L97) | `RequirementListResponse` | `Default` |
| GET | `/api/projects/{project_id}/requirements/export` | [requirements.export_requirements](../backend/app/routers/requirements.py#L121) | `Undeclared` | `Default` |
| POST | `/api/projects/{project_id}/requirements/analyse` | [requirements.analyse](../backend/app/routers/requirements.py#L156) | `list[RequirementDocumentStatus]` | `status.HTTP_202_ACCEPTED` |
| GET | `/api/projects/{project_id}/requirements/links` | [requirements.get_links](../backend/app/routers/requirements.py#L183) | `RequirementLinksResponse` | `Default` |
| POST | `/api/projects/{project_id}/requirements/links/analyse` | [requirements.analyse_links](../backend/app/routers/requirements.py#L189) | `RequirementLinksResponse` | `status.HTTP_202_ACCEPTED` |
| POST | `/api/projects/{project_id}/requirements/ask` | [requirements.ask](../backend/app/routers/requirements.py#L210) | `RequirementAnswerResponse` | `Default` |
| PATCH | `/api/projects/{project_id}/requirements/links/{link_id}` | [requirements.resolve_link](../backend/app/routers/requirements.py#L233) | `RequirementLinkResponse` | `Default` |
| POST | `/api/projects/{project_id}/requirements/notes` | [requirements.create_note](../backend/app/routers/requirements.py#L242) | `RequirementNoteResponse` | `status.HTTP_201_CREATED` |
| DELETE | `/api/projects/{project_id}/requirements/notes/{requirement_id}` | [requirements.remove_note](../backend/app/routers/requirements.py#L260) | `Undeclared` | `status.HTTP_204_NO_CONTENT` |
| POST | `/api/projects/{project_id}/requirements/rules/analyse` | [requirements.analyse_rules](../backend/app/routers/requirements.py#L268) | `RuleMatchStatus` | `status.HTTP_202_ACCEPTED` |
| GET | `/api/projects/{project_id}/requirements/rules` | [requirements.get_rule_frs](../backend/app/routers/requirements.py#L355) | `RuleFrsResponse` | `Default` |
| GET | `/api/projects/{project_id}/requirements/{requirement_id}/rules` | [requirements.get_requirement_rules](../backend/app/routers/requirements.py#L370) | `RequirementRulesResponse` | `Default` |
| GET | `/api/projects/{project_id}/requirements/rules/global` | [requirements.get_global_rules](../backend/app/routers/requirements.py#L395) | `RequirementRulesResponse` | `Default` |
| PATCH | `/api/projects/{project_id}/requirements/rules/{edge_id}` | [requirements.resolve_rule](../backend/app/routers/requirements.py#L412) | `RequirementRuleResponse` | `Default` |
| PATCH | `/api/projects/{project_id}/requirements/{requirement_id}/rules/overrides/{rule_id}` | [requirements.override_global_rule](../backend/app/routers/requirements.py#L436) | `RequirementRuleLink` | `Default` |
| DELETE | `/api/projects/{project_id}/requirements/rule-library/{rule_id}` | [requirements.delete_rule](../backend/app/routers/requirements.py#L466) | `Undeclared` | `status.HTTP_204_NO_CONTENT` |
| GET | `/api/projects/{project_id}/requirements/{requirement_id}/similar` | [requirements.get_similar](../backend/app/routers/requirements.py#L475) | `list[RequirementRefResponse]` | `Default` |
| GET | `/api/projects/{project_id}/requirements/{requirement_id}/chunks` | [requirements.get_requirement_sources](../backend/app/routers/requirements.py#L517) | `list[RequirementChunkResponse]` | `Default` |
| POST | `/api/projects/{project_id}/retrieval` | [retrieval.execute_hybrid_retrieval](../backend/app/routers/retrieval.py#L25) | `RetrievalResponse` | `Default` |
| GET | `/api/settings` | [settings.get_settings](../backend/app/routers/settings.py#L17) | `SettingsResponse` | `Default` |
| PATCH | `/api/settings` | [settings.patch_settings](../backend/app/routers/settings.py#L22) | `SettingsResponse` | `Default` |
| POST | `/api/settings/test-embedding` | [settings.test_embedding](../backend/app/routers/settings.py#L38) | `Undeclared` | `Default` |
| POST | `/api/settings/test-chat` | [settings.test_chat](../backend/app/routers/settings.py#L43) | `Undeclared` | `Default` |
| POST | `/api/projects/{project_id}/study/generate` | [study.generate](../backend/app/routers/study.py#L89) | `StudyGenerateResponse` | `status.HTTP_201_CREATED` |
| GET | `/api/projects/{project_id}/study/items` | [study.get_items](../backend/app/routers/study.py#L112) | `list[StudyItemResponse]` | `Default` |
| PATCH | `/api/projects/{project_id}/study/items/{item_id}` | [study.update_item](../backend/app/routers/study.py#L123) | `StudyItemResponse` | `Default` |
| DELETE | `/api/projects/{project_id}/study/items/{item_id}` | [study.remove_item](../backend/app/routers/study.py#L138) | `Undeclared` | `status.HTTP_204_NO_CONTENT` |
| POST | `/api/projects/{project_id}/study/items/{item_id}/attempts` | [study.answer_item](../backend/app/routers/study.py#L146) | `StudyAttemptResponse` | `Default` |
| GET | `/api/projects/{project_id}/study/progress` | [study.get_progress](../backend/app/routers/study.py#L169) | `list[ConceptProgressResponse]` | `Default` |
| GET | `/api/projects/{project_id}/study/concepts/{concept_id}/review` | [study.get_review](../backend/app/routers/study.py#L201) | `ConceptReviewResponse` | `Default` |
| POST | `/api/projects/{project_id}/study/concepts/{concept_id}/review` | [study.create_review](../backend/app/routers/study.py#L212) | `ConceptReviewResponse` | `Default` |
| GET | `/api/projects/{project_id}/study/mistakes` | [study.mistake_history](../backend/app/routers/study.py#L239) | `Undeclared` | `Default` |
| PATCH | `/api/projects/{project_id}/study/mistakes/{source}/{attempt_id}/{question_id}` | [study.mark_mistake](../backend/app/routers/study.py#L248) | `Undeclared` | `Default` |

Extracted **89 HTTP route declarations** in total. Refer to handler signatures or runtime OpenAPI for exact path, query, and body parameter types.

### 12.3 Pydantic Schemas and Tool Argument Fields

Lists directly declared fields, type annotations, and default/`Field` constraints on each Pydantic schema and agent tool argument model (inherited fields are documented on their base classes).

#### `backend/app/agents/tools/academic.py` Fields

**[Concept](../backend/app/agents/tools/academic.py#L13)**, bases: `Arguments`

| Field | Type | Default / Constraint |
|---|---|---|
| `concept_id` | `int` | `Field(ge=1)` |

**[ReviewAttempts](../backend/app/agents/tools/academic.py#L17)**, bases: `Concept`

| Field | Type | Default / Constraint |
|---|---|---|
| `limit` | `int` | `Field(default=6, ge=1, le=12)` |

**[Mistakes](../backend/app/agents/tools/academic.py#L21)**, bases: `Page`

| Field | Type | Default / Constraint |
|---|---|---|
| `source` | `Literal['all', 'flashcard', 'quiz', 'assessment']` | `'all'` |
| `attempt_id` | `int \| None` | `Field(default=None, ge=1)` |
| `question_id` | `int \| None` | `Field(default=None, ge=1)` |

**[Practice](../backend/app/agents/tools/academic.py#L27)**, bases: `Arguments`

| Field | Type | Default / Constraint |
|---|---|---|
| `kind` | `Literal['flashcard', 'quiz']` | `Required` |
| `concept_ids` | `list[int]` | `Field(min_length=1, max_length=3)` |
| `count` | `int` | `Field(default=5, ge=1, le=10)` |

#### `backend/app/agents/tools/base.py` Fields

**[Arguments](../backend/app/agents/tools/base.py#L10)**, bases: `BaseModel`

**[Page](../backend/app/agents/tools/base.py#L14)**, bases: `Arguments`

| Field | Type | Default / Constraint |
|---|---|---|
| `offset` | `int` | `Field(default=0, ge=0, le=100000)` |
| `limit` | `int` | `Field(default=10, ge=1, le=20)` |

**[Tool](../backend/app/agents/tools/base.py#L20)**

| Field | Type | Default / Constraint |
|---|---|---|
| `name` | `str` | `Required` |
| `description` | `str` | `Required` |
| `arguments` | `type[BaseModel]` | `Required` |
| `run` | `Callable` | `Required` |

#### `backend/app/agents/tools/documents.py` Fields

**[Search](../backend/app/agents/tools/documents.py#L13)**, bases: `Arguments`

| Field | Type | Default / Constraint |
|---|---|---|
| `query` | `str` | `Field(min_length=1, max_length=4000)` |
| `document_ids` | `list[int]` | `Field(default_factory=list, max_length=10)` |
| `top_k` | `int \| None` | `Field(default=None, ge=1, le=20, description='Choose 1-20 passages. The initial search requests five. Increase for missing evidence; decrease for focused follow-ups.')` |

**[Document](../backend/app/agents/tools/documents.py#L20)**, bases: `Arguments`

| Field | Type | Default / Constraint |
|---|---|---|
| `document_id` | `int` | `Field(ge=1)` |

**[Passages](../backend/app/agents/tools/documents.py#L24)**, bases: `Document`

| Field | Type | Default / Constraint |
|---|---|---|
| `start_chunk` | `int` | `Field(default=0, ge=0)` |
| `count` | `int` | `Field(default=3, ge=1, le=10)` |

**[Analyze](../backend/app/agents/tools/documents.py#L29)**, bases: `Document`

| Field | Type | Default / Constraint |
|---|---|---|
| `question` | `str` | `Field(min_length=1, max_length=4000)` |

#### `backend/app/agents/tools/requirement.py` Fields

**[Requirement](../backend/app/agents/tools/requirement.py#L12)**, bases: `Arguments`

| Field | Type | Default / Constraint |
|---|---|---|
| `requirement_id` | `int` | `Field(ge=1)` |

**[ListRequirements](../backend/app/agents/tools/requirement.py#L16)**, bases: `Page`

| Field | Type | Default / Constraint |
|---|---|---|
| `kind` | `str` | `Field(default='', max_length=20)` |

#### `backend/app/schemas/assessment.py` Fields

**[BlueprintSection](../backend/app/schemas/assessment.py#L15)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `kind` | `QuestionKind` | `Required` |
| `count` | `int` | `Field(ge=1, le=MAX_PER_SECTION)` |
| `marks` | `int` | `Field(default=1, ge=1, le=20)` |
| `title` | `str` | `Field(default='', max_length=120)` |
| `instructions` | `str` | `Field(default='', max_length=300)` |
| `options` | `int` | `Field(default=4, ge=2, le=6)` |
| `word_limit` | `Optional[int]` | `Field(default=None, ge=10, le=2000)` |
| `concept_ids` | `Optional[list[int]]` | `Field(default=None, max_length=20)` |

**[Blueprint](../backend/app/schemas/assessment.py#L26)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `title` | `str` | `Field(default='', max_length=200)` |
| `duration_minutes` | `int` | `Field(default=0, ge=0, le=240)` |
| `sections` | `list[BlueprintSection]` | `Field(min_length=1, max_length=MAX_SECTIONS)` |

**[AssessmentCreateRequest](../backend/app/schemas/assessment.py#L32)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `blueprint` | `Blueprint` | `Required` |
| `source` | `AssessmentSource` | `'builder'` |
| `template_name` | `str` | `Field(default='', max_length=255)` |

**[TemplateParseResponse](../backend/app/schemas/assessment.py#L38)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `blueprint` | `Blueprint` | `Required` |
| `template_name` | `str` | `Required` |
| `notes` | `list[str]` | `Field(default_factory=list)` |

**[AttemptSummary](../backend/app/schemas/assessment.py#L44)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `status` | `AttemptStatus` | `Required` |
| `started_at` | `datetime` | `Required` |
| `submitted_at` | `Optional[datetime]` | `None` |
| `score` | `Optional[float]` | `None` |
| `total` | `int` | `Required` |
| `late` | `bool` | `False` |

**[AssessmentSummary](../backend/app/schemas/assessment.py#L54)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `title` | `str` | `Required` |
| `source` | `AssessmentSource` | `Required` |
| `template_name` | `str` | `''` |
| `status` | `AssessmentStatus` | `Required` |
| `error_message` | `str` | `''` |
| `duration_minutes` | `int` | `Required` |
| `question_count` | `int` | `Required` |
| `total_marks` | `int` | `Required` |
| `dropped` | `int` | `0` |
| `checked` | `bool` | `True` |
| `created_at` | `datetime` | `Required` |
| `attempts` | `int` | `0` |
| `latest_attempt` | `Optional[AttemptSummary]` | `None` |

**[QuestionPublic](../backend/app/schemas/assessment.py#L71)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `position` | `int` | `Required` |
| `section` | `int` | `Required` |
| `kind` | `QuestionKind` | `Required` |
| `marks` | `int` | `Required` |
| `concept_name` | `str` | `''` |
| `payload` | `dict` | `Required` |

**[AssessmentDetail](../backend/app/schemas/assessment.py#L81)**, bases: `AssessmentSummary`

| Field | Type | Default / Constraint |
|---|---|---|
| `blueprint` | `Blueprint` | `Required` |
| `questions` | `list[QuestionPublic]` | `Field(default_factory=list)` |

**[AttemptAnswersRequest](../backend/app/schemas/assessment.py#L86)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `answers` | `dict[str, str]` | `Field(default_factory=dict)` |

**[QuestionSource](../backend/app/schemas/assessment.py#L90)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `chunk_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `chunk_index` | `int` | `Required` |
| `content` | `str` | `Required` |

**[QuestionMarked](../backend/app/schemas/assessment.py#L97)**, bases: `QuestionPublic`

| Field | Type | Default / Constraint |
|---|---|---|
| `answer` | `str` | `''` |
| `correct` | `Optional[bool]` | `None` |
| `awarded` | `Optional[float]` | `None` |
| `feedback` | `str` | `''` |
| `sources` | `list[QuestionSource]` | `Field(default_factory=list)` |
| `verified` | `bool` | `False` |
| `verification` | `str` | `''` |

**[AttemptResponse](../backend/app/schemas/assessment.py#L107)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `assessment_id` | `int` | `Required` |
| `status` | `AttemptStatus` | `Required` |
| `started_at` | `datetime` | `Required` |
| `deadline` | `Optional[datetime]` | `None` |
| `submitted_at` | `Optional[datetime]` | `None` |
| `answers` | `dict[str, str]` | `Field(default_factory=dict)` |
| `score` | `Optional[float]` | `None` |
| `total` | `int` | `Required` |
| `late` | `bool` | `False` |
| `marking_error` | `str` | `''` |
| `questions` | `list[QuestionMarked]` | `Field(default_factory=list)` |

#### `backend/app/schemas/auth.py` Fields

**[LoginRequest](../backend/app/schemas/auth.py#L8)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `email` | `EmailStr` | `Required` |
| `password` | `str` | `Field(min_length=8, max_length=200)` |
| `remember` | `bool` | `False` |

**[UserResponse](../backend/app/schemas/auth.py#L14)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `username` | `str` | `Required` |
| `email` | `str` | `Required` |
| `phone` | `str \| None` | `Required` |
| `birthday` | `date \| None` | `Required` |

**[ProfileUpdateRequest](../backend/app/schemas/auth.py#L22)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `username` | `str` | `Field(min_length=1, max_length=60)` |
| `phone` | `str \| None` | `Field(default=None, max_length=30)` |
| `birthday` | `date \| None` | `None` |

**[RegisterRequest](../backend/app/schemas/auth.py#L56)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `email` | `EmailStr` | `Required` |
| `password` | `str` | `Field(min_length=8, max_length=200)` |

**[EmailRequest](../backend/app/schemas/auth.py#L66)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `email` | `EmailStr` | `Required` |

**[ResetPasswordRequest](../backend/app/schemas/auth.py#L70)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `email` | `EmailStr` | `Required` |
| `code` | `str \| None` | `Field(default=None)` |
| `password` | `str` | `Field(min_length=8, max_length=200)` |

**[VerifyEmailRequest](../backend/app/schemas/auth.py#L81)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `email` | `EmailStr` | `Required` |
| `code` | `str` | `Field(default='')` |

#### `backend/app/schemas/chart.py` Fields

**[ChartRequest](../backend/app/schemas/chart.py#L10)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `question` | `str` | `Field(min_length=1, max_length=2000)` |
| `document_id` | `Optional[int]` | `Field(default=None, ge=1, le=BIGINT_MAX)` |
| `table_index` | `Optional[int]` | `Field(default=None, ge=0, le=10000)` |

**[ChartAxis](../backend/app/schemas/chart.py#L16)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `name` | `str` | `Required` |
| `values` | `list[str]` | `Required` |

**[ChartSeries](../backend/app/schemas/chart.py#L21)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `name` | `str` | `Required` |
| `values` | `list[Optional[float]]` | `Required` |

**[ChartSource](../backend/app/schemas/chart.py#L26)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `document_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `table_index` | `int` | `Required` |
| `table_title` | `str` | `Required` |
| `chunk_index` | `int` | `Required` |
| `rows` | `int` | `Required` |
| `header` | `list[str]` | `Required` |
| `table` | `list[list[str]]` | `Required` |

**[ChartResponse](../backend/app/schemas/chart.py#L37)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `title` | `str` | `Required` |
| `form` | `ChartForm` | `Required` |
| `x` | `ChartAxis` | `Required` |
| `series` | `list[ChartSeries]` | `Required` |
| `note` | `str` | `''` |
| `source` | `ChartSource` | `Required` |

**[TableSummary](../backend/app/schemas/chart.py#L46)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `document_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `index` | `int` | `Required` |
| `title` | `str` | `Required` |
| `header` | `list[str]` | `Required` |
| `numeric` | `list[str]` | `Required` |
| `rows` | `int` | `Required` |
| `chunk_index` | `int` | `Required` |

#### `backend/app/schemas/chat.py` Fields

**[ChatMessageItem](../backend/app/schemas/chat.py#L7)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `role` | `Literal['user', 'assistant', 'system']` | `Required` |
| `content` | `str` | `Required` |

**[ChatRequest](../backend/app/schemas/chat.py#L12)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `query` | `str` | `Field(..., min_length=1, max_length=4000)` |
| `history` | `Optional[List[ChatMessageItem]]` | `[]` |
| `top_k` | `int` | `Field(default=5, ge=1, le=20)` |
| `mode` | `Literal['hybrid', 'dense', 'sparse']` | `'hybrid'` |

**[KnowledgeExpansionRequest](../backend/app/schemas/chat.py#L19)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `query` | `str` | `Field(min_length=1, max_length=4000)` |
| `answer` | `str` | `Field(min_length=1, max_length=24000)` |

**[KnowledgeExpansionResponse](../backend/app/schemas/chat.py#L24)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `content` | `str` | `Required` |
| `basis` | `Literal['model_general_knowledge']` | `'model_general_knowledge'` |
| `web_verified` | `Literal[False]` | `False` |

**[ChatSourceItem](../backend/app/schemas/chat.py#L30)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `document_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `chunk_index` | `int` | `Required` |
| `content` | `str` | `Required` |
| `score` | `Optional[float]` | `None` |

**[ChatRequirementRef](../backend/app/schemas/chat.py#L38)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `code` | `str` | `Required` |
| `title` | `str` | `Required` |
| `kind` | `str` | `Required` |
| `filename` | `str` | `Required` |

**[ChatResponse](../backend/app/schemas/chat.py#L46)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `answer` | `str` | `Required` |
| `sources` | `List[ChatSourceItem]` | `Required` |
| `requirements` | `List[ChatRequirementRef]` | `Field(default_factory=list)` |
| `model` | `str` | `Required` |
| `provider` | `str` | `Required` |
| `answer_path` | `Optional[Literal['rag', 'fulltext_direct', 'fulltext_hierarchical', 'agent']]` | `None` |
| `expert` | `Optional[Literal['basic', 'academic', 'requirement']]` | `None` |
| `verification` | `Optional[VerificationReport]` | `None` |
| `retrieval_grading` | `Optional[RetrievalGrade]` | `None` |

#### `backend/app/schemas/chunking.py` Fields

**[ChunkItem](../backend/app/schemas/chunking.py#L5)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `index` | `int` | `Required` |
| `text` | `str` | `Required` |
| `token_count` | `int` | `Required` |
| `start_index` | `int` | `Required` |
| `end_index` | `int` | `Required` |
| `context_header` | `str` | `''` |
| `summary` | `str \| None` | `None` |

**[ChunkRequest](../backend/app/schemas/chunking.py#L15)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `filename` | `str` | `Required` |
| `content` | `str` | `Required` |
| `chunk_size` | `int` | `Field(default=512, ge=20, le=8192)` |
| `chunk_overlap` | `int \| None` | `Field(default=None, ge=0, le=4096)` |
| `strategy` | `Literal['auto', 'heading', 'heuristic', 'recursive', 'legacy']` | `'auto'` |

**[ChunkResponse](../backend/app/schemas/chunking.py#L23)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `success` | `bool` | `True` |
| `filename` | `str` | `Required` |
| `total_chunks` | `int` | `Required` |
| `total_characters` | `int` | `Required` |
| `chunks` | `list[ChunkItem]` | `Required` |

#### `backend/app/schemas/collection.py` Fields

**[CollectionCreateRequest](../backend/app/schemas/collection.py#L5)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `title` | `str` | `Field(min_length=1, max_length=200)` |

**[CollectionUpdateRequest](../backend/app/schemas/collection.py#L16)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `title` | `str \| None` | `Field(default=None, min_length=1, max_length=200)` |

**[CollectionProjectRequest](../backend/app/schemas/collection.py#L29)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `project_id` | `int` | `Required` |

**[CollectionResponse](../backend/app/schemas/collection.py#L33)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `title` | `str` | `Required` |
| `project_ids` | `list[int]` | `Required` |
| `created_at` | `datetime` | `Required` |
| `updated_at` | `datetime` | `Required` |

#### `backend/app/schemas/concept.py` Fields

**[ConceptResponse](../backend/app/schemas/concept.py#L6)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `project_id` | `int` | `Required` |
| `name` | `str` | `Required` |
| `description` | `str` | `Required` |
| `chunk_count` | `int` | `Required` |
| `document_ids` | `list[int]` | `Required` |
| `topic_id` | `Optional[int]` | `None` |
| `parent_id` | `Optional[int]` | `None` |
| `position` | `int` | `0` |
| `created_at` | `datetime` | `Required` |
| `updated_at` | `datetime` | `Required` |

**[ConceptTopicResponse](../backend/app/schemas/concept.py#L20)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `project_id` | `int` | `Required` |
| `name` | `str` | `Required` |
| `position` | `int` | `Required` |
| `created_at` | `datetime` | `Required` |

**[ConceptTreeResponse](../backend/app/schemas/concept.py#L28)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `topics` | `list[ConceptTopicResponse]` | `Required` |
| `concepts` | `list[ConceptResponse]` | `Required` |

**[ConceptChunkResponse](../backend/app/schemas/concept.py#L33)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `document_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `chunk_index` | `int` | `Required` |
| `content` | `str` | `Required` |
| `token_count` | `int` | `Required` |

#### `backend/app/schemas/document.py` Fields

**[DocumentResponse](../backend/app/schemas/document.py#L6)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `project_id` | `int` | `Required` |
| `user_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `file_size` | `int` | `Required` |
| `content_type` | `str` | `Required` |
| `storage_key` | `str` | `Required` |
| `total_chunks` | `int` | `Required` |
| `status` | `str` | `Required` |
| `processing_stage` | `Optional[str]` | `'completed'` |
| `error_message` | `Optional[str]` | `None` |
| `summary` | `Optional[str]` | `None` |
| `category` | `str` | `'requirements'` |
| `deleted_at` | `Optional[datetime]` | `None` |
| `created_at` | `datetime` | `Required` |
| `updated_at` | `datetime` | `Required` |

**[DocumentChunkResponse](../backend/app/schemas/document.py#L25)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `embedding_profile` | `Optional[dict]` | `None` |
| `embedding_status` | `str` | `'unknown'` |
| `embedding_input_hash` | `Optional[str]` | `None` |
| `id` | `int` | `Required` |
| `document_id` | `int` | `Required` |
| `project_id` | `int` | `Required` |
| `chunk_index` | `int` | `Required` |
| `content` | `str` | `Required` |
| `token_count` | `int` | `Required` |
| `start_index` | `Optional[int]` | `None` |
| `end_index` | `Optional[int]` | `None` |
| `context_header` | `str` | `''` |
| `summary` | `Optional[str]` | `None` |
| `created_at` | `datetime` | `Required` |

**[DocumentUploadResponse](../backend/app/schemas/document.py#L42)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `success` | `bool` | `Required` |
| `document` | `DocumentResponse` | `Required` |
| `total_chunks` | `int` | `Required` |
| `total_characters` | `int` | `Required` |

#### `backend/app/schemas/preprocessing.py` Fields

**[PreprocessorToolResponse](../backend/app/schemas/preprocessing.py#L4)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `str` | `Required` |
| `label` | `str` | `Required` |
| `description` | `str` | `Required` |
| `available` | `bool` | `Required` |
| `status_message` | `str` | `''` |

**[PreprocessorFileTypeResponse](../backend/app/schemas/preprocessing.py#L12)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `str` | `Required` |
| `label` | `str` | `Required` |
| `extensions` | `list[str]` | `Required` |
| `default_tool` | `str` | `Required` |
| `selected_tool` | `str` | `Required` |
| `tools` | `list[PreprocessorToolResponse]` | `Required` |

**[PreprocessorSettingsResponse](../backend/app/schemas/preprocessing.py#L21)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `file_types` | `list[PreprocessorFileTypeResponse]` | `Required` |

**[PreprocessorChoiceRequest](../backend/app/schemas/preprocessing.py#L25)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `tool` | `str` | `Field(min_length=1, max_length=50)` |

**[PreprocessorChoiceResponse](../backend/app/schemas/preprocessing.py#L29)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `file_type` | `str` | `Required` |
| `selected_tool` | `str` | `Required` |

#### `backend/app/schemas/project.py` Fields

**[ProjectCreateRequest](../backend/app/schemas/project.py#L8)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `title` | `str` | `Field(min_length=1, max_length=200)` |
| `expert` | `Expert` | `'basic'` |

**[ProjectUpdateRequest](../backend/app/schemas/project.py#L20)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `title` | `str \| None` | `Field(default=None, min_length=1, max_length=200)` |
| `expert` | `Expert \| None` | `None` |
| `is_pinned` | `bool \| None` | `None` |
| `is_archived` | `bool \| None` | `None` |

**[ProjectResponse](../backend/app/schemas/project.py#L36)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `title` | `str` | `Required` |
| `expert` | `Expert` | `Required` |
| `is_pinned` | `bool` | `Required` |
| `is_archived` | `bool` | `Required` |
| `created_at` | `datetime` | `Required` |
| `updated_at` | `datetime` | `Required` |

#### `backend/app/schemas/requirement.py` Fields

**[WordingIssue](../backend/app/schemas/requirement.py#L15)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `rule` | `str` | `Required` |
| `severity` | `Literal['high', 'medium', 'low']` | `Required` |
| `detail` | `str` | `Required` |
| `words` | `list[str]` | `Field(default_factory=list)` |

**[RequirementResponse](../backend/app/schemas/requirement.py#L22)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `project_id` | `int` | `Required` |
| `document_id` | `Optional[int]` | `None` |
| `source` | `RequirementSource` | `'document'` |
| `status` | `Literal['active', 'superseded']` | `'active'` |
| `superseded_by` | `Optional[int]` | `None` |
| `filename` | `str` | `Required` |
| `code` | `str` | `Required` |
| `title` | `str` | `Required` |
| `text` | `str` | `Required` |
| `kind` | `RequirementKind` | `Required` |
| `priority` | `str` | `Required` |
| `position` | `int` | `Required` |
| `chunk_ids` | `list[int]` | `Required` |
| `wording` | `list[WordingIssue]` | `Field(default_factory=list)` |
| `confirmed_at` | `Optional[datetime]` | `None` |
| `created_at` | `datetime` | `Required` |

**[RequirementDocumentStatus](../backend/app/schemas/requirement.py#L42)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `document_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `status` | `str` | `Required` |
| `processing_stage` | `str` | `Required` |
| `error_message` | `Optional[str]` | `None` |
| `deleted_at` | `Optional[datetime]` | `None` |
| `count` | `int` | `Required` |

**[RequirementListResponse](../backend/app/schemas/requirement.py#L52)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `requirements` | `list[RequirementResponse]` | `Required` |
| `documents` | `list[RequirementDocumentStatus]` | `Required` |

**[AnalyseRequest](../backend/app/schemas/requirement.py#L57)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `document_ids` | `Optional[list[int]]` | `Field(default=None, max_length=40)` |

**[RequirementLinkResponse](../backend/app/schemas/requirement.py#L72)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `source_id` | `int` | `Required` |
| `target_id` | `int` | `Required` |
| `relation` | `RequirementRelation` | `Required` |
| `kind` | `Literal['rule', 'fr_rule']` | `'rule'` |
| `origin` | `Literal['model', 'deterministic']` | `'model'` |
| `explanation` | `str` | `Required` |
| `needs_reconcile` | `bool` | `False` |
| `resolution` | `str` | `''` |
| `resolution_note` | `str` | `''` |
| `resolved_at` | `Optional[datetime]` | `None` |
| `created_at` | `datetime` | `Required` |

**[LinkResolveRequest](../backend/app/schemas/requirement.py#L87)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `resolution` | `Resolution` | `Required` |
| `note` | `str` | `Field(default='', max_length=500)` |

**[RequirementLinksResponse](../backend/app/schemas/requirement.py#L92)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `links` | `list[RequirementLinkResponse]` | `Required` |
| `pending` | `int` | `Required` |
| `running` | `bool` | `False` |
| `error` | `str` | `''` |

**[LinkAnalyseRequest](../backend/app/schemas/requirement.py#L99)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `force` | `bool` | `False` |

**[RequirementAskRequest](../backend/app/schemas/requirement.py#L103)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `question` | `str` | `Field(min_length=1, max_length=4000)` |
| `history` | `list[ChatMessageItem]` | `Field(default_factory=list, max_length=20)` |

**[RequirementRefResponse](../backend/app/schemas/requirement.py#L108)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `code` | `str` | `Required` |
| `title` | `str` | `Required` |
| `kind` | `RequirementKind` | `Required` |
| `filename` | `str` | `Required` |

**[RequirementAnswerResponse](../backend/app/schemas/requirement.py#L116)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `answer` | `str` | `Required` |
| `answer_path` | `str` | `Required` |
| `sources` | `list[ChatSourceItem]` | `Field(default_factory=list)` |
| `requirements` | `list[RequirementRefResponse]` | `Field(default_factory=list)` |
| `model` | `str` | `Required` |
| `provider` | `str` | `Required` |

**[RequirementNoteRequest](../backend/app/schemas/requirement.py#L125)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `text` | `str` | `Field(min_length=1, max_length=1200)` |
| `title` | `str` | `Field(default='', max_length=120)` |
| `code` | `str` | `Field(default='', max_length=40)` |
| `kind` | `str` | `Field(default='functional', max_length=40)` |

**[RequirementNoteResponse](../backend/app/schemas/requirement.py#L132)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `requirement` | `RequirementResponse` | `Required` |
| `links` | `list[RequirementLinkResponse]` | `Required` |
| `checked` | `bool` | `Required` |
| `error` | `str` | `''` |

**[RequirementChunkResponse](../backend/app/schemas/requirement.py#L139)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `document_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `chunk_index` | `int` | `Required` |
| `content` | `str` | `Required` |
| `token_count` | `int` | `Required` |

**[RuleRef](../backend/app/schemas/requirement.py#L157)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `code` | `str` | `Required` |
| `title` | `str` | `Required` |
| `text` | `str` | `Required` |
| `kind` | `RequirementKind` | `Required` |

**[RequirementRuleLink](../backend/app/schemas/requirement.py#L165)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `edge_id` | `int` | `Required` |
| `rule` | `RuleRef` | `Required` |
| `scope` | `RuleScope` | `Required` |
| `strength` | `RuleStrength` | `Required` |
| `rationale` | `str` | `''` |
| `origin` | `str` | `'auto'` |
| `status` | `str` | `'active'` |
| `overridden` | `bool` | `False` |

**[RequirementRuleResponse](../backend/app/schemas/requirement.py#L176)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `fr_id` | `Optional[int]` | `None` |
| `rule_id` | `int` | `Required` |
| `scope` | `RuleScope` | `Required` |
| `strength` | `RuleStrength` | `Required` |
| `rationale` | `str` | `''` |
| `origin` | `str` | `'auto'` |
| `status` | `str` | `'active'` |
| `rule_code` | `str` | `''` |
| `rule_title` | `str` | `''` |
| `rule_text` | `str` | `''` |
| `rule_kind` | `RequirementKind` | `Required` |
| `created_at` | `datetime` | `Required` |
| `updated_at` | `datetime` | `Required` |

**[RuleFrLink](../backend/app/schemas/requirement.py#L193)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `edge_id` | `int` | `Required` |
| `scope` | `RuleScope` | `Required` |
| `strength` | `RuleStrength` | `Required` |
| `rationale` | `str` | `''` |
| `origin` | `str` | `'auto'` |
| `status` | `str` | `'active'` |
| `fr` | `Optional[RuleRef]` | `None` |

**[RuleConflict](../backend/app/schemas/requirement.py#L203)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `link_id` | `int` | `Required` |
| `kind` | `Literal['rules', 'fr_rule']` | `'rules'` |
| `relation` | `RequirementRelation` | `Required` |
| `explanation` | `str` | `''` |
| `needs_reconcile` | `bool` | `False` |
| `source` | `RuleRef` | `Required` |
| `target` | `RuleRef` | `Required` |

**[RequirementRulesResponse](../backend/app/schemas/requirement.py#L215)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `fr` | `Optional[RuleRef]` | `None` |
| `global_rules` | `list[RequirementRuleLink]` | `Field(default_factory=list, alias='global')` |
| `rules` | `list[RequirementRuleLink]` | `Field(default_factory=list)` |
| `conflicts` | `list[RuleConflict]` | `Field(default_factory=list)` |
| `pending` | `int` | `0` |
| `running` | `bool` | `False` |
| `error` | `str` | `''` |

**[RuleFrsResponse](../backend/app/schemas/requirement.py#L227)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `rule` | `RuleRef` | `Required` |
| `links` | `list[RuleFrLink]` | `Field(default_factory=list)` |

**[RuleAnalyseRequest](../backend/app/schemas/requirement.py#L232)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `force` | `bool` | `False` |

**[RuleMatchStatus](../backend/app/schemas/requirement.py#L236)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `pending` | `int` | `Required` |
| `running` | `bool` | `False` |
| `error` | `str` | `''` |

**[RuleResolveRequest](../backend/app/schemas/requirement.py#L242)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `strength` | `Optional[RuleStrength]` | `None` |
| `status` | `Optional[RuleStatus]` | `None` |

**[RuleOverrideRequest](../backend/app/schemas/requirement.py#L247)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `status` | `RuleStatus` | `'dismissed'` |

**[FrResponse](../backend/app/schemas/requirement.py#L255)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `project_id` | `int` | `Required` |
| `source` | `RequirementSource` | `'document'` |
| `status` | `Literal['active', 'superseded']` | `'active'` |
| `code` | `str` | `''` |
| `title` | `str` | `Required` |
| `text` | `str` | `Required` |
| `kind` | `RequirementKind` | `'functional'` |
| `priority` | `str` | `''` |
| `document_id` | `Optional[int]` | `None` |
| `filename` | `str` | `''` |
| `document_removed` | `bool` | `False` |
| `confirmed_at` | `Optional[datetime]` | `None` |
| `completed_at` | `Optional[datetime]` | `None` |
| `completed` | `bool` | `False` |
| `created_at` | `datetime` | `Required` |
| `rule_count` | `int` | `0` |
| `global_rule_count` | `int` | `0` |
| `non_functional_count` | `int` | `0` |
| `business_rule_count` | `int` | `0` |
| `constraint_count` | `int` | `0` |

**[FrCounts](../backend/app/schemas/requirement.py#L280)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `total` | `int` | `0` |
| `draft` | `int` | `0` |
| `confirmed` | `int` | `0` |

**[FrListResponse](../backend/app/schemas/requirement.py#L286)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `frs` | `list[FrResponse]` | `Field(default_factory=list)` |
| `counts` | `FrCounts` | `Field(default_factory=FrCounts)` |
| `pending` | `int` | `0` |
| `running` | `bool` | `False` |
| `error` | `str` | `''` |

**[FrUpdateRequest](../backend/app/schemas/requirement.py#L294)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `text` | `Optional[str]` | `Field(default=None, min_length=1, max_length=1200)` |
| `title` | `Optional[str]` | `Field(default=None, max_length=120)` |
| `code` | `Optional[str]` | `Field(default=None, max_length=40)` |
| `priority` | `Optional[str]` | `Field(default=None, max_length=20)` |
| `completed` | `Optional[bool]` | `None` |

**[FrConfirmRequest](../backend/app/schemas/requirement.py#L302)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `ids` | `Optional[list[int]]` | `Field(default=None, max_length=500)` |

**[FrConfirmResponse](../backend/app/schemas/requirement.py#L306)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `confirmed` | `int` | `Required` |
| `ids` | `list[int]` | `Field(default_factory=list)` |

#### `backend/app/schemas/retrieval.py` Fields

**[RetrievalQueryRequest](../backend/app/schemas/retrieval.py#L5)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `query` | `str` | `Field(..., description='User query text')` |
| `top_k` | `int` | `Field(5, ge=1, le=50, description='Number of top chunks to retrieve')` |
| `rrf_k` | `int` | `Field(60, ge=1, le=200, description='RRF rank constant k (default 60)')` |
| `dense_weight` | `float` | `Field(1.0, ge=0.0, description='Weight factor for vector search')` |
| `sparse_weight` | `float` | `Field(1.0, ge=0.0, description='Weight factor for keyword FTS search')` |
| `mode` | `str` | `Field('hybrid', description='Retrieval mode: hybrid, dense, or sparse')` |

**[RetrievedChunk](../backend/app/schemas/retrieval.py#L14)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `document_id` | `int` | `Required` |
| `project_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `chunk_index` | `int` | `Required` |
| `content` | `str` | `Required` |
| `token_count` | `int` | `Required` |
| `document_summary` | `Optional[str]` | `None` |
| `chunk_summary` | `Optional[str]` | `None` |
| `dense_rank` | `Optional[int]` | `None` |
| `dense_distance` | `Optional[float]` | `None` |
| `sparse_rank` | `Optional[int]` | `None` |
| `sparse_score` | `Optional[float]` | `None` |
| `rrf_score` | `float` | `Required` |
| `rerank_score` | `Optional[float]` | `None` |
| `rerank_rank` | `Optional[int]` | `None` |
| `match_sources` | `List[str]` | `Field(default_factory=list)` |

**[RetrievalResponse](../backend/app/schemas/retrieval.py#L34)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `success` | `bool` | `Required` |
| `query` | `str` | `Required` |
| `mode` | `str` | `Required` |
| `total_retrieved` | `int` | `Required` |
| `chunks` | `List[RetrievedChunk]` | `Required` |
| `status` | `Literal['ok', 'empty', 'degraded', 'failed']` | `'ok'` |
| `warnings` | `List[str]` | `Field(default_factory=list)` |
| `active_branches` | `List[str]` | `Field(default_factory=list)` |
| `candidate_counts` | `dict[str, int]` | `Field(default_factory=dict)` |
| `branch_status` | `dict[str, str]` | `Field(default_factory=dict)` |
| `reranking` | `dict` | `Field(default_factory=dict)` |

#### `backend/app/schemas/retrieval_grading.py` Fields

**[PassageGrade](../backend/app/schemas/retrieval_grading.py#L6)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `document_id` | `int` | `Field(ge=1)` |
| `chunk_index` | `int` | `Field(ge=0)` |
| `relevance` | `Literal['relevant', 'partial', 'irrelevant']` | `Required` |

**[GradingReply](../backend/app/schemas/retrieval_grading.py#L13)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `coverage` | `Literal['sufficient', 'partial', 'insufficient']` | `Required` |
| `summary` | `str` | `Field(min_length=1, max_length=240)` |
| `passages` | `list[PassageGrade]` | `Field(max_length=20)` |
| `missing_aspects` | `list[str]` | `Field(max_length=3)` |
| `suggested_query` | `str` | `Field(default='', max_length=240)` |

**[RetrievalGrade](../backend/app/schemas/retrieval_grading.py#L22)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `coverage` | `Literal['sufficient', 'partial', 'insufficient', 'unavailable']` | `Required` |
| `summary` | `str` | `Required` |
| `passages` | `list[PassageGrade]` | `Field(default_factory=list)` |
| `missing_aspects` | `list[str]` | `Field(default_factory=list)` |
| `suggested_query` | `str` | `''` |
| `graded_passages` | `int` | `0` |
| `total_passages` | `int` | `0` |
| `reason` | `str` | `'graded'` |

#### `backend/app/schemas/settings.py` Fields

**[SettingsResponse](../backend/app/schemas/settings.py#L5)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `user_id` | `int` | `Required` |
| `embedding_provider` | `str` | `Required` |
| `embedding_base_url` | `str` | `Required` |
| `embedding_model` | `str` | `Required` |
| `embedding_dimension` | `int` | `Required` |
| `embedding_api_key` | `str` | `''` |
| `chat_provider` | `str` | `'ollama'` |
| `chat_base_url` | `str` | `'http://localhost:11434'` |
| `chat_model` | `str` | `'llama3.2'` |
| `chat_api_key` | `str` | `''` |
| `created_at` | `datetime` | `Required` |
| `updated_at` | `datetime` | `Required` |

**[SettingsUpdateRequest](../backend/app/schemas/settings.py#L20)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `embedding_provider` | `str` | `Field(default='ollama', max_length=50)` |
| `embedding_base_url` | `str` | `Field(default='http://localhost:11434', max_length=500)` |
| `embedding_model` | `str` | `Field(min_length=1, max_length=100)` |
| `embedding_dimension` | `int` | `Field(ge=1, le=16384)` |
| `embedding_api_key` | `str` | `Field(default='', max_length=500)` |
| `chat_provider` | `str` | `Field(default='ollama', max_length=50)` |
| `chat_base_url` | `str` | `Field(default='http://localhost:11434', max_length=500)` |
| `chat_model` | `str` | `Field(default='llama3.2', max_length=100)` |
| `chat_api_key` | `str` | `Field(default='', max_length=500)` |

**[TestEmbeddingRequest](../backend/app/schemas/settings.py#L48)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `provider` | `str` | `Field(default='ollama')` |
| `base_url` | `str` | `Field(default='http://localhost:11434')` |
| `model` | `str` | `Field(min_length=1)` |
| `dimension` | `int` | `Field(default=768, ge=1)` |
| `api_key` | `str` | `Field(default='')` |
| `test_prompt` | `str \| None` | `Field(default='Knowledge Hub vector search test query')` |

**[TestChatRequest](../backend/app/schemas/settings.py#L57)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `provider` | `str` | `Field(default='ollama')` |
| `base_url` | `str` | `Field(default='http://localhost:11434')` |
| `model` | `str` | `Field(min_length=1)` |
| `prompt` | `str` | `Field(default='Respond with a short greeting and confirm Knowledge Hub LLM is connected.')` |
| `api_key` | `str` | `Field(default='')` |

#### `backend/app/schemas/study.py` Fields

**[StudyGenerateRequest](../backend/app/schemas/study.py#L13)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `kind` | `StudyKind` | `Required` |
| `concept_ids` | `Optional[list[RowId]]` | `Field(default=None, max_length=MAX_CONCEPTS_PER_REQUEST)` |
| `count` | `int` | `Field(default=5, ge=1, le=20)` |

**[StudySource](../backend/app/schemas/study.py#L19)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `chunk_id` | `int` | `Required` |
| `document_id` | `int` | `Required` |
| `filename` | `str` | `Required` |
| `chunk_index` | `int` | `Required` |
| `content` | `str` | `Required` |

**[StudyItemStats](../backend/app/schemas/study.py#L27)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `attempts` | `int` | `Required` |
| `correct` | `int` | `Required` |
| `last_correct` | `Optional[bool]` | `None` |
| `last_attempt_at` | `Optional[datetime]` | `None` |

**[StudyItemResponse](../backend/app/schemas/study.py#L34)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `id` | `int` | `Required` |
| `project_id` | `int` | `Required` |
| `concept_id` | `int` | `Required` |
| `concept_name` | `str` | `Required` |
| `kind` | `StudyKind` | `Required` |
| `payload` | `dict` | `Required` |
| `sources` | `list[StudySource]` | `Required` |
| `stats` | `StudyItemStats` | `Required` |
| `starred` | `bool` | `False` |
| `mistake` | `bool` | `False` |
| `reviewed_at` | `Optional[datetime]` | `None` |
| `verified` | `bool` | `False` |
| `verification` | `str` | `''` |
| `created_at` | `datetime` | `Required` |

**[StudyGenerateResponse](../backend/app/schemas/study.py#L51)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `items` | `list[StudyItemResponse]` | `Required` |
| `dropped` | `int` | `0` |
| `checked` | `bool` | `True` |

**[ConceptReviewRequest](../backend/app/schemas/study.py#L57)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `force` | `bool` | `False` |

**[ConceptReviewResponse](../backend/app/schemas/study.py#L61)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `concept_id` | `int` | `Required` |
| `text` | `str` | `Required` |
| `based_on` | `int` | `Required` |
| `wrong_count` | `int` | `Required` |
| `created_at` | `datetime` | `Required` |

**[StudyItemUpdateRequest](../backend/app/schemas/study.py#L69)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `starred` | `Optional[bool]` | `None` |
| `mistake` | `Optional[bool]` | `None` |

**[StudyAttemptRequest](../backend/app/schemas/study.py#L74)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `selected` | `Optional[int]` | `None` |
| `rating` | `Optional[FlashcardRating]` | `None` |

**[StudyAttemptResponse](../backend/app/schemas/study.py#L79)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `correct` | `bool` | `Required` |
| `answer` | `Optional[int]` | `None` |
| `explanation` | `Optional[str]` | `None` |
| `item` | `StudyItemResponse` | `Required` |

**[ConceptProgressResponse](../backend/app/schemas/study.py#L86)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `concept_id` | `int` | `Required` |
| `name` | `str` | `Required` |
| `chunk_count` | `int` | `Required` |
| `flashcards` | `int` | `Required` |
| `quizzes` | `int` | `Required` |
| `attempts` | `int` | `Required` |
| `correct` | `int` | `Required` |
| `mastery` | `Optional[float]` | `None` |
| `last_attempt_at` | `Optional[datetime]` | `None` |

**[StudyReviewedRequest](../backend/app/schemas/study.py#L98)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `reviewed` | `bool` | `Field(strict=True)` |

#### `backend/app/schemas/verification.py` Fields

**[EvidenceRef](../backend/app/schemas/verification.py#L7)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `document_id` | `int` | `Field(ge=1)` |
| `chunk_index` | `int` | `Field(ge=0)` |
| `quote` | `str` | `Field(min_length=1, max_length=2000)` |

**[VerifiedClaim](../backend/app/schemas/verification.py#L14)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `claim` | `str` | `Field(min_length=1, max_length=2000)` |
| `classification` | `Literal['supported', 'partially_supported', 'insufficient', 'unsupported', 'contradicted']` | `Required` |
| `evidence` | `list[EvidenceRef]` | `Field(default_factory=list, max_length=12)` |
| `explanation` | `str` | `Field(min_length=1, max_length=2000)` |
| `resolution` | `str` | `Field(default='', max_length=2000)` |
| `blocking` | `bool` | `True` |
| `source_conflict` | `bool` | `False` |

**[VerificationDecision](../backend/app/schemas/verification.py#L25)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `classification` | `Literal['supported', 'partially_supported', 'insufficient', 'contradicted'] \| None` | `None` |
| `status` | `Literal['pass', 'needs_revision', 'unverifiable', 'disputed', 'failed', 'unavailable']` | `Required` |
| `evidence_sufficiency` | `Literal['sufficient', 'insufficient', 'undetermined']` | `'undetermined'` |
| `summary` | `str` | `Field(min_length=1, max_length=2000)` |
| `claims` | `list[VerifiedClaim]` | `Field(max_length=40)` |
| `complete` | `bool` | `False` |
| `completeness_explanation` | `str` | `Field(default='', max_length=2000)` |
| `unresolved` | `list[str]` | `Field(default_factory=list, max_length=20)` |

**[VerificationRound](../backend/app/schemas/verification.py#L38)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `version` | `int` | `Required` |
| `origin_agent` | `str` | `Required` |
| `answer` | `str` | `Required` |
| `decision` | `VerificationDecision` | `Required` |
| `response` | `str` | `''` |

**[VerificationAction](../backend/app/schemas/verification.py#L46)**, bases: `BaseModel`

| Field | Type | Default / Constraint |
|---|---|---|
| `version` | `int` | `Required` |
| `tool` | `str` | `Required` |
| `arguments` | `dict` | `Required` |
| `outcome` | `str` | `Required` |

**[VerificationReport](../backend/app/schemas/verification.py#L53)**, bases: `VerificationDecision`

| Field | Type | Default / Constraint |
|---|---|---|
| `revision_count` | `int` | `Field(default=0, ge=0, le=3)` |
| `query` | `str` | `''` |
| `scope` | `str` | `'Checks support in authorized project documents, not independent real-world truth.'` |
| `termination_reason` | `str` | `Required` |
| `rounds` | `list[VerificationRound]` | `Field(default_factory=list)` |
| `actions` | `list[VerificationAction]` | `Field(default_factory=list)` |

### 12.4 Complete Database Table Definitions

Extracted from `CREATE TABLE` statements in `backend/database/init.sql` and `backend/app/fulltext_schema.sql`; idempotent startup `ALTER TABLE` additions (such as `requirements.completed_at`) are also maintained in `backend/app/database.py::initialize_database()`.

<details>
<summary>users</summary>

```sql
CREATE TABLE IF NOT EXISTS users (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    username TEXT NOT NULL,
    email VARCHAR(320),
    password_hash TEXT NOT NULL,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    is_verified BOOLEAN NOT NULL DEFAULT FALSE,
    phone VARCHAR(30),
    birthday DATE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>auth_tokens</summary>

```sql
CREATE TABLE IF NOT EXISTS auth_tokens (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    token_hash CHAR(64) NOT NULL UNIQUE,
    purpose VARCHAR(30) NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    used_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>projects</summary>

```sql
CREATE TABLE IF NOT EXISTS projects (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    expert VARCHAR(20) NOT NULL DEFAULT 'basic',
    is_pinned BOOLEAN NOT NULL DEFAULT FALSE,
    is_archived BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>collections</summary>

```sql
CREATE TABLE IF NOT EXISTS collections (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>collection_projects</summary>

```sql
CREATE TABLE IF NOT EXISTS collection_projects (
    collection_id BIGINT NOT NULL REFERENCES collections(id) ON DELETE CASCADE,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    added_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (collection_id, project_id)
);
```

</details>

<details>
<summary>user_settings</summary>

```sql
CREATE TABLE IF NOT EXISTS user_settings (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    user_id BIGINT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
    embedding_provider VARCHAR(50) NOT NULL DEFAULT 'ollama',
    embedding_base_url TEXT NOT NULL DEFAULT 'http://localhost:11434',
    embedding_model VARCHAR(100) NOT NULL DEFAULT 'nomic-embed-text',
    embedding_dimension INT NOT NULL DEFAULT 768,
    embedding_api_key TEXT NOT NULL DEFAULT '',
    chat_provider VARCHAR(50) NOT NULL DEFAULT 'ollama',
    chat_base_url TEXT NOT NULL DEFAULT 'http://localhost:11434',
    chat_model VARCHAR(100) NOT NULL DEFAULT 'llama3.2',
    chat_api_key TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>user_preprocessor_settings</summary>

```sql
CREATE TABLE IF NOT EXISTS user_preprocessor_settings (
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    file_type VARCHAR(30) NOT NULL,
    tool VARCHAR(50) NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (user_id, file_type)
);
```

</details>

<details>
<summary>project_documents</summary>

```sql
CREATE TABLE IF NOT EXISTS project_documents (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    filename VARCHAR(255) NOT NULL,
    file_size BIGINT NOT NULL DEFAULT 0,
    content_type VARCHAR(100) NOT NULL DEFAULT 'text/markdown',
    storage_key TEXT NOT NULL,
    total_chunks INT NOT NULL DEFAULT 0,
    status VARCHAR(50) NOT NULL DEFAULT 'ready',
    processing_stage VARCHAR(50) NOT NULL DEFAULT 'completed',
    error_message TEXT,
    summary TEXT,
    category VARCHAR(20) NOT NULL DEFAULT 'requirements' CHECK (category IN ('requirements', 'supporting')),
    deleted_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>document_chunks</summary>

```sql
CREATE TABLE IF NOT EXISTS document_chunks (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    document_id BIGINT NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    chunk_index INT NOT NULL,
    content TEXT NOT NULL,
    token_count INT NOT NULL DEFAULT 0,
    start_index INT,
    end_index INT,
    context_header TEXT NOT NULL DEFAULT '',
    embedding vector,
    summary TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>concept_topics</summary>

```sql
CREATE TABLE IF NOT EXISTS concept_topics (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name VARCHAR(80) NOT NULL,
    position INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>concepts</summary>

```sql
CREATE TABLE IF NOT EXISTS concepts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    name VARCHAR(80) NOT NULL,
    name_key VARCHAR(120) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    embedding vector,
    topic_id BIGINT REFERENCES concept_topics(id) ON DELETE SET NULL,
    parent_id BIGINT REFERENCES concepts(id) ON DELETE SET NULL,
    position INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (project_id, name_key)
);
```

</details>

<details>
<summary>concept_chunks</summary>

```sql
CREATE TABLE IF NOT EXISTS concept_chunks (
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    document_id BIGINT NOT NULL REFERENCES project_documents(id) ON DELETE CASCADE,
    PRIMARY KEY (concept_id, chunk_id)
);
```

</details>

<details>
<summary>study_items</summary>

```sql
CREATE TABLE IF NOT EXISTS study_items (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    kind VARCHAR(20) NOT NULL CHECK (kind IN ('flashcard', 'quiz')),
    payload JSONB NOT NULL,
    starred BOOLEAN NOT NULL DEFAULT FALSE,
    mistake BOOLEAN NOT NULL DEFAULT FALSE,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    verification TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>study_item_sources</summary>

```sql
CREATE TABLE IF NOT EXISTS study_item_sources (
    item_id BIGINT NOT NULL REFERENCES study_items(id) ON DELETE CASCADE,
    chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    PRIMARY KEY (item_id, chunk_id)
);
```

</details>

<details>
<summary>study_attempts</summary>

```sql
CREATE TABLE IF NOT EXISTS study_attempts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    item_id BIGINT NOT NULL REFERENCES study_items(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    correct BOOLEAN NOT NULL,
    response JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>requirements</summary>

```sql
CREATE TABLE IF NOT EXISTS requirements (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    document_id BIGINT REFERENCES project_documents(id) ON DELETE CASCADE,
    source VARCHAR(20) NOT NULL DEFAULT 'document' CHECK (source IN ('document', 'note', 'manual', 'import')),
    status VARCHAR(20) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'superseded')),
    superseded_by BIGINT REFERENCES requirements(id) ON DELETE SET NULL,
    code VARCHAR(40) NOT NULL DEFAULT '',
    title VARCHAR(120) NOT NULL,
    text TEXT NOT NULL,
    kind VARCHAR(20) NOT NULL CHECK (kind IN ('functional', 'non_functional', 'business_rule', 'constraint', 'other')),
    priority VARCHAR(20) NOT NULL DEFAULT '',
    feature VARCHAR(80) NOT NULL DEFAULT '',
    position INT NOT NULL DEFAULT 0,
    embedding vector,
    analysed_at TIMESTAMPTZ,
    confirmed_at TIMESTAMPTZ,
    rule_checked_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>requirement_chunks</summary>

```sql
CREATE TABLE IF NOT EXISTS requirement_chunks (
    requirement_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    chunk_id BIGINT NOT NULL REFERENCES document_chunks(id) ON DELETE CASCADE,
    PRIMARY KEY (requirement_id, chunk_id)
);
```

</details>

<details>
<summary>requirement_links</summary>

```sql
CREATE TABLE IF NOT EXISTS requirement_links (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    target_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    relation VARCHAR(20) NOT NULL CHECK (relation IN ('duplicate', 'refinement', 'contradiction')),
    kind VARCHAR(20) NOT NULL DEFAULT 'rule' CHECK (kind IN ('rule', 'fr_rule')),
    origin VARCHAR(20) NOT NULL DEFAULT 'model' CHECK (origin IN ('model', 'deterministic')),
    explanation TEXT NOT NULL DEFAULT '',
    needs_reconcile BOOLEAN NOT NULL DEFAULT FALSE,
    resolution VARCHAR(20) NOT NULL DEFAULT '',
    resolution_note TEXT NOT NULL DEFAULT '',
    resolved_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (source_id, target_id)
);
```

</details>

<details>
<summary>requirement_rules</summary>

```sql
CREATE TABLE IF NOT EXISTS requirement_rules (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    fr_id BIGINT REFERENCES requirements(id) ON DELETE CASCADE,
    rule_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    scope VARCHAR(10) NOT NULL DEFAULT 'fr' CHECK (scope IN ('fr', 'global')),
    strength VARCHAR(10) NOT NULL DEFAULT 'related' CHECK (strength IN ('must', 'should', 'related')),
    rationale TEXT NOT NULL DEFAULT '',
    origin VARCHAR(10) NOT NULL DEFAULT 'auto' CHECK (origin IN ('auto', 'user')),
    status VARCHAR(10) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'dismissed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (fr_id, rule_id)
);
```

</details>

<details>
<summary>requirement_rule_overrides</summary>

```sql
CREATE TABLE IF NOT EXISTS requirement_rule_overrides (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    fr_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    rule_id BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    status VARCHAR(10) NOT NULL DEFAULT 'dismissed' CHECK (status IN ('active', 'dismissed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (fr_id, rule_id)
);
```

</details>

<details>
<summary>assessments</summary>

```sql
CREATE TABLE IF NOT EXISTS assessments (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    title VARCHAR(200) NOT NULL DEFAULT '',
    source VARCHAR(20) NOT NULL DEFAULT 'builder' CHECK (source IN ('builder', 'template')),
    template_name VARCHAR(255) NOT NULL DEFAULT '',
    blueprint JSONB NOT NULL,
    duration_minutes INT NOT NULL DEFAULT 0,
    status VARCHAR(20) NOT NULL DEFAULT 'generating' CHECK (status IN ('generating', 'ready', 'failed')),
    error_message TEXT NOT NULL DEFAULT '',
    dropped INT NOT NULL DEFAULT 0,
    checked BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>assessment_questions</summary>

```sql
CREATE TABLE IF NOT EXISTS assessment_questions (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assessment_id BIGINT NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
    position INT NOT NULL,
    section INT NOT NULL,
    kind VARCHAR(20) NOT NULL CHECK (kind IN ('mcq', 'true_false', 'short', 'long')),
    marks INT NOT NULL DEFAULT 1,
    concept_id BIGINT REFERENCES concepts(id) ON DELETE SET NULL,
    payload JSONB NOT NULL,
    sources JSONB NOT NULL DEFAULT '[]'::jsonb,
    verified BOOLEAN NOT NULL DEFAULT FALSE,
    verification TEXT NOT NULL DEFAULT ''
);
```

</details>

<details>
<summary>assessment_attempts</summary>

```sql
CREATE TABLE IF NOT EXISTS assessment_attempts (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    assessment_id BIGINT NOT NULL REFERENCES assessments(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    started_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    deadline TIMESTAMPTZ,
    submitted_at TIMESTAMPTZ,
    answers JSONB NOT NULL DEFAULT '{}'::jsonb,
    marking JSONB NOT NULL DEFAULT '{}'::jsonb,
    score NUMERIC(8,2),
    total INT NOT NULL DEFAULT 0,
    late BOOLEAN NOT NULL DEFAULT FALSE,
    marking_error TEXT NOT NULL DEFAULT '',
    status VARCHAR(20) NOT NULL DEFAULT 'in_progress' CHECK (status IN ('in_progress', 'submitted', 'marked'))
);
```

</details>

<details>
<summary>concept_reviews</summary>

```sql
CREATE TABLE IF NOT EXISTS concept_reviews (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    concept_id BIGINT NOT NULL REFERENCES concepts(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    text TEXT NOT NULL,
    based_on INT NOT NULL DEFAULT 0,
    wrong_count INT NOT NULL DEFAULT 0,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>document_fulltexts</summary>

```sql
CREATE TABLE IF NOT EXISTS document_fulltexts (
    document_id BIGINT PRIMARY KEY REFERENCES project_documents(id) ON DELETE CASCADE,
    version TEXT NOT NULL,
    markdown TEXT NOT NULL,
    sha256 CHAR(64) NOT NULL,
    completeness TEXT NOT NULL CHECK (completeness IN ('complete', 'partial', 'unknown')),
    tool TEXT NOT NULL,
    notes JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_ranges JSONB NOT NULL DEFAULT '[]'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>study_review_events</summary>

```sql
CREATE TABLE IF NOT EXISTS study_review_events (
    id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    item_id BIGINT REFERENCES study_items(id) ON DELETE SET NULL,
    question TEXT NOT NULL,
    concept_name TEXT NOT NULL,
    reviewed BOOLEAN NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);
```

</details>

<details>
<summary>mistake_review_status</summary>

```sql
CREATE TABLE IF NOT EXISTS mistake_review_status (
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    source TEXT NOT NULL CHECK(source IN ('flashcard','quiz','assessment')),
    attempt_id BIGINT NOT NULL,
    question_id BIGINT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('not_reviewed','in_progress','reviewed')),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY(project_id,user_id,source,attempt_id,question_id)
);
```

</details>

### 12.5 Application Function and Class Index

Lists top-level functions, classes, and methods across `backend/app/` modules with signatures and source line links.

<details>
<summary>backend/app/agents/config.py</summary>

- [flag](../backend/app/agents/config.py#L8): `flag(name: str) -> bool`
- [enabled](../backend/app/agents/config.py#L15): `enabled() -> bool`
- Class [AgentConfig](../backend/app/agents/config.py#L20), bases: `object`.
- [AgentConfig.load](../backend/app/agents/config.py#L47): `AgentConfig.load(cls)`

</details>

<details>
<summary>backend/app/agents/context.py</summary>

- Class [AgentBudgetExceeded](../backend/app/agents/context.py#L15), bases: `RuntimeError`.
- Class [AgentContext](../backend/app/agents/context.py#L20), bases: `object`.
- [AgentContext.stage](../backend/app/agents/context.py#L51): `AgentContext.stage(self, phase)`
- [AgentContext.phase_limits](../backend/app/agents/context.py#L59): `AgentContext.phase_limits(self, phase = None)`
- [AgentContext.reserves](../backend/app/agents/context.py#L67): `AgentContext.reserves(self, phase)`
- [AgentContext.can_start](../backend/app/agents/context.py#L78): `AgentContext.can_start(self, phase, messages, tools = None)`
- [AgentContext.check](../backend/app/agents/context.py#L85): `AgentContext.check(self)`
- [AgentContext.authorize](../backend/app/agents/context.py#L94): `AgentContext.authorize(self)`
- [AgentContext.document](../backend/app/agents/context.py#L100): `AgentContext.document(self, document_id)`
- [AgentContext.remember](../backend/app/agents/context.py#L113): `AgentContext.remember(self, sources)`
- [AgentContext.validate_sources](../backend/app/agents/context.py#L124): `AgentContext.validate_sources(self)`
- [AgentContext.remember_requirements](../backend/app/agents/context.py#L133): `AgentContext.remember_requirements(self, rows)`
- [AgentContext.cited_requirements](../backend/app/agents/context.py#L144): `AgentContext.cited_requirements(self, answer: str)`
- [AgentContext.fits](../backend/app/agents/context.py#L158): `AgentContext.fits(self, messages, tools = None, reserve = 0)`
- [AgentContext._admit](../backend/app/agents/context.py#L163): `AgentContext._admit(self, messages, limits, tools, phase)`
- [AgentContext.charge](../backend/app/agents/context.py#L180): `AgentContext.charge(self, messages, limits, tools = None)`
- [AgentContext.settle](../backend/app/agents/context.py#L187): `AgentContext.settle(self, limits, payload, provider)`
- [AgentContext.source](../backend/app/agents/context.py#L203): `AgentContext.source(self, row, filename = None)`

</details>

<details>
<summary>backend/app/agents/experts/base.py</summary>

- Class [Expert](../backend/app/agents/experts/base.py#L6), bases: `object`.

</details>

<details>
<summary>backend/app/agents/graph.py</summary>

- [build_agent](../backend/app/agents/graph.py#L13): `build_agent(ctx: AgentContext, tools: dict[str, Tool], model = None)`

</details>

<details>
<summary>backend/app/agents/model.py</summary>

- Class [AgentResponseError](../backend/app/agents/model.py#L11), bases: `RuntimeError`.
- [AgentResponseError.__init__](../backend/app/agents/model.py#L14): `AgentResponseError.__init__(self, message, *, code = 'invalid_response_structure')`
- Class [AgentResponseTruncated](../backend/app/agents/model.py#L19), bases: `AgentResponseError`.
- [AgentResponseTruncated.__init__](../backend/app/agents/model.py#L20): `AgentResponseTruncated.__init__(self, message)`
- [parse_completion](../backend/app/agents/model.py#L24): `parse_completion(payload, provider)`
- [wire_messages](../backend/app/agents/model.py#L102): `wire_messages(messages, provider)`
- [invoke_model](../backend/app/agents/model.py#L120): `invoke_model(ctx, messages, tools)`

</details>

<details>
<summary>backend/app/agents/nodes.py</summary>

- [call_model](../backend/app/agents/nodes.py#L18): `call_model(state: AgentState, *, ctx: AgentContext, schemas: list[dict], model) -> dict`
- [execute_tools](../backend/app/agents/nodes.py#L89): `execute_tools(state: AgentState, *, ctx: AgentContext, tools: dict[str, Tool]) -> dict`
- [next_step](../backend/app/agents/nodes.py#L179): `next_step(state: AgentState) -> str`

</details>

<details>
<summary>backend/app/agents/observations.py</summary>

- [source_key](../backend/app/agents/observations.py#L5): `source_key(source)`
- [known_sources](../backend/app/agents/observations.py#L9): `known_sources(messages)`
- [compact_result](../backend/app/agents/observations.py#L25): `compact_result(result, known)`
- [admit_result](../backend/app/agents/observations.py#L42): `admit_result(result, messages, ctx, call, schemas)`

</details>

<details>
<summary>backend/app/agents/runtime.py</summary>

- [execute_agent_chat](../backend/app/agents/runtime.py#L22): `execute_agent_chat(project_id, user_id, query, history = None, top_k = 5, mode = 'hybrid')`

</details>

<details>
<summary>backend/app/agents/skills/__init__.py</summary>

- [review_mistakes_instructions](../backend/app/agents/skills/__init__.py#L5): `review_mistakes_instructions() -> str`

</details>

<details>
<summary>backend/app/agents/state.py</summary>

- Class [AgentState](../backend/app/agents/state.py#L5), bases: `TypedDict`.

</details>

<details>
<summary>backend/app/agents/tools/academic.py</summary>

- Class [Concept](../backend/app/agents/tools/academic.py#L13), bases: `Arguments`.
- Class [ReviewAttempts](../backend/app/agents/tools/academic.py#L17), bases: `Concept`.
- Class [Mistakes](../backend/app/agents/tools/academic.py#L21), bases: `Page`.
- Class [Practice](../backend/app/agents/tools/academic.py#L27), bases: `Arguments`.
- [academic_tools](../backend/app/agents/tools/academic.py#L33): `academic_tools(ctx: AgentContext) -> list[Tool]`

</details>

<details>
<summary>backend/app/agents/tools/base.py</summary>

- Class [Arguments](../backend/app/agents/tools/base.py#L10), bases: `BaseModel`.
- Class [Page](../backend/app/agents/tools/base.py#L14), bases: `Arguments`.
- Class [Tool](../backend/app/agents/tools/base.py#L20), bases: `object`.
- [Tool.schema](../backend/app/agents/tools/base.py#L26): `Tool.schema(self)`
- [page](../backend/app/agents/tools/base.py#L31): `page(rows: list[dict], args: Page) -> dict`
- [sources_result](../backend/app/agents/tools/base.py#L37): `sources_result(ctx: AgentContext, rows: list[dict]) -> list[dict]`

</details>

<details>
<summary>backend/app/agents/tools/documents.py</summary>

- Class [Search](../backend/app/agents/tools/documents.py#L13), bases: `Arguments`.
- Class [Document](../backend/app/agents/tools/documents.py#L20), bases: `Arguments`.
- Class [Passages](../backend/app/agents/tools/documents.py#L24), bases: `Document`.
- Class [Analyze](../backend/app/agents/tools/documents.py#L29), bases: `Document`.
- [document_tools](../backend/app/agents/tools/documents.py#L33): `document_tools(ctx: AgentContext) -> list[Tool]`

</details>

<details>
<summary>backend/app/agents/tools/registry.py</summary>

- [make_tools](../backend/app/agents/tools/registry.py#L11): `make_tools(ctx: AgentContext, expert: Expert) -> dict[str, Tool]`

</details>

<details>
<summary>backend/app/agents/tools/requirement.py</summary>

- Class [Requirement](../backend/app/agents/tools/requirement.py#L12), bases: `Arguments`.
- Class [ListRequirements](../backend/app/agents/tools/requirement.py#L16), bases: `Page`.
- [requirement_tools](../backend/app/agents/tools/requirement.py#L20): `requirement_tools(ctx: AgentContext) -> list[Tool]`

</details>

<details>
<summary>backend/app/agents/verification.py</summary>

- [review_failure](../backend/app/agents/verification.py#L31): `review_failure(error)`
- Class [SupportVerdict](../backend/app/agents/verification.py#L111), bases: `BaseModel`.
- Class [RevisionReply](../backend/app/agents/verification.py#L119), bases: `BaseModel`.
- [build_review_prompt](../backend/app/agents/verification.py#L126): `build_review_prompt(query, answer, sources)`
- [classify_answer](../backend/app/agents/verification.py#L149): `classify_answer(ctx, query, answer, model, version, previous_feedback = None)`
- [verify_answer](../backend/app/agents/verification.py#L217): `verify_answer(ctx, tools, query, result, model = None)`

</details>

<details>
<summary>backend/app/auth.py</summary>

- [hash_password](../backend/app/auth.py#L13): `hash_password(password: str) -> str`
- [verify_password](../backend/app/auth.py#L17): `verify_password(password: str, encoded_hash: str) -> bool`
- [create_access_token](../backend/app/auth.py#L21): `create_access_token(user_id: int, remember: bool) -> tuple[str, int]`
- [decode_access_token](../backend/app/auth.py#L33): `decode_access_token(token: str) -> int | None`

</details>

<details>
<summary>backend/app/core/document_chat.py</summary>

- [feature_enabled](../backend/app/core/document_chat.py#L7): `feature_enabled(name: str) -> bool`
- Class [ModelLimits](../backend/app/core/document_chat.py#L15), bases: `object`.
- [model_limits](../backend/app/core/document_chat.py#L22): `model_limits(settings: dict) -> ModelLimits`
- [input_units](../backend/app/core/document_chat.py#L40): `input_units(messages: list[dict]) -> int`
- [fits_budget](../backend/app/core/document_chat.py#L46): `fits_budget(messages: list[dict], limits: ModelLimits) -> bool`

</details>

<details>
<summary>backend/app/core/document_hierarchy.py</summary>

- [number](../backend/app/core/document_hierarchy.py#L10): `number(name, default, low, high, kind = int)`
- Class [HierarchyConfig](../backend/app/core/document_hierarchy.py#L21), bases: `object`.
- [HierarchyConfig.load](../backend/app/core/document_hierarchy.py#L34): `HierarchyConfig.load(cls)`
- Class [JobBudget](../backend/app/core/document_hierarchy.py#L50), bases: `object`.
- [JobBudget.__init__](../backend/app/core/document_hierarchy.py#L51): `JobBudget.__init__(self, config, active = True)`
- [JobBudget.remaining](../backend/app/core/document_hierarchy.py#L59): `JobBudget.remaining(self)`
- [JobBudget.check_plan](../backend/app/core/document_hierarchy.py#L65): `JobBudget.check_plan(self, calls, inputs, outputs)`
- [JobBudget.charge](../backend/app/core/document_hierarchy.py#L72): `JobBudget.charge(self, messages, limits)`
- [JobBudget.check_capacity](../backend/app/core/document_hierarchy.py#L85): `JobBudget.check_capacity(self, calls, inputs, outputs)`

</details>

<details>
<summary>backend/app/core/embedding_identity.py</summary>

- [valid_vector](../backend/app/core/embedding_identity.py#L6): `valid_vector(value)`
- [embedding_identity](../backend/app/core/embedding_identity.py#L13): `embedding_identity(settings, dimension = None)`

</details>

<details>
<summary>backend/app/core/embedding_input.py</summary>

- [build_embedding_input](../backend/app/core/embedding_input.py#L8): `build_embedding_input(content: str, summary: str | None = None, context_header: str | None = None) -> str`
- [chunk_embedding_input](../backend/app/core/embedding_input.py#L18): `chunk_embedding_input(chunk: dict) -> str`
- [embedding_input_hash](../backend/app/core/embedding_input.py#L22): `embedding_input_hash(chunk: dict) -> str`
- [document_embedding_profile](../backend/app/core/embedding_input.py#L26): `document_embedding_profile(settings, dimension = None)`

</details>

<details>
<summary>backend/app/core/endpoints.py</summary>

- [openai_compatible_url](../backend/app/core/endpoints.py#L4): `openai_compatible_url(base_url: str, resource: str) -> str`

</details>

<details>
<summary>backend/app/core/logging_config.py</summary>

- [setup_logging](../backend/app/core/logging_config.py#L25): `setup_logging() -> None`
- [_level](../backend/app/core/logging_config.py#L61): `_level() -> int`

</details>

<details>
<summary>backend/app/core/security.py</summary>

- [get_ssl_context](../backend/app/core/security.py#L5): `get_ssl_context() -> ssl.SSLContext`
- [validate_password_strength](../backend/app/core/security.py#L31): `validate_password_strength(value: str) -> str`

</details>

<details>
<summary>backend/app/core/sparse_search.py</summary>

- [terms](../backend/app/core/sparse_search.py#L9): `terms(text)`
- [tsquery](../backend/app/core/sparse_search.py#L18): `tsquery(tokens, join = ' | ')`
- [sparse_features](../backend/app/core/sparse_search.py#L23): `sparse_features(text, expansion_terms = ())`
- [sparse_query](../backend/app/core/sparse_search.py#L36): `sparse_query(text, expansion_terms = ())`
- [sparse_score_sql](../backend/app/core/sparse_search.py#L40): `sparse_score_sql(features)`

</details>

<details>
<summary>backend/app/core/upload_limit.py</summary>

- Class [RequestSizeLimit](../backend/app/core/upload_limit.py#L11), bases: `object`.
- [RequestSizeLimit.__init__](../backend/app/core/upload_limit.py#L12): `RequestSizeLimit.__init__(self, app: ASGIApp, max_bytes: int = MAX_REQUEST_BYTES, detail: str = TOO_LARGE_DETAIL) -> None`
- [RequestSizeLimit.__call__](../backend/app/core/upload_limit.py#L17): `RequestSizeLimit.__call__(self, scope: Scope, receive: Receive, send: Send) -> None`

</details>

<details>
<summary>backend/app/database.py</summary>

- [connect](../backend/app/database.py#L19): `connect() -> psycopg.Connection`
- [initialize_database](../backend/app/database.py#L47): `initialize_database() -> None`
- [find_user_by_id](../backend/app/database.py#L608): `find_user_by_id(user_id: int) -> dict | None`
- [find_user_by_email](../backend/app/database.py#L617): `find_user_by_email(email: str) -> dict | None`
- [create_user](../backend/app/database.py#L626): `create_user(username: str, email: str, password_hash: str) -> dict`
- [update_profile](../backend/app/database.py#L636): `update_profile(user_id: int, username: str, phone: str | None, birthday) -> dict | None`
- [verify_user](../backend/app/database.py#L647): `verify_user(user_id: int) -> None`
- [update_password](../backend/app/database.py#L652): `update_password(user_id: int, password_hash: str) -> None`
- [list_projects](../backend/app/database.py#L663): `list_projects(user_id: int) -> list[dict]`
- [find_project_by_id](../backend/app/database.py#L674): `find_project_by_id(project_id: int, user_id: int) -> dict | None`
- [create_project](../backend/app/database.py#L684): `create_project(user_id: int, title: str, expert: str = 'basic') -> dict`
- [update_project](../backend/app/database.py#L694): `update_project(project_id: int, user_id: int, title: str | None, is_pinned: bool | None, is_archived: bool | None, expert: str | None = None) -> dict | None`
- [delete_project](../backend/app/database.py#L716): `delete_project(project_id: int, user_id: int) -> bool`
- [list_collections](../backend/app/database.py#L730): `list_collections(user_id: int) -> list[dict]`
- [find_collection_by_id](../backend/app/database.py#L743): `find_collection_by_id(collection_id: int, user_id: int) -> dict | None`
- [create_collection](../backend/app/database.py#L755): `create_collection(user_id: int, title: str) -> dict`
- [update_collection](../backend/app/database.py#L766): `update_collection(collection_id: int, user_id: int, title: str | None) -> dict | None`
- [delete_collection](../backend/app/database.py#L778): `delete_collection(collection_id: int, user_id: int) -> bool`
- [add_project_to_collection](../backend/app/database.py#L787): `add_project_to_collection(collection_id: int, project_id: int, user_id: int) -> bool`
- [remove_project_from_collection](../backend/app/database.py#L809): `remove_project_from_collection(collection_id: int, project_id: int, user_id: int) -> bool`
- [get_user_settings](../backend/app/database.py#L828): `get_user_settings(user_id: int) -> dict`
- [update_user_settings](../backend/app/database.py#L850): `update_user_settings(user_id: int, embedding_provider: str, embedding_base_url: str, embedding_model: str, embedding_dimension: int, embedding_api_key: str = '', chat_provider: str = 'ollama', chat_base_url: str = 'http://localhost:11434', chat_model: str = 'llama3.2', chat_api_key: str = '') -> dict`
- [get_preprocessor_choices](../backend/app/database.py#L898): `get_preprocessor_choices(user_id: int) -> dict[str, str]`
- [set_preprocessor_choice](../backend/app/database.py#L907): `set_preprocessor_choice(user_id: int, file_type: str, tool: str) -> None`
- [create_project_document](../backend/app/database.py#L919): `create_project_document(project_id: int, user_id: int, filename: str, file_size: int, content_type: str, storage_key: str, total_chunks: int = 0, status: str = 'ready', processing_stage: str = 'completed', error_message: str | None = None, summary: str | None = None, category: str = 'requirements') -> dict`
- [list_project_documents](../backend/app/database.py#L943): `list_project_documents(project_id: int, user_id: int) -> list[dict]`
- [get_project_document](../backend/app/database.py#L951): `get_project_document(document_id: int, user_id: int) -> dict | None`
- [update_project_document_status](../backend/app/database.py#L959): `update_project_document_status(document_id: int, total_chunks: int, status: str, processing_stage: str | None = None, error_message: str | None = None, summary: str | None = None) -> dict | None`
- [fail_unfinished_documents](../backend/app/database.py#L975): `fail_unfinished_documents(error_message: str, document_id: int | None = None) -> list[int]`
- [restart_failed_document](../backend/app/database.py#L983): `restart_failed_document(document_id: int) -> dict | None`
- [delete_project_document](../backend/app/database.py#L990): `delete_project_document(document_id: int, user_id: int, delete_rules: bool = False, delete_frs: bool = False) -> dict | None`
- [save_document_chunks](../backend/app/database.py#L1004): `save_document_chunks(document_id: int, project_id: int, chunks: list[dict]) -> list[int]`
- [_vector_literal](../backend/app/database.py#L1013): `_vector_literal(embedding) -> str | None`
- [document_embedding_inventory](../backend/app/database.py#L1017): `document_embedding_inventory(document_id: int, user_id: int) -> list[dict]`
- [replace_chunk_embeddings](../backend/app/database.py#L1025): `replace_chunk_embeddings(document_id, project_id, user_id, version, chunks, vectors, profile)`
- [_lock_project](../backend/app/database.py#L1038): `_lock_project(connection, project_id: int) -> None`
- [project_transaction](../backend/app/database.py#L1043): `project_transaction(project_id: int)`
- [_apply_decisions](../backend/app/database.py#L1049): `_apply_decisions(connection, project_id: int) -> None`
- [_prune_ungrounded_study_data](../backend/app/database.py#L1065): `_prune_ungrounded_study_data(connection, project_id: int) -> None`
- [save_document_concepts](../backend/app/database.py#L1086): `save_document_concepts(project_id: int, document_id: int, concepts: list[dict], *, expected_version = None) -> None`
- [list_expansion_concepts](../backend/app/database.py#L1124): `list_expansion_concepts(project_id: int, user_id: int) -> list[dict]`
- [list_project_concepts](../backend/app/database.py#L1142): `list_project_concepts(project_id: int, user_id: int) -> list[dict]`
- [list_concept_topics](../backend/app/database.py#L1161): `list_concept_topics(project_id: int, user_id: int) -> list[dict]`
- [count_processing_documents](../backend/app/database.py#L1173): `count_processing_documents(project_id: int) -> int`
- [count_unsorted_concepts](../backend/app/database.py#L1180): `count_unsorted_concepts(project_id: int) -> int`
- [replace_concept_tree](../backend/app/database.py#L1191): `replace_concept_tree(project_id: int, topics: list[dict]) -> None`
- [find_concept](../backend/app/database.py#L1209): `find_concept(concept_id: int, project_id: int, user_id: int) -> dict | None`
- [get_concept_chunks](../backend/app/database.py#L1220): `get_concept_chunks(concept_id: int, project_id: int, user_id: int) -> list[dict]`
- [select_study_concepts](../backend/app/database.py#L1235): `select_study_concepts(project_id: int, user_id: int, concept_ids: list[int]) -> list[dict]`
- [get_concept_passages](../backend/app/database.py#L1247): `get_concept_passages(project_id: int, concept_ids: list[int], limit_per_concept: int) -> dict[int, list[dict]]`
- [list_study_texts](../backend/app/database.py#L1266): `list_study_texts(project_id: int, concept_ids: list[int], kind: str, limit_per_concept: int) -> dict[int, list[str]]`
- [create_study_items](../backend/app/database.py#L1284): `create_study_items(project_id: int, kind: str, items: list[dict]) -> list[int]`
- [list_study_items](../backend/app/database.py#L1310): `list_study_items(project_id: int, user_id: int, kind: str | None = None, concept_id: int | None = None, item_ids: list[int] | None = None) -> list[dict]`
- [get_study_item](../backend/app/database.py#L1354): `get_study_item(item_id: int, project_id: int, user_id: int) -> dict | None`
- [update_study_item_flags](../backend/app/database.py#L1359): `update_study_item_flags(item_id: int, project_id: int, user_id: int, starred: bool | None, mistake: bool | None) -> bool`
- [delete_study_item](../backend/app/database.py#L1374): `delete_study_item(item_id: int, project_id: int, user_id: int) -> bool`
- [record_study_attempt](../backend/app/database.py#L1386): `record_study_attempt(item_id: int, user_id: int, correct: bool, response: dict) -> dict`
- [list_wrong_attempts](../backend/app/database.py#L1396): `list_wrong_attempts(concept_id: int, project_id: int, user_id: int, limit: int) -> list[dict]`
- [list_quiz_review_attempts](../backend/app/database.py#L1409): `list_quiz_review_attempts(concept_id: int, project_id: int, user_id: int, limit: int) -> list[dict]`
- [count_concept_attempts](../backend/app/database.py#L1427): `count_concept_attempts(concept_id: int, user_id: int) -> int`
- [get_concept_review](../backend/app/database.py#L1438): `get_concept_review(concept_id: int, user_id: int) -> dict | None`
- [save_concept_review](../backend/app/database.py#L1450): `save_concept_review(concept_id: int, user_id: int, text: str, based_on: int, wrong_count: int) -> dict`
- [study_progress](../backend/app/database.py#L1460): `study_progress(project_id: int, user_id: int) -> list[dict]`
- [get_document_chunks](../backend/app/database.py#L1486): `get_document_chunks(document_id: int, user_id: int) -> list[dict]`
- [search_project_chunks](../backend/app/database.py#L1494): `search_project_chunks(project_id: int, user_id: int, query_vector: list[float], limit: int = 5) -> list[dict]`
- [sparse_query](../backend/app/database.py#L1508): `sparse_query(text: str, expansion_terms: tuple[str, ...] = ()) -> str`
- [hybrid_search_chunks](../backend/app/database.py#L1528): `hybrid_search_chunks(project_id, user_id, query_text, query_vector = None, limit = 5, rrf_k = 60, dense_weight = 1.0, sparse_weight = 1.0, document_ids = None, expansion_terms = (), query_profile = None, diagnostics = None)`
- [_text_key](../backend/app/database.py#L1538): `_text_key(text: str) -> str`
- [replace_document_requirements](../backend/app/database.py#L1542): `replace_document_requirements(project_id: int, document_id: int, requirements: list[dict]) -> None`
- [list_project_requirements](../backend/app/database.py#L1612): `list_project_requirements(project_id: int, user_id: int, include_drafts: bool = False, include_supporting: bool = True) -> list[dict]`
- [get_project_requirement](../backend/app/database.py#L1641): `get_project_requirement(requirement_id: int, project_id: int, user_id: int) -> dict | None`
- [create_requirement_note](../backend/app/database.py#L1651): `create_requirement_note(project_id: int, title: str, text: str, kind: str, code: str, embedding) -> dict`
- [delete_requirement_note](../backend/app/database.py#L1661): `delete_requirement_note(requirement_id: int, project_id: int, user_id: int) -> bool`
- [list_project_frs](../backend/app/database.py#L1709): `list_project_frs(project_id: int, user_id: int) -> list[dict]`
- [get_project_fr](../backend/app/database.py#L1720): `get_project_fr(requirement_id: int, project_id: int, user_id: int) -> dict | None`
- [update_functional_requirement](../backend/app/database.py#L1729): `update_functional_requirement(requirement_id: int, project_id: int, user_id: int, changes: dict) -> dict | None`
- [delete_functional_requirement](../backend/app/database.py#L1760): `delete_functional_requirement(requirement_id: int, project_id: int, user_id: int) -> bool`
- [confirm_requirements](../backend/app/database.py#L1776): `confirm_requirements(project_id: int, ids: list[int] | None = None) -> list[int]`
- [list_requirement_documents](../backend/app/database.py#L1793): `list_requirement_documents(project_id: int, user_id: int) -> list[dict]`
- [select_documents_for_analysis](../backend/app/database.py#L1810): `select_documents_for_analysis(project_id: int, user_id: int, document_ids: list[int] | None) -> list[dict]`
- [find_requirement](../backend/app/database.py#L1828): `find_requirement(requirement_id: int, project_id: int, user_id: int) -> dict | None`
- [get_requirement_chunks](../backend/app/database.py#L1839): `get_requirement_chunks(requirement_id: int, project_id: int, user_id: int) -> list[dict]`
- [list_project_requirement_rows](../backend/app/database.py#L1854): `list_project_requirement_rows(project_id: int) -> list[dict]`
- [embedding_neighbours](../backend/app/database.py#L1868): `embedding_neighbours(project_id: int, requirement_id: int, limit: int, kinds: tuple[str, ...] | None = None) -> list[int]`
- [count_unanalysed_requirements](../backend/app/database.py#L1893): `count_unanalysed_requirements(project_id: int) -> int`
- [reset_requirement_analysis](../backend/app/database.py#L1903): `reset_requirement_analysis(project_id: int) -> None`
- [replace_requirement_links](../backend/app/database.py#L1909): `replace_requirement_links(project_id: int, requirement_ids: list[int], links: list[dict], kind: str = 'rule', origin: str = 'model') -> None`
- [list_requirement_links](../backend/app/database.py#L1966): `list_requirement_links(project_id: int, user_id: int, include_fr_rule: bool = True) -> list[dict]`
- [create_assessment](../backend/app/database.py#L2001): `create_assessment(project_id: int, user_id: int, title: str, source: str, template_name: str, blueprint: dict, duration_minutes: int) -> dict`
- [finish_assessment](../backend/app/database.py#L2011): `finish_assessment(assessment_id: int, status: str, error_message: str = '', dropped: int = 0, checked: bool = True) -> None`
- [insert_assessment_questions](../backend/app/database.py#L2019): `insert_assessment_questions(assessment_id: int, questions: list[dict]) -> list[int]`
- [list_assessments](../backend/app/database.py#L2046): `list_assessments(project_id: int, user_id: int) -> list[dict]`
- [resolve_requirement_link](../backend/app/database.py#L2054): `resolve_requirement_link(link_id: int, project_id: int, user_id: int, resolution: str, note: str) -> dict | None`
- [requirements_near_vector](../backend/app/database.py#L2070): `requirements_near_vector(project_id: int, vector: list[float], limit: int) -> list[int]`
- [list_requirement_rows_for_rules](../backend/app/database.py#L2102): `list_requirement_rows_for_rules(project_id: int) -> list[dict]`
- [list_pending_rule_requirements](../backend/app/database.py#L2113): `list_pending_rule_requirements(project_id: int, force: bool = False) -> list[dict]`
- [count_unmatched_requirements](../backend/app/database.py#L2125): `count_unmatched_requirements(project_id: int) -> int`
- [list_global_rule_ids](../backend/app/database.py#L2135): `list_global_rule_ids(project_id: int) -> list[int]`
- [reset_rule_matching](../backend/app/database.py#L2145): `reset_rule_matching(project_id: int) -> None`
- [mark_rules_checked](../backend/app/database.py#L2151): `mark_rules_checked(project_id: int, requirement_ids: list[int]) -> None`
- [upsert_requirement_rules](../backend/app/database.py#L2167): `upsert_requirement_rules(project_id: int, edges: list[dict], replace_fr: int | None = None) -> None`
- [list_project_requirement_rules](../backend/app/database.py#L2216): `list_project_requirement_rules(project_id: int, user_id: int) -> list[dict]`
- [list_fr_rules](../backend/app/database.py#L2229): `list_fr_rules(project_id: int, user_id: int, fr_id: int, include_dismissed: bool = False) -> list[dict]`
- [list_global_rules](../backend/app/database.py#L2253): `list_global_rules(project_id: int, user_id: int, include_dismissed: bool = False) -> list[dict]`
- [list_rule_overrides](../backend/app/database.py#L2268): `list_rule_overrides(project_id: int, fr_id: int) -> dict[int, str]`
- [set_requirement_rule_override](../backend/app/database.py#L2278): `set_requirement_rule_override(project_id: int, user_id: int, fr_id: int, rule_id: int, rule_status: str) -> bool`
- [delete_requirement_rule](../backend/app/database.py#L2310): `delete_requirement_rule(rule_id: int, project_id: int, user_id: int) -> bool`
- [list_confirmed_fr_ids](../backend/app/database.py#L2334): `list_confirmed_fr_ids(project_id: int) -> list[int]`
- [list_fr_rule_pairs](../backend/app/database.py#L2345): `list_fr_rule_pairs(project_id: int) -> list[dict]`
- [clear_global_rules](../backend/app/database.py#L2373): `clear_global_rules(project_id: int, rule_ids: list[int]) -> None`
- [list_rule_frs](../backend/app/database.py#L2392): `list_rule_frs(project_id: int, user_id: int, rule_id: int) -> list[dict]`
- [get_requirement_rule](../backend/app/database.py#L2407): `get_requirement_rule(edge_id: int, project_id: int, user_id: int) -> dict | None`
- [resolve_requirement_rule](../backend/app/database.py#L2419): `resolve_requirement_rule(edge_id: int, project_id: int, user_id: int, strength: str | None, status: str | None) -> dict | None`
- [get_assessment](../backend/app/database.py#L2435): `get_assessment(assessment_id: int, project_id: int, user_id: int) -> dict | None`
- [delete_assessment](../backend/app/database.py#L2443): `delete_assessment(assessment_id: int, project_id: int, user_id: int) -> bool`
- [list_assessment_questions](../backend/app/database.py#L2454): `list_assessment_questions(assessment_id: int) -> list[dict]`
- [get_chunks_by_ids](../backend/app/database.py#L2467): `get_chunks_by_ids(project_id: int, chunk_ids: list[int]) -> dict[int, dict]`
- [create_assessment_attempt](../backend/app/database.py#L2475): `create_assessment_attempt(assessment_id: int, user_id: int, total: int, duration_minutes: int) -> dict`
- [get_assessment_attempt](../backend/app/database.py#L2485): `get_assessment_attempt(attempt_id: int, assessment_id: int, user_id: int) -> dict | None`
- [list_assessment_attempts](../backend/app/database.py#L2495): `list_assessment_attempts(assessment_id: int, user_id: int) -> list[dict]`
- [save_attempt_answers](../backend/app/database.py#L2506): `save_attempt_answers(attempt_id: int, answers: dict) -> dict | None`
- [submit_attempt](../backend/app/database.py#L2516): `submit_attempt(attempt_id: int, answers: dict, marking: dict, score: float | None, late: bool, marking_error: str, status: str) -> dict | None`
- [assessment_concepts_with_passages](../backend/app/database.py#L2527): `assessment_concepts_with_passages(project_id: int, user_id: int) -> list[dict]`
- [set_quiz_reviewed](../backend/app/database.py#L2541): `set_quiz_reviewed(item_id: int, project_id: int, user_id: int, reviewed: bool) -> bool`
- [list_study_review_events](../backend/app/database.py#L2558): `list_study_review_events(project_id: int, user_id: int, offset: int, limit: int) -> list[dict]`

</details>

<details>
<summary>backend/app/dependencies.py</summary>

- [public_user](../backend/app/dependencies.py#L8): `public_user(user: dict) -> UserResponse`
- [current_user](../backend/app/dependencies.py#L18): `current_user(session: str | None = Cookie(default=None, alias=COOKIE_NAME)) -> dict`

</details>

<details>
<summary>backend/app/main.py</summary>

- [lifespan](../backend/app/main.py#L63): `lifespan(_: FastAPI)`

</details>

<details>
<summary>backend/app/repositories/common.py</summary>

- [lock_project](../backend/app/repositories/common.py#L4): `lock_project(connection, project_id: int) -> None`
- [vector_literal](../backend/app/repositories/common.py#L8): `vector_literal(embedding) -> str | None`

</details>

<details>
<summary>backend/app/repositories/document_chunks.py</summary>

- [save_document_chunks](../backend/app/repositories/document_chunks.py#L7): `save_document_chunks(document_id: int, project_id: int, chunks: list[dict], *, connection_factory) -> list[int]`
- [get_document_chunks](../backend/app/repositories/document_chunks.py#L62): `get_document_chunks(document_id: int, user_id: int, *, connection_factory) -> list[dict]`
- [get_chunks_by_ids](../backend/app/repositories/document_chunks.py#L78): `get_chunks_by_ids(project_id: int, chunk_ids: list[int], *, connection_factory) -> dict[int, dict]`

</details>

<details>
<summary>backend/app/repositories/documents.py</summary>

- [create_project_document](../backend/app/repositories/documents.py#L5): `create_project_document(project_id: int, user_id: int, filename: str, file_size: int, content_type: str, storage_key: str, total_chunks: int = 0, status: str = 'ready', processing_stage: str = 'completed', error_message: str | None = None, summary: str | None = None, category: str = 'requirements', *, connection_factory) -> dict`
- [list_project_documents](../backend/app/repositories/documents.py#L38): `list_project_documents(project_id: int, user_id: int, *, connection_factory) -> list[dict]`
- [get_project_document](../backend/app/repositories/documents.py#L52): `get_project_document(document_id: int, user_id: int, *, connection_factory) -> dict | None`
- [update_project_document_status](../backend/app/repositories/documents.py#L65): `update_project_document_status(document_id: int, total_chunks: int, status: str, processing_stage: str | None = None, error_message: str | None = None, summary: str | None = None, *, connection_factory) -> dict | None`
- [fail_unfinished_documents](../backend/app/repositories/documents.py#L96): `fail_unfinished_documents(error_message: str, document_id: int | None = None, *, connection_factory) -> list[int]`
- [restart_failed_document](../backend/app/repositories/documents.py#L109): `restart_failed_document(document_id: int, *, connection_factory) -> dict | None`
- [delete_project_document](../backend/app/repositories/documents.py#L129): `delete_project_document(document_id: int, user_id: int, delete_rules: bool = False, delete_frs: bool = False, *, connection_factory, prune_ungrounded_study_data, apply_decisions) -> dict | None`
- [count_processing_documents](../backend/app/repositories/documents.py#L177): `count_processing_documents(project_id: int, *, connection_factory) -> int`

</details>

<details>
<summary>backend/app/repositories/embedding_index.py</summary>

- [document_embedding_inventory](../backend/app/repositories/embedding_index.py#L9): `document_embedding_inventory(document_id: int, user_id: int, *, connection_factory) -> list[dict]`
- [replace_chunk_embeddings](../backend/app/repositories/embedding_index.py#L31): `replace_chunk_embeddings(document_id, project_id, user_id, version, chunks, vectors, profile, *, connection_factory)`

</details>

<details>
<summary>backend/app/repositories/retrieval.py</summary>

- Class [RetrievalSearchError](../backend/app/repositories/retrieval.py#L7), bases: `RuntimeError`.
- [search](../backend/app/repositories/retrieval.py#L11): `search(connect, sparse_query, project_id, user_id, query_text, query_vector = None, limit = 5, rrf_k = 60, dense_weight = 1.0, sparse_weight = 1.0, document_ids = None, expansion_terms = (), query_profile = None, diagnostics = None)`
- [search_project_chunks](../backend/app/repositories/retrieval.py#L104): `search_project_chunks(project_id: int, user_id: int, query_vector: list[float], limit: int = 5, *, connection_factory) -> list[dict]`

</details>

<details>
<summary>backend/app/routers/assessments.py</summary>

- [_verify_project_access](../backend/app/routers/assessments.py#L56): `_verify_project_access(project_id: int, user_id: int)`
- [_require_assessment](../backend/app/routers/assessments.py#L63): `_require_assessment(assessment_id: int, project_id: int, user_id: int) -> dict`
- [_require_attempt](../backend/app/routers/assessments.py#L70): `_require_attempt(attempt_id: int, assessment_id: int, user_id: int) -> dict`
- [_attempt_summary](../backend/app/routers/assessments.py#L77): `_attempt_summary(row: dict) -> AttemptSummary`
- [_summary](../backend/app/routers/assessments.py#L84): `_summary(row: dict, user_id: int) -> AssessmentSummary`
- [_public](../backend/app/routers/assessments.py#L94): `_public(question: dict) -> QuestionPublic`
- [_detail](../backend/app/routers/assessments.py#L101): `_detail(row: dict, user_id: int) -> AssessmentDetail`
- [_attempt_response](../backend/app/routers/assessments.py#L106): `_attempt_response(attempt: dict, assessment: dict, project_id: int) -> AttemptResponse`
- [create](../backend/app/routers/assessments.py#L142): `create(project_id: int, payload: AssessmentCreateRequest, background_tasks: BackgroundTasks, user: dict = Depends(current_user)) -> AssessmentDetail`
- [read_template](../backend/app/routers/assessments.py#L152): `read_template(project_id: int, file: UploadFile = File(...), user: dict = Depends(current_user)) -> TemplateParseResponse`
- [list_all](../backend/app/routers/assessments.py#L170): `list_all(project_id: int, user: dict = Depends(current_user)) -> list[AssessmentSummary]`
- [get_one](../backend/app/routers/assessments.py#L176): `get_one(project_id: int, assessment_id: RowId, user: dict = Depends(current_user)) -> AssessmentDetail`
- [remove](../backend/app/routers/assessments.py#L182): `remove(project_id: int, assessment_id: RowId, user: dict = Depends(current_user))`
- [start_attempt](../backend/app/routers/assessments.py#L190): `start_attempt(project_id: int, assessment_id: RowId, user: dict = Depends(current_user)) -> AttemptResponse`
- [list_attempts](../backend/app/routers/assessments.py#L200): `list_attempts(project_id: int, assessment_id: RowId, user: dict = Depends(current_user)) -> list[AttemptSummary]`
- [get_attempt](../backend/app/routers/assessments.py#L207): `get_attempt(project_id: int, assessment_id: RowId, attempt_id: RowId, user: dict = Depends(current_user)) -> AttemptResponse`
- [save_answers](../backend/app/routers/assessments.py#L214): `save_answers(project_id: int, assessment_id: RowId, attempt_id: RowId, payload: AttemptAnswersRequest, user: dict = Depends(current_user)) -> AttemptResponse`
- [_mark](../backend/app/routers/assessments.py#L224): `_mark(attempt: dict, assessment: dict, project_id: int, answers: dict[str, str], user_id: int) -> dict`
- [submit](../backend/app/routers/assessments.py#L243): `submit(project_id: int, assessment_id: RowId, attempt_id: RowId, payload: AttemptAnswersRequest, user: dict = Depends(current_user)) -> AttemptResponse`
- [mark_again](../backend/app/routers/assessments.py#L254): `mark_again(project_id: int, assessment_id: RowId, attempt_id: RowId, user: dict = Depends(current_user)) -> AttemptResponse`

</details>

<details>
<summary>backend/app/routers/auth.py</summary>

- [login](../backend/app/routers/auth.py#L28): `login(payload: LoginRequest, response: Response) -> UserResponse`
- [register](../backend/app/routers/auth.py#L47): `register(payload: RegisterRequest) -> dict[str, str]`
- [verify_email](../backend/app/routers/auth.py#L61): `verify_email(payload: VerifyEmailRequest) -> dict[str, str]`
- [forgot_password](../backend/app/routers/auth.py#L69): `forgot_password(payload: EmailRequest) -> dict[str, str]`
- [reset_password](../backend/app/routers/auth.py#L74): `reset_password(payload: ResetPasswordRequest) -> dict[str, str]`
- [me](../backend/app/routers/auth.py#L83): `me(user: dict = Depends(current_user)) -> UserResponse`
- [patch_me](../backend/app/routers/auth.py#L88): `patch_me(payload: ProfileUpdateRequest, user: dict = Depends(current_user)) -> UserResponse`
- [logout](../backend/app/routers/auth.py#L96): `logout(response: Response) -> None`

</details>

<details>
<summary>backend/app/routers/charts.py</summary>

- [_verify_project_access](../backend/app/routers/charts.py#L16): `_verify_project_access(project_id: int, user_id: int)`
- [get_tables](../backend/app/routers/charts.py#L24): `get_tables(project_id: int, user: dict = Depends(current_user)) -> list[TableSummary]`
- [make_chart](../backend/app/routers/charts.py#L42): `make_chart(project_id: int, payload: ChartRequest, user: dict = Depends(current_user)) -> ChartResponse`

</details>

<details>
<summary>backend/app/routers/chat.py</summary>

- [expand_chat_answer](../backend/app/routers/chat.py#L20): `expand_chat_answer(project_id: int, request: Request, payload: KnowledgeExpansionRequest, user: dict = Depends(current_user))`
- [_verify_project_access](../backend/app/routers/chat.py#L37): `_verify_project_access(project_id: int, user_id: int)`
- [project_chat_query](../backend/app/routers/chat.py#L48): `project_chat_query(project_id: int, request: Request, payload: ChatRequest, user: dict = Depends(current_user)) -> ChatResponse`

</details>

<details>
<summary>backend/app/routers/chunking.py</summary>

- [chunk_document](../backend/app/routers/chunking.py#L12): `chunk_document(request: ChunkRequest, user: dict = Depends(current_user)) -> ChunkResponse`
- [chunk_uploaded_file](../backend/app/routers/chunking.py#L43): `chunk_uploaded_file(file: UploadFile = File(...), chunk_size: int = 512, user: dict = Depends(current_user)) -> ChunkResponse`

</details>

<details>
<summary>backend/app/routers/collections.py</summary>

- [get_collections](../backend/app/routers/collections.py#L24): `get_collections(user: dict = Depends(current_user)) -> list[dict]`
- [post_collection](../backend/app/routers/collections.py#L29): `post_collection(payload: CollectionCreateRequest, user: dict = Depends(current_user)) -> dict`
- [patch_collection](../backend/app/routers/collections.py#L34): `patch_collection(collection_id: int, payload: CollectionUpdateRequest, user: dict = Depends(current_user)) -> dict`
- [remove_collection](../backend/app/routers/collections.py#L42): `remove_collection(collection_id: int, user: dict = Depends(current_user)) -> None`
- [post_collection_project](../backend/app/routers/collections.py#L48): `post_collection_project(collection_id: int, payload: CollectionProjectRequest, user: dict = Depends(current_user)) -> dict`
- [delete_collection_project](../backend/app/routers/collections.py#L57): `delete_collection_project(collection_id: int, project_id: int, user: dict = Depends(current_user)) -> dict`

</details>

<details>
<summary>backend/app/routers/concepts.py</summary>

- [_verify_project_access](../backend/app/routers/concepts.py#L22): `_verify_project_access(project_id: int, user_id: int)`
- [get_concepts](../backend/app/routers/concepts.py#L30): `get_concepts(project_id: int, user: dict = Depends(current_user)) -> list[ConceptResponse]`
- [get_topics](../backend/app/routers/concepts.py#L36): `get_topics(project_id: int, user: dict = Depends(current_user)) -> list[ConceptTopicResponse]`
- [organise](../backend/app/routers/concepts.py#L42): `organise(project_id: int, user: dict = Depends(current_user)) -> ConceptTreeResponse`
- [get_concept_sources](../backend/app/routers/concepts.py#L56): `get_concept_sources(project_id: int, concept_id: int, user: dict = Depends(current_user)) -> list[ConceptChunkResponse]`

</details>

<details>
<summary>backend/app/routers/documents.py</summary>

- [_storage_name](../backend/app/routers/documents.py#L33): `_storage_name(filename: str) -> str`
- [_clean_category](../backend/app/routers/documents.py#L37): `_clean_category(raw: str) -> str`
- [_storage_unreachable](../backend/app/routers/documents.py#L48): `_storage_unreachable(consequence: str) -> HTTPException`
- [_content_disposition](../backend/app/routers/documents.py#L55): `_content_disposition(filename: str) -> str`
- [_verify_project_access](../backend/app/routers/documents.py#L62): `_verify_project_access(project_id: int, user_id: int)`
- [get_documents](../backend/app/routers/documents.py#L73): `get_documents(project_id: int, user: dict = Depends(current_user)) -> List[DocumentResponse]`
- [upload_document](../backend/app/routers/documents.py#L83): `upload_document(project_id: int, background_tasks: BackgroundTasks, file: UploadFile = File(...), category: str = Form('requirements'), chunk_size: int = 512, user: dict = Depends(current_user)) -> DocumentUploadResponse`
- [get_single_document](../backend/app/routers/documents.py#L151): `get_single_document(project_id: int, document_id: int, user: dict = Depends(current_user)) -> DocumentResponse`
- [retry_document](../backend/app/routers/documents.py#L167): `retry_document(project_id: int, document_id: int, background_tasks: BackgroundTasks, chunk_size: int = 512, user: dict = Depends(current_user)) -> DocumentResponse`
- [get_chunks_for_document](../backend/app/routers/documents.py#L200): `get_chunks_for_document(project_id: int, document_id: int, user: dict = Depends(current_user)) -> List[DocumentChunkResponse]`
- [embedding_index_status](../backend/app/routers/documents.py#L214): `embedding_index_status(project_id: int, document_id: int, user: dict = Depends(current_user))`
- [rebuild_embedding_index](../backend/app/routers/documents.py#L222): `rebuild_embedding_index(project_id: int, document_id: int, user: dict = Depends(current_user))`
- [download_document](../backend/app/routers/documents.py#L234): `download_document(project_id: int, document_id: int, user: dict = Depends(current_user))`
- [remove_document](../backend/app/routers/documents.py#L263): `remove_document(project_id: int, document_id: int, delete_rules: bool = False, delete_frs: bool = False, user: dict = Depends(current_user))`

</details>

<details>
<summary>backend/app/routers/frs.py</summary>

- [_verify_project_access](../backend/app/routers/frs.py#L42): `_verify_project_access(project_id: int, user_id: int, expert: str = 'requirements') -> dict`
- [_fr](../backend/app/routers/frs.py#L51): `_fr(row: dict) -> FrResponse`
- [_list](../backend/app/routers/frs.py#L55): `_list(project_id: int, user_id: int) -> FrListResponse`
- [get_frs](../backend/app/routers/frs.py#L68): `get_frs(project_id: int, user: dict = Depends(current_user)) -> FrListResponse`
- [edit_fr](../backend/app/routers/frs.py#L74): `edit_fr(project_id: int, fr_id: int, payload: FrUpdateRequest, background_tasks: BackgroundTasks, user: dict = Depends(current_user)) -> FrResponse`
- [remove_fr](../backend/app/routers/frs.py#L104): `remove_fr(project_id: int, fr_id: int, user: dict = Depends(current_user))`
- [confirm](../backend/app/routers/frs.py#L112): `confirm(project_id: int, background_tasks: BackgroundTasks, payload: FrConfirmRequest | None = None, user: dict = Depends(current_user)) -> FrConfirmResponse`

</details>

<details>
<summary>backend/app/routers/health.py</summary>

- [health](../backend/app/routers/health.py#L12): `health() -> dict[str, object]`

</details>

<details>
<summary>backend/app/routers/preprocessors.py</summary>

- [get_preprocessors](../backend/app/routers/preprocessors.py#L16): `get_preprocessors(user: dict = Depends(current_user)) -> dict`
- [choose_preprocessor](../backend/app/routers/preprocessors.py#L21): `choose_preprocessor(file_type: str, payload: PreprocessorChoiceRequest, user: dict = Depends(current_user)) -> dict`

</details>

<details>
<summary>backend/app/routers/projects.py</summary>

- [get_projects](../backend/app/routers/projects.py#L27): `get_projects(user: dict = Depends(current_user)) -> list[dict]`
- [post_project](../backend/app/routers/projects.py#L32): `post_project(payload: ProjectCreateRequest, user: dict = Depends(current_user)) -> dict`
- [get_project](../backend/app/routers/projects.py#L37): `get_project(project_id: int, user: dict = Depends(current_user)) -> dict`
- [patch_project](../backend/app/routers/projects.py#L45): `patch_project(project_id: int, payload: ProjectUpdateRequest, user: dict = Depends(current_user)) -> dict`
- [remove_project](../backend/app/routers/projects.py#L66): `remove_project(project_id: int, user: dict = Depends(current_user)) -> None`

</details>

<details>
<summary>backend/app/routers/requirements.py</summary>

- [_verify_project_access](../backend/app/routers/requirements.py#L85): `_verify_project_access(project_id: int, user_id: int)`
- [_documents](../backend/app/routers/requirements.py#L92): `_documents(project_id: int, user_id: int) -> list[RequirementDocumentStatus]`
- [get_requirements](../backend/app/routers/requirements.py#L97): `get_requirements(project_id: int, user: dict = Depends(current_user)) -> RequirementListResponse`
- [_ref](../backend/app/routers/requirements.py#L108): `_ref(row: dict) -> RequirementRefResponse`
- [_attachment](../backend/app/routers/requirements.py#L112): `_attachment(stem: str, extension: str, body: str, media_type: str) -> Response`
- [export_requirements](../backend/app/routers/requirements.py#L121): `export_requirements(project_id: int, format: Literal['json', 'csv', 'links-csv'] = 'json', user: dict = Depends(current_user)) -> Response`
- [analyse](../backend/app/routers/requirements.py#L156): `analyse(project_id: int, background_tasks: BackgroundTasks, payload: AnalyseRequest | None = None, user: dict = Depends(current_user)) -> list[RequirementDocumentStatus]`
- [_links](../backend/app/routers/requirements.py#L173): `_links(project_id: int, user_id: int) -> RequirementLinksResponse`
- [get_links](../backend/app/routers/requirements.py#L183): `get_links(project_id: int, user: dict = Depends(current_user)) -> RequirementLinksResponse`
- [analyse_links](../backend/app/routers/requirements.py#L189): `analyse_links(project_id: int, background_tasks: BackgroundTasks, payload: LinkAnalyseRequest | None = None, user: dict = Depends(current_user)) -> RequirementLinksResponse`
- [ask](../backend/app/routers/requirements.py#L210): `ask(project_id: int, payload: RequirementAskRequest, user: dict = Depends(current_user)) -> RequirementAnswerResponse`
- [resolve_link](../backend/app/routers/requirements.py#L233): `resolve_link(project_id: int, link_id: int, payload: LinkResolveRequest, user: dict = Depends(current_user)) -> RequirementLinkResponse`
- [create_note](../backend/app/routers/requirements.py#L242): `create_note(project_id: int, payload: RequirementNoteRequest, user: dict = Depends(current_user)) -> RequirementNoteResponse`
- [remove_note](../backend/app/routers/requirements.py#L260): `remove_note(project_id: int, requirement_id: int, user: dict = Depends(current_user))`
- [analyse_rules](../backend/app/routers/requirements.py#L268): `analyse_rules(project_id: int, background_tasks: BackgroundTasks, payload: RuleAnalyseRequest | None = None, user: dict = Depends(current_user)) -> RuleMatchStatus`
- [_rule_status](../backend/app/routers/requirements.py#L288): `_rule_status(project_id: int) -> RuleMatchStatus`
- [_rule_link](../backend/app/routers/requirements.py#L292): `_rule_link(row: dict) -> RequirementRuleLink`
- [_rule_conflicts](../backend/app/routers/requirements.py#L305): `_rule_conflicts(project_id: int, user_id: int, fr: dict, rows: list[dict], globals_: list[dict]) -> list[RuleConflict]`
- [_requirement_ref](../backend/app/routers/requirements.py#L350): `_requirement_ref(row: dict) -> RuleRef`
- [get_rule_frs](../backend/app/routers/requirements.py#L355): `get_rule_frs(project_id: int, rule_id: int, user: dict = Depends(current_user)) -> RuleFrsResponse`
- [get_requirement_rules](../backend/app/routers/requirements.py#L370): `get_requirement_rules(project_id: int, requirement_id: int, user: dict = Depends(current_user)) -> RequirementRulesResponse`
- [get_global_rules](../backend/app/routers/requirements.py#L395): `get_global_rules(project_id: int, user: dict = Depends(current_user)) -> RequirementRulesResponse`
- [resolve_rule](../backend/app/routers/requirements.py#L412): `resolve_rule(project_id: int, edge_id: int, payload: RuleResolveRequest, user: dict = Depends(current_user)) -> RequirementRuleResponse`
- [override_global_rule](../backend/app/routers/requirements.py#L436): `override_global_rule(project_id: int, requirement_id: int, rule_id: int, payload: RuleOverrideRequest, user: dict = Depends(current_user)) -> RequirementRuleLink`
- [delete_rule](../backend/app/routers/requirements.py#L466): `delete_rule(project_id: int, rule_id: int, user: dict = Depends(current_user)) -> Response`
- [get_similar](../backend/app/routers/requirements.py#L475): `get_similar(project_id: int, requirement_id: int, user: dict = Depends(current_user)) -> list[RequirementRefResponse]`
- [get_requirement_sources](../backend/app/routers/requirements.py#L517): `get_requirement_sources(project_id: int, requirement_id: int, user: dict = Depends(current_user)) -> list[RequirementChunkResponse]`

</details>

<details>
<summary>backend/app/routers/retrieval.py</summary>

- [_verify_project_access](../backend/app/routers/retrieval.py#L14): `_verify_project_access(project_id: int, user_id: int)`
- [execute_hybrid_retrieval](../backend/app/routers/retrieval.py#L25): `execute_hybrid_retrieval(project_id: int, payload: RetrievalQueryRequest, user: dict = Depends(current_user)) -> RetrievalResponse`

</details>

<details>
<summary>backend/app/routers/settings.py</summary>

- [get_settings](../backend/app/routers/settings.py#L17): `get_settings(user: dict = Depends(current_user)) -> dict`
- [patch_settings](../backend/app/routers/settings.py#L22): `patch_settings(payload: SettingsUpdateRequest, user: dict = Depends(current_user)) -> dict`
- [test_embedding](../backend/app/routers/settings.py#L38): `test_embedding(payload: TestEmbeddingRequest, user: dict = Depends(current_user)) -> dict`
- [test_chat](../backend/app/routers/settings.py#L43): `test_chat(payload: TestChatRequest, user: dict = Depends(current_user)) -> dict`

</details>

<details>
<summary>backend/app/routers/study.py</summary>

- [_verify_project_access](../backend/app/routers/study.py#L49): `_verify_project_access(project_id: int, user_id: int)`
- [_item_response](../backend/app/routers/study.py#L56): `_item_response(row: dict, reveal: bool = False) -> StudyItemResponse`
- [_require_item](../backend/app/routers/study.py#L81): `_require_item(item_id: int, project_id: int, user_id: int) -> dict`
- [generate](../backend/app/routers/study.py#L89): `generate(project_id: int, payload: StudyGenerateRequest, user: dict = Depends(current_user)) -> StudyGenerateResponse`
- [get_items](../backend/app/routers/study.py#L112): `get_items(project_id: int, kind: Optional[StudyKind] = None, concept_id: Optional[int] = None, user: dict = Depends(current_user)) -> list[StudyItemResponse]`
- [update_item](../backend/app/routers/study.py#L123): `update_item(project_id: int, item_id: ItemId, payload: StudyItemUpdateRequest, user: dict = Depends(current_user)) -> StudyItemResponse`
- [remove_item](../backend/app/routers/study.py#L138): `remove_item(project_id: int, item_id: ItemId, user: dict = Depends(current_user))`
- [answer_item](../backend/app/routers/study.py#L146): `answer_item(project_id: int, item_id: ItemId, payload: StudyAttemptRequest, user: dict = Depends(current_user)) -> StudyAttemptResponse`
- [get_progress](../backend/app/routers/study.py#L169): `get_progress(project_id: int, user: dict = Depends(current_user)) -> list[ConceptProgressResponse]`
- [_review_response](../backend/app/routers/study.py#L190): `_review_response(row: dict) -> ConceptReviewResponse`
- [get_review](../backend/app/routers/study.py#L201): `get_review(project_id: int, concept_id: int, user: dict = Depends(current_user)) -> ConceptReviewResponse`
- [create_review](../backend/app/routers/study.py#L212): `create_review(project_id: int, concept_id: int, payload: ConceptReviewRequest | None = None, user: dict = Depends(current_user)) -> ConceptReviewResponse`
- Class [MistakeStatusRequest](../backend/app/routers/study.py#L234), bases: `BaseModel`.
- [mistake_history](../backend/app/routers/study.py#L239): `mistake_history(project_id: int, source: Literal['all', 'flashcard', 'quiz', 'assessment'] = 'all', offset: int = Query(default=0, ge=0), limit: int = Query(default=20, ge=1, le=100), user: dict = Depends(current_user))`
- [mark_mistake](../backend/app/routers/study.py#L248): `mark_mistake(project_id: int, source: Literal['flashcard', 'quiz', 'assessment'], attempt_id: ItemId, question_id: ItemId, payload: MistakeStatusRequest, user: dict = Depends(current_user))`

</details>

<details>
<summary>backend/app/schemas/assessment.py</summary>

- Class [BlueprintSection](../backend/app/schemas/assessment.py#L15), bases: `BaseModel`.
- Class [Blueprint](../backend/app/schemas/assessment.py#L26), bases: `BaseModel`.
- Class [AssessmentCreateRequest](../backend/app/schemas/assessment.py#L32), bases: `BaseModel`.
- Class [TemplateParseResponse](../backend/app/schemas/assessment.py#L38), bases: `BaseModel`.
- Class [AttemptSummary](../backend/app/schemas/assessment.py#L44), bases: `BaseModel`.
- Class [AssessmentSummary](../backend/app/schemas/assessment.py#L54), bases: `BaseModel`.
- Class [QuestionPublic](../backend/app/schemas/assessment.py#L71), bases: `BaseModel`.
- Class [AssessmentDetail](../backend/app/schemas/assessment.py#L81), bases: `AssessmentSummary`.
- Class [AttemptAnswersRequest](../backend/app/schemas/assessment.py#L86), bases: `BaseModel`.
- Class [QuestionSource](../backend/app/schemas/assessment.py#L90), bases: `BaseModel`.
- Class [QuestionMarked](../backend/app/schemas/assessment.py#L97), bases: `QuestionPublic`.
- Class [AttemptResponse](../backend/app/schemas/assessment.py#L107), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/auth.py</summary>

- Class [LoginRequest](../backend/app/schemas/auth.py#L8), bases: `BaseModel`.
- Class [UserResponse](../backend/app/schemas/auth.py#L14), bases: `BaseModel`.
- Class [ProfileUpdateRequest](../backend/app/schemas/auth.py#L22), bases: `BaseModel`.
- [ProfileUpdateRequest.username_must_not_be_blank](../backend/app/schemas/auth.py#L29): `ProfileUpdateRequest.username_must_not_be_blank(cls, value: str) -> str`
- [ProfileUpdateRequest.phone_must_look_like_a_number](../backend/app/schemas/auth.py#L36): `ProfileUpdateRequest.phone_must_look_like_a_number(cls, value: str | None) -> str | None`
- [ProfileUpdateRequest.birthday_must_be_a_past_date](../backend/app/schemas/auth.py#L46): `ProfileUpdateRequest.birthday_must_be_a_past_date(cls, value: date | None) -> date | None`
- Class [RegisterRequest](../backend/app/schemas/auth.py#L56), bases: `BaseModel`.
- [RegisterRequest.password_must_be_strong](../backend/app/schemas/auth.py#L62): `RegisterRequest.password_must_be_strong(cls, value: str) -> str`
- Class [EmailRequest](../backend/app/schemas/auth.py#L66), bases: `BaseModel`.
- Class [ResetPasswordRequest](../backend/app/schemas/auth.py#L70), bases: `BaseModel`.
- [ResetPasswordRequest.password_must_be_strong](../backend/app/schemas/auth.py#L77): `ResetPasswordRequest.password_must_be_strong(cls, value: str) -> str`
- Class [VerifyEmailRequest](../backend/app/schemas/auth.py#L81), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/chart.py</summary>

- Class [ChartRequest](../backend/app/schemas/chart.py#L10), bases: `BaseModel`.
- Class [ChartAxis](../backend/app/schemas/chart.py#L16), bases: `BaseModel`.
- Class [ChartSeries](../backend/app/schemas/chart.py#L21), bases: `BaseModel`.
- Class [ChartSource](../backend/app/schemas/chart.py#L26), bases: `BaseModel`.
- Class [ChartResponse](../backend/app/schemas/chart.py#L37), bases: `BaseModel`.
- Class [TableSummary](../backend/app/schemas/chart.py#L46), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/chat.py</summary>

- Class [ChatMessageItem](../backend/app/schemas/chat.py#L7), bases: `BaseModel`.
- Class [ChatRequest](../backend/app/schemas/chat.py#L12), bases: `BaseModel`.
- Class [KnowledgeExpansionRequest](../backend/app/schemas/chat.py#L19), bases: `BaseModel`.
- Class [KnowledgeExpansionResponse](../backend/app/schemas/chat.py#L24), bases: `BaseModel`.
- Class [ChatSourceItem](../backend/app/schemas/chat.py#L30), bases: `BaseModel`.
- Class [ChatRequirementRef](../backend/app/schemas/chat.py#L38), bases: `BaseModel`.
- Class [ChatResponse](../backend/app/schemas/chat.py#L46), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/chunking.py</summary>

- Class [ChunkItem](../backend/app/schemas/chunking.py#L5), bases: `BaseModel`.
- Class [ChunkRequest](../backend/app/schemas/chunking.py#L15), bases: `BaseModel`.
- Class [ChunkResponse](../backend/app/schemas/chunking.py#L23), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/collection.py</summary>

- Class [CollectionCreateRequest](../backend/app/schemas/collection.py#L5), bases: `BaseModel`.
- [CollectionCreateRequest.title_must_not_be_blank](../backend/app/schemas/collection.py#L10): `CollectionCreateRequest.title_must_not_be_blank(cls, value: str) -> str`
- Class [CollectionUpdateRequest](../backend/app/schemas/collection.py#L16), bases: `BaseModel`.
- [CollectionUpdateRequest.title_must_not_be_blank](../backend/app/schemas/collection.py#L21): `CollectionUpdateRequest.title_must_not_be_blank(cls, value: str | None) -> str | None`
- Class [CollectionProjectRequest](../backend/app/schemas/collection.py#L29), bases: `BaseModel`.
- Class [CollectionResponse](../backend/app/schemas/collection.py#L33), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/concept.py</summary>

- Class [ConceptResponse](../backend/app/schemas/concept.py#L6), bases: `BaseModel`.
- Class [ConceptTopicResponse](../backend/app/schemas/concept.py#L20), bases: `BaseModel`.
- Class [ConceptTreeResponse](../backend/app/schemas/concept.py#L28), bases: `BaseModel`.
- Class [ConceptChunkResponse](../backend/app/schemas/concept.py#L33), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/document.py</summary>

- Class [DocumentResponse](../backend/app/schemas/document.py#L6), bases: `BaseModel`.
- Class [DocumentChunkResponse](../backend/app/schemas/document.py#L25), bases: `BaseModel`.
- Class [DocumentUploadResponse](../backend/app/schemas/document.py#L42), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/preprocessing.py</summary>

- Class [PreprocessorToolResponse](../backend/app/schemas/preprocessing.py#L4), bases: `BaseModel`.
- Class [PreprocessorFileTypeResponse](../backend/app/schemas/preprocessing.py#L12), bases: `BaseModel`.
- Class [PreprocessorSettingsResponse](../backend/app/schemas/preprocessing.py#L21), bases: `BaseModel`.
- Class [PreprocessorChoiceRequest](../backend/app/schemas/preprocessing.py#L25), bases: `BaseModel`.
- Class [PreprocessorChoiceResponse](../backend/app/schemas/preprocessing.py#L29), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/project.py</summary>

- Class [ProjectCreateRequest](../backend/app/schemas/project.py#L8), bases: `BaseModel`.
- [ProjectCreateRequest.title_must_not_be_blank](../backend/app/schemas/project.py#L14): `ProjectCreateRequest.title_must_not_be_blank(cls, value: str) -> str`
- Class [ProjectUpdateRequest](../backend/app/schemas/project.py#L20), bases: `BaseModel`.
- [ProjectUpdateRequest.title_must_not_be_blank](../backend/app/schemas/project.py#L28): `ProjectUpdateRequest.title_must_not_be_blank(cls, value: str | None) -> str | None`
- Class [ProjectResponse](../backend/app/schemas/project.py#L36), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/requirement.py</summary>

- Class [WordingIssue](../backend/app/schemas/requirement.py#L15), bases: `BaseModel`.
- Class [RequirementResponse](../backend/app/schemas/requirement.py#L22), bases: `BaseModel`.
- Class [RequirementDocumentStatus](../backend/app/schemas/requirement.py#L42), bases: `BaseModel`.
- Class [RequirementListResponse](../backend/app/schemas/requirement.py#L52), bases: `BaseModel`.
- Class [AnalyseRequest](../backend/app/schemas/requirement.py#L57), bases: `BaseModel`.
- [AnalyseRequest.ids](../backend/app/schemas/requirement.py#L60): `AnalyseRequest.ids(self) -> Optional[list[int]]`
- Class [RequirementLinkResponse](../backend/app/schemas/requirement.py#L72), bases: `BaseModel`.
- Class [LinkResolveRequest](../backend/app/schemas/requirement.py#L87), bases: `BaseModel`.
- Class [RequirementLinksResponse](../backend/app/schemas/requirement.py#L92), bases: `BaseModel`.
- Class [LinkAnalyseRequest](../backend/app/schemas/requirement.py#L99), bases: `BaseModel`.
- Class [RequirementAskRequest](../backend/app/schemas/requirement.py#L103), bases: `BaseModel`.
- Class [RequirementRefResponse](../backend/app/schemas/requirement.py#L108), bases: `BaseModel`.
- Class [RequirementAnswerResponse](../backend/app/schemas/requirement.py#L116), bases: `BaseModel`.
- Class [RequirementNoteRequest](../backend/app/schemas/requirement.py#L125), bases: `BaseModel`.
- Class [RequirementNoteResponse](../backend/app/schemas/requirement.py#L132), bases: `BaseModel`.
- Class [RequirementChunkResponse](../backend/app/schemas/requirement.py#L139), bases: `BaseModel`.
- Class [RuleRef](../backend/app/schemas/requirement.py#L157), bases: `BaseModel`.
- Class [RequirementRuleLink](../backend/app/schemas/requirement.py#L165), bases: `BaseModel`.
- Class [RequirementRuleResponse](../backend/app/schemas/requirement.py#L176), bases: `BaseModel`.
- Class [RuleFrLink](../backend/app/schemas/requirement.py#L193), bases: `BaseModel`.
- Class [RuleConflict](../backend/app/schemas/requirement.py#L203), bases: `BaseModel`.
- Class [RequirementRulesResponse](../backend/app/schemas/requirement.py#L215), bases: `BaseModel`.
- Class [RuleFrsResponse](../backend/app/schemas/requirement.py#L227), bases: `BaseModel`.
- Class [RuleAnalyseRequest](../backend/app/schemas/requirement.py#L232), bases: `BaseModel`.
- Class [RuleMatchStatus](../backend/app/schemas/requirement.py#L236), bases: `BaseModel`.
- Class [RuleResolveRequest](../backend/app/schemas/requirement.py#L242), bases: `BaseModel`.
- Class [RuleOverrideRequest](../backend/app/schemas/requirement.py#L247), bases: `BaseModel`.
- Class [FrResponse](../backend/app/schemas/requirement.py#L255), bases: `BaseModel`.
- Class [FrCounts](../backend/app/schemas/requirement.py#L280), bases: `BaseModel`.
- Class [FrListResponse](../backend/app/schemas/requirement.py#L286), bases: `BaseModel`.
- Class [FrUpdateRequest](../backend/app/schemas/requirement.py#L294), bases: `BaseModel`.
- Class [FrConfirmRequest](../backend/app/schemas/requirement.py#L302), bases: `BaseModel`.
- Class [FrConfirmResponse](../backend/app/schemas/requirement.py#L306), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/retrieval.py</summary>

- Class [RetrievalQueryRequest](../backend/app/schemas/retrieval.py#L5), bases: `BaseModel`.
- Class [RetrievedChunk](../backend/app/schemas/retrieval.py#L14), bases: `BaseModel`.
- Class [RetrievalResponse](../backend/app/schemas/retrieval.py#L34), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/retrieval_grading.py</summary>

- Class [PassageGrade](../backend/app/schemas/retrieval_grading.py#L6), bases: `BaseModel`.
- Class [GradingReply](../backend/app/schemas/retrieval_grading.py#L13), bases: `BaseModel`.
- Class [RetrievalGrade](../backend/app/schemas/retrieval_grading.py#L22), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/settings.py</summary>

- Class [SettingsResponse](../backend/app/schemas/settings.py#L5), bases: `BaseModel`.
- Class [SettingsUpdateRequest](../backend/app/schemas/settings.py#L20), bases: `BaseModel`.
- [SettingsUpdateRequest.validate_url](../backend/app/schemas/settings.py#L33): `SettingsUpdateRequest.validate_url(cls, v: str) -> str`
- [SettingsUpdateRequest.validate_model_name](../backend/app/schemas/settings.py#L41): `SettingsUpdateRequest.validate_model_name(cls, v: str) -> str`
- Class [TestEmbeddingRequest](../backend/app/schemas/settings.py#L48), bases: `BaseModel`.
- Class [TestChatRequest](../backend/app/schemas/settings.py#L57), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/study.py</summary>

- Class [StudyGenerateRequest](../backend/app/schemas/study.py#L13), bases: `BaseModel`.
- Class [StudySource](../backend/app/schemas/study.py#L19), bases: `BaseModel`.
- Class [StudyItemStats](../backend/app/schemas/study.py#L27), bases: `BaseModel`.
- Class [StudyItemResponse](../backend/app/schemas/study.py#L34), bases: `BaseModel`.
- Class [StudyGenerateResponse](../backend/app/schemas/study.py#L51), bases: `BaseModel`.
- Class [ConceptReviewRequest](../backend/app/schemas/study.py#L57), bases: `BaseModel`.
- Class [ConceptReviewResponse](../backend/app/schemas/study.py#L61), bases: `BaseModel`.
- Class [StudyItemUpdateRequest](../backend/app/schemas/study.py#L69), bases: `BaseModel`.
- Class [StudyAttemptRequest](../backend/app/schemas/study.py#L74), bases: `BaseModel`.
- Class [StudyAttemptResponse](../backend/app/schemas/study.py#L79), bases: `BaseModel`.
- Class [ConceptProgressResponse](../backend/app/schemas/study.py#L86), bases: `BaseModel`.
- Class [StudyReviewedRequest](../backend/app/schemas/study.py#L98), bases: `BaseModel`.

</details>

<details>
<summary>backend/app/schemas/verification.py</summary>

- Class [EvidenceRef](../backend/app/schemas/verification.py#L7), bases: `BaseModel`.
- Class [VerifiedClaim](../backend/app/schemas/verification.py#L14), bases: `BaseModel`.
- Class [VerificationDecision](../backend/app/schemas/verification.py#L25), bases: `BaseModel`.
- Class [VerificationRound](../backend/app/schemas/verification.py#L38), bases: `BaseModel`.
- Class [VerificationAction](../backend/app/schemas/verification.py#L46), bases: `BaseModel`.
- Class [VerificationReport](../backend/app/schemas/verification.py#L53), bases: `VerificationDecision`.

</details>

<details>
<summary>backend/app/services/academic/assessment_service.py</summary>

- Class [McqItem](../backend/app/services/academic/assessment_service.py#L97), bases: `BaseModel`.
- Class [TrueFalseItem](../backend/app/services/academic/assessment_service.py#L106), bases: `BaseModel`.
- Class [ShortItem](../backend/app/services/academic/assessment_service.py#L114), bases: `BaseModel`.
- Class [RubricLine](../backend/app/services/academic/assessment_service.py#L122), bases: `BaseModel`.
- Class [LongItem](../backend/app/services/academic/assessment_service.py#L127), bases: `BaseModel`.
- Class [McqReply](../backend/app/services/academic/assessment_service.py#L135), bases: `BaseModel`.
- Class [TrueFalseReply](../backend/app/services/academic/assessment_service.py#L139), bases: `BaseModel`.
- Class [ShortReply](../backend/app/services/academic/assessment_service.py#L143), bases: `BaseModel`.
- Class [LongReply](../backend/app/services/academic/assessment_service.py#L147), bases: `BaseModel`.
- Class [TemplateSection](../backend/app/services/academic/assessment_service.py#L151), bases: `BaseModel`.
- Class [TemplateReply](../backend/app/services/academic/assessment_service.py#L161), bases: `BaseModel`.
- Class [MarkItem](../backend/app/services/academic/assessment_service.py#L168), bases: `BaseModel`.
- Class [MarkReply](../backend/app/services/academic/assessment_service.py#L174), bases: `BaseModel`.
- Class [AssessmentGenerationError](../backend/app/services/academic/assessment_service.py#L181), bases: `RuntimeError`.
- [noun](../backend/app/services/academic/assessment_service.py#L185): `noun(kind: str, count: int) -> str`
- [build_generation_prompt](../backend/app/services/academic/assessment_service.py#L190): `build_generation_prompt(section: dict, per_concept: int, briefs: list[ConceptBrief]) -> str`
- [_payload](../backend/app/services/academic/assessment_service.py#L219): `_payload(kind: str, item, section: dict) -> dict | None`
- [parse_generation](../backend/app/services/academic/assessment_service.py#L254): `parse_generation(kind: str, reply: str, briefs: dict[int, ConceptBrief], taken: set[str], section: dict) -> list[dict]`
- [build_verify_prompt](../backend/app/services/academic/assessment_service.py#L277): `build_verify_prompt(items: list[dict], briefs: dict[int, ConceptBrief]) -> str`
- [verify](../backend/app/services/academic/assessment_service.py#L308): `verify(items: list[dict], briefs: dict[int, ConceptBrief], user_settings: dict | None, complete, part: int, total: int) -> tuple[list[dict], int, bool]`
- [ordered_concepts](../backend/app/services/academic/assessment_service.py#L336): `ordered_concepts(project_id: int, user_id: int) -> list[dict]`
- [plan_section](../backend/app/services/academic/assessment_service.py#L342): `plan_section(section: dict, pool: list[dict], offset: int) -> tuple[dict[int, int], int]`
- [generate_assessment](../backend/app/services/academic/assessment_service.py#L356): `generate_assessment(assessment_id: int, project_id: int, user_id: int, blueprint: dict, user_settings: dict | None, complete = None) -> None`
- [_generate](../backend/app/services/academic/assessment_service.py#L371): `_generate(project_id: int, user_id: int, blueprint: dict, user_settings: dict | None, complete) -> tuple[list[dict], int, bool]`
- [clamp_blueprint](../backend/app/services/academic/assessment_service.py#L431): `clamp_blueprint(reply: TemplateReply) -> tuple[dict, list[str]]`
- [parse_template_reply](../backend/app/services/academic/assessment_service.py#L457): `parse_template_reply(reply: str) -> TemplateReply`
- [parse_template](../backend/app/services/academic/assessment_service.py#L464): `parse_template(markdown: str, filename: str, user_settings: dict | None, complete = None) -> tuple[dict, list[str]]`
- [public_payload](../backend/app/services/academic/assessment_service.py#L489): `public_payload(kind: str, payload: dict) -> dict`
- [objective_mark](../backend/app/services/academic/assessment_service.py#L497): `objective_mark(question: dict, answer: str) -> dict`
- [build_mark_prompt](../backend/app/services/academic/assessment_service.py#L506): `build_mark_prompt(questions: list[dict], answers: list[str], passages: dict[int, dict]) -> str`
- [parse_marks](../backend/app/services/academic/assessment_service.py#L527): `parse_marks(reply: str, count: int) -> dict[int, tuple[float, str]]`
- [mark_written](../backend/app/services/academic/assessment_service.py#L539): `mark_written(questions: list[dict], answers: dict[str, str], passages: dict[int, dict], user_settings: dict | None, complete = None) -> tuple[dict[int, dict], str]`
- [is_late](../backend/app/services/academic/assessment_service.py#L581): `is_late(deadline, submitted) -> bool`

</details>

<details>
<summary>backend/app/services/academic/concept_service.py</summary>

- Class [ConceptExtractionError](../backend/app/services/academic/concept_service.py#L36), bases: `JsonReplyError`.
- Class [ConceptItem](../backend/app/services/academic/concept_service.py#L40), bases: `BaseModel`.
- Class [ConceptReply](../backend/app/services/academic/concept_service.py#L46), bases: `BaseModel`.
- Class [ExtractedConcept](../backend/app/services/academic/concept_service.py#L51), bases: `object`.
- [ExtractedConcept.key](../backend/app/services/academic/concept_service.py#L57): `ExtractedConcept.key(self) -> str`
- [name_key](../backend/app/services/academic/concept_service.py#L61): `name_key(name: str) -> str`
- [batch_chunks](../backend/app/services/academic/concept_service.py#L65): `batch_chunks(texts: list[str], budget: int | None = None) -> list[list[int]]`
- [build_prompt](../backend/app/services/academic/concept_service.py#L81): `build_prompt(texts: list[str], indices: list[int]) -> str`
- [parse_reply](../backend/app/services/academic/concept_service.py#L86): `parse_reply(reply: str, allowed: set[int]) -> list[ExtractedConcept]`
- [extract_concepts](../backend/app/services/academic/concept_service.py#L113): `extract_concepts(texts: list[str], user_settings: dict | None, complete = None) -> list[ExtractedConcept]`
- [embed_concepts](../backend/app/services/academic/concept_service.py#L146): `embed_concepts(concepts: list[ExtractedConcept], user_settings: dict | None) -> list[list[float] | None]`

</details>

<details>
<summary>backend/app/services/academic/concept_tree_service.py</summary>

- Class [ConceptTreeError](../backend/app/services/academic/concept_tree_service.py#L25), bases: `JsonReplyError`.
- Class [TreeNodeItem](../backend/app/services/academic/concept_tree_service.py#L29), bases: `BaseModel`.
- Class [TopicItem](../backend/app/services/academic/concept_tree_service.py#L34), bases: `BaseModel`.
- Class [TreeReply](../backend/app/services/academic/concept_tree_service.py#L39), bases: `BaseModel`.
- Class [TopicPlan](../backend/app/services/academic/concept_tree_service.py#L44), bases: `object`.
- [build_prompt](../backend/app/services/academic/concept_tree_service.py#L49): `build_prompt(concepts: list[dict]) -> str`
- [parse_reply](../backend/app/services/academic/concept_tree_service.py#L59): `parse_reply(reply: str, known: set[int]) -> list[TopicPlan]`
- [_place](../backend/app/services/academic/concept_tree_service.py#L82): `_place(node: TreeNodeItem, parent_id: int | None, depth: int, known: set[int], placed: set[int], plan: TopicPlan) -> None`
- [_number](../backend/app/services/academic/concept_tree_service.py#L94): `_number(placements: list[dict]) -> None`
- [organise_concepts](../backend/app/services/academic/concept_tree_service.py#L101): `organise_concepts(project_id: int, user_id: int, user_settings: dict | None, complete = None) -> dict`

</details>

<details>
<summary>backend/app/services/academic/mistake_service.py</summary>

- [list_mistakes](../backend/app/services/academic/mistake_service.py#L37): `list_mistakes(project_id, user_id, source = 'all', offset = 0, limit = 20, attempt_id = None, question_id = None)`
- [update_status](../backend/app/services/academic/mistake_service.py#L43): `update_status(project_id, user_id, source, attempt_id, question_id, status)`

</details>

<details>
<summary>backend/app/services/academic/review_service.py</summary>

- Class [ReviewError](../backend/app/services/academic/review_service.py#L25), bases: `RuntimeError`.
- [build_prompt](../backend/app/services/academic/review_service.py#L29): `build_prompt(concept: dict, passages: list[dict], wrong: list[dict]) -> str`
- [explain_mistakes](../backend/app/services/academic/review_service.py#L54): `explain_mistakes(project_id: int, user_id: int, concept_id: int, user_settings: dict | None, force: bool = False, complete = None) -> dict`

</details>

<details>
<summary>backend/app/services/academic/study_service.py</summary>

- Class [StudyGenerationError](../backend/app/services/academic/study_service.py#L71), bases: `RuntimeError`.
- Class [UnknownConceptError](../backend/app/services/academic/study_service.py#L75), bases: `LookupError`.
- Class [FlashcardItem](../backend/app/services/academic/study_service.py#L79), bases: `BaseModel`.
- Class [QuizItem](../backend/app/services/academic/study_service.py#L86), bases: `BaseModel`.
- Class [FlashcardReply](../backend/app/services/academic/study_service.py#L95), bases: `BaseModel`.
- Class [QuizReply](../backend/app/services/academic/study_service.py#L99), bases: `BaseModel`.
- Class [VerdictItem](../backend/app/services/academic/study_service.py#L103), bases: `BaseModel`.
- Class [VerifyReply](../backend/app/services/academic/study_service.py#L109), bases: `BaseModel`.
- Class [ConceptBrief](../backend/app/services/academic/study_service.py#L114), bases: `object`.
- [ConceptBrief.size](../backend/app/services/academic/study_service.py#L122): `ConceptBrief.size(self) -> int`
- Class [Generated](../backend/app/services/academic/study_service.py#L127), bases: `object`.
- Class [Prepared](../backend/app/services/academic/study_service.py#L134), bases: `object`.
- [verification_enabled](../backend/app/services/academic/study_service.py#L142): `verification_enabled() -> bool`
- [mastery_score](../backend/app/services/academic/study_service.py#L146): `mastery_score(results: list[bool]) -> float | None`
- [study_rank](../backend/app/services/academic/study_service.py#L151): `study_rank(row: dict, kind: str) -> tuple`
- [choose_concepts](../backend/app/services/academic/study_service.py#L165): `choose_concepts(project_id: int, user_id: int, kind: str, count: int) -> list[int]`
- [text_key](../backend/app/services/academic/study_service.py#L170): `text_key(text: str) -> str`
- [clean](../backend/app/services/academic/study_service.py#L174): `clean(text: str, limit: int) -> str`
- [noun](../backend/app/services/academic/study_service.py#L178): `noun(kind: str, count: int) -> str`
- [batch_briefs](../backend/app/services/academic/study_service.py#L183): `batch_briefs(briefs: list[ConceptBrief], budget: int | None = None) -> list[list[ConceptBrief]]`
- [build_prompt](../backend/app/services/academic/study_service.py#L199): `build_prompt(kind: str, per_concept: int, briefs: list[ConceptBrief]) -> str`
- [parse_reply](../backend/app/services/academic/study_service.py#L217): `parse_reply(kind: str, reply: str, briefs: dict[int, ConceptBrief], taken: dict[int, set[str]]) -> list[dict]`
- [_payload](../backend/app/services/academic/study_service.py#L242): `_payload(kind: str, item) -> dict | None`
- [build_verify_prompt](../backend/app/services/academic/study_service.py#L266): `build_verify_prompt(kind: str, items: list[dict], briefs: dict[int, ConceptBrief]) -> str`
- [parse_verdicts](../backend/app/services/academic/study_service.py#L290): `parse_verdicts(reply: str, count: int) -> dict[int, tuple[bool, str]]`
- [verify_items](../backend/app/services/academic/study_service.py#L302): `verify_items(kind: str, items: list[dict], briefs: dict[int, ConceptBrief], user_settings: dict | None, complete, part: int, total: int) -> tuple[list[dict], int, bool]`
- [prepare_study_items](../backend/app/services/academic/study_service.py#L335): `prepare_study_items(project_id: int, user_id: int, kind: str, concept_ids: list[int] | None, count: int, user_settings: dict | None, complete = None) -> Prepared`
- [recover_study_concepts](../backend/app/services/academic/study_service.py#L446): `recover_study_concepts(project_id, user_id, user_settings)`
- [generate_study_items](../backend/app/services/academic/study_service.py#L470): `generate_study_items(project_id, user_id, kind, concept_ids, count, user_settings, complete = None) -> Generated`
- [public_payload](../backend/app/services/academic/study_service.py#L478): `public_payload(kind: str, payload: dict) -> dict`
- [grade](../backend/app/services/academic/study_service.py#L484): `grade(kind: str, payload: dict, selected: int | None, rating: str | None) -> tuple[bool, dict]`

</details>

<details>
<summary>backend/app/services/agent_progress.py</summary>

- [progress_step](../backend/app/services/agent_progress.py#L17): `progress_step(step_id, stage, tool = None, request = None)`
- [preview](../backend/app/services/agent_progress.py#L38): `preview(value)`
- [progress_response](../backend/app/services/agent_progress.py#L66): `progress_response(operation, timeout)`

</details>

<details>
<summary>backend/app/services/analysis_service.py</summary>

- [analysis_kind](../backend/app/services/analysis_service.py#L36): `analysis_kind(expert: str | None) -> str | None`
- [analyse_document](../backend/app/services/analysis_service.py#L40): `analyse_document(kind: str, document_id: int, project_id: int, chunk_ids: list[int], chunk_texts: list[str], user_settings: dict | None, category: str = 'requirements') -> int`
- [organise_when_idle](../backend/app/services/analysis_service.py#L92): `organise_when_idle(project_id: int, user_id: int) -> None`
- [run_link_analysis](../backend/app/services/analysis_service.py#L101): `run_link_analysis(project_id: int, user_id: int, force: bool = False) -> None`
- [link_when_idle](../backend/app/services/analysis_service.py#L117): `link_when_idle(project_id: int, user_id: int) -> None`
- [run_rule_matching](../backend/app/services/analysis_service.py#L123): `run_rule_matching(project_id: int, user_id: int, force: bool = False) -> None`
- [match_when_idle](../backend/app/services/analysis_service.py#L155): `match_when_idle(project_id: int, user_id: int) -> None`
- [after_analysis](../backend/app/services/analysis_service.py#L161): `after_analysis(project_id: int, user_id: int) -> None`
- Class [PostAnalysisState](../backend/app/services/analysis_service.py#L173), bases: `TypedDict`.
- [_organise_node](../backend/app/services/analysis_service.py#L178): `_organise_node(state: PostAnalysisState) -> dict`
- [_link_node](../backend/app/services/analysis_service.py#L183): `_link_node(state: PostAnalysisState) -> dict`
- [_match_node](../backend/app/services/analysis_service.py#L188): `_match_node(state: PostAnalysisState) -> dict`
- [_build_post_analysis_graph](../backend/app/services/analysis_service.py#L193): `_build_post_analysis_graph()`
- [reanalyse_documents](../backend/app/services/analysis_service.py#L208): `reanalyse_documents(project_id: int, user_id: int, document_ids: list[int]) -> None`

</details>

<details>
<summary>backend/app/services/documents/document_chat_service.py</summary>

- [_response](../backend/app/services/documents/document_chat_service.py#L27): `_response(answer: str, settings: dict, sources = None, answer_path = None) -> ChatResponse`
- [parse_route](../backend/app/services/documents/document_chat_service.py#L33): `parse_route(text: str) -> dict`
- [_authorized_documents](../backend/app/services/documents/document_chat_service.py#L53): `_authorized_documents(ids: list[int], project_id: int, user_id: int) -> None`
- [_execute_project_chat](../backend/app/services/documents/document_chat_service.py#L62): `_execute_project_chat(project_id: int, user_id: int, query: str, history = None, top_k: int = 4, mode: str = 'hybrid') -> ChatResponse`
- [execute_project_chat](../backend/app/services/documents/document_chat_service.py#L171): `execute_project_chat(project_id: int, user_id: int, query: str, history = None, top_k: int = 4, mode: str = 'hybrid') -> ChatResponse`

</details>

<details>
<summary>backend/app/services/documents/document_structure_service.py</summary>

- Class [SourceRange](../backend/app/services/documents/document_structure_service.py#L7), bases: `object`.
- [structure_boundaries](../backend/app/services/documents/document_structure_service.py#L12): `structure_boundaries(markdown)`
- [group_markdown](../backend/app/services/documents/document_structure_service.py#L32): `group_markdown(markdown, fits, max_groups)`

</details>

<details>
<summary>backend/app/services/documents/fulltext_service.py</summary>

- [content_hash](../backend/app/services/documents/fulltext_service.py#L17): `content_hash(markdown: str) -> str`
- [_matches_source_slice](../backend/app/services/documents/fulltext_service.py#L21): `_matches_source_slice(markdown: str, start: int, end: int, content: str) -> bool`
- [save_fulltext](../backend/app/services/documents/fulltext_service.py#L45): `save_fulltext(document_id: int, result) -> str`
- [locate_chunks](../backend/app/services/documents/fulltext_service.py#L63): `locate_chunks(markdown: str, chunks) -> list[dict]`
- [save_ranges](../backend/app/services/documents/fulltext_service.py#L96): `save_ranges(document_id: int, version: str, ranges: list[dict]) -> None`
- [get_fulltext](../backend/app/services/documents/fulltext_service.py#L107): `get_fulltext(document_id: int, project_id: int, user_id: int) -> dict | None`
- [validate_fulltext](../backend/app/services/documents/fulltext_service.py#L119): `validate_fulltext(record: dict, chunks: list[dict]) -> None`

</details>

<details>
<summary>backend/app/services/documents/hierarchical_document_service.py</summary>

- Class [Node](../backend/app/services/documents/hierarchical_document_service.py#L13), bases: `object`.
- Class [Plan](../backend/app/services/documents/hierarchical_document_service.py#L21), bases: `object`.
- [messages](../backend/app/services/documents/hierarchical_document_service.py#L29): `messages(stage, query, history, filename, content)`
- [pack_nodes](../backend/app/services/documents/hierarchical_document_service.py#L47): `pack_nodes(nodes, build, limits)`
- [plan_hierarchy](../backend/app/services/documents/hierarchical_document_service.py#L65): `plan_hierarchy(markdown, query, history, filename, limits, config)`
- [selected_readback](../backend/app/services/documents/hierarchical_document_service.py#L92): `selected_readback(markdown, query)`
- [checked_note](../backend/app/services/documents/hierarchical_document_service.py#L105): `checked_note(content, config)`
- [answer_hierarchy](../backend/app/services/documents/hierarchical_document_service.py#L113): `answer_hierarchy(record, query, history, settings, limits, validate)`

</details>

<details>
<summary>backend/app/services/documents/ingestion_service.py</summary>

- [fail_interrupted_documents](../backend/app/services/documents/ingestion_service.py#L32): `fail_interrupted_documents() -> None`
- [process_document_in_background](../backend/app/services/documents/ingestion_service.py#L38): `process_document_in_background(document_id: int, project_id: int, user_id: int, storage_key: str, filename: str, chunk_size: int = 512)`
- [process_document](../backend/app/services/documents/ingestion_service.py#L56): `process_document(document_id: int, project_id: int, user_id: int, storage_key: str, filename: str, chunk_size: int)`

</details>

<details>
<summary>backend/app/services/documents/storage_service.py</summary>

- Class [StorageUnavailableError](../backend/app/services/documents/storage_service.py#L26), bases: `Exception`.
- [_get_default_upload_dir](../backend/app/services/documents/storage_service.py#L30): `_get_default_upload_dir() -> Path`
- [_error_code](../backend/app/services/documents/storage_service.py#L41): `_error_code(error: ClientError) -> str`
- Class [StorageService](../backend/app/services/documents/storage_service.py#L45), bases: `object`.
- [StorageService.__init__](../backend/app/services/documents/storage_service.py#L46): `StorageService.__init__(self, backend: str = STORAGE_BACKEND, endpoint_url: str = S3_ENDPOINT_URL, bucket: str = S3_BUCKET_NAME, local_dir: Path | None = None)`
- [StorageService.upload_file](../backend/app/services/documents/storage_service.py#L63): `StorageService.upload_file(self, fileobj: BinaryIO, key: str, content_type: str = 'application/octet-stream') -> str`
- [StorageService.download_file](../backend/app/services/documents/storage_service.py#L75): `StorageService.download_file(self, key: str) -> bytes`
- [StorageService.delete_file](../backend/app/services/documents/storage_service.py#L88): `StorageService.delete_file(self, key: str) -> None`
- [StorageService.is_available](../backend/app/services/documents/storage_service.py#L96): `StorageService.is_available(self) -> bool`
- [StorageService._local_path](../backend/app/services/documents/storage_service.py#L105): `StorageService._local_path(self, key: str) -> Path | None`
- [StorageService._call](../backend/app/services/documents/storage_service.py#L110): `StorageService._call(self, operation: str, **params)`
- [StorageService._connect](../backend/app/services/documents/storage_service.py#L120): `StorageService._connect(self)`
- [StorageService._ensure_bucket](../backend/app/services/documents/storage_service.py#L145): `StorageService._ensure_bucket(self, client) -> None`
- [StorageService._mark_down](../backend/app/services/documents/storage_service.py#L153): `StorageService._mark_down(self, error: Exception) -> None`
- [StorageService._unreachable_message](../backend/app/services/documents/storage_service.py#L163): `StorageService._unreachable_message(self) -> str`

</details>

<details>
<summary>backend/app/services/documents/summary_service.py</summary>

- [chunk_summary_budget](../backend/app/services/documents/summary_service.py#L20): `chunk_summary_budget(chunk: str) -> int`
- [limit_chunk_summary](../backend/app/services/documents/summary_service.py#L26): `limit_chunk_summary(summary: str, budget: int) -> str`
- [_extractive_summary](../backend/app/services/documents/summary_service.py#L45): `_extractive_summary(content: str, filename: str = '') -> str`
- [check_llm_configured](../backend/app/services/documents/summary_service.py#L76): `check_llm_configured(user_settings: Optional[dict]) -> tuple[bool, str]`
- [_parse_json_dict](../backend/app/services/documents/summary_service.py#L111): `_parse_json_dict(raw: str) -> dict`
- [_call_llm_for_chunk_json](../backend/app/services/documents/summary_service.py#L140): `_call_llm_for_chunk_json(system_prompt: str, user_prompt: str, provider: str, base_url: str, model: str, api_key: str, user_settings: dict) -> dict[str, str]`
- [generate_chunk_summaries](../backend/app/services/documents/summary_service.py#L212): `generate_chunk_summaries(content: str, chunks: list[str], filename: str = '', user_settings: Optional[dict] = None, batch_size: int = 8) -> list[str]`

</details>

<details>
<summary>backend/app/services/knowledge_expansion_service.py</summary>

- [generate_knowledge_expansion](../backend/app/services/knowledge_expansion_service.py#L25): `generate_knowledge_expansion(project_id, user_id, query, answer)`

</details>

<details>
<summary>backend/app/services/llm/bounded_llm_service.py</summary>

- [_sync_bounded_chat](../backend/app/services/llm/bounded_llm_service.py#L16): `_sync_bounded_chat(messages: list[dict], settings: dict, limits: ModelLimits) -> str`
- [bounded_chat](../backend/app/services/llm/bounded_llm_service.py#L35): `bounded_chat(messages: list[dict], settings: dict, limits: ModelLimits) -> str`

</details>

<details>
<summary>backend/app/services/llm/cancellable_chat_service.py</summary>

- [async_bounded_chat](../backend/app/services/llm/cancellable_chat_service.py#L22): `async_bounded_chat(messages, settings, limits, tools = None)`
- Class [RequestTransport](../backend/app/services/llm/cancellable_chat_service.py#L60), bases: `object`.
- [RequestTransport.__init__](../backend/app/services/llm/cancellable_chat_service.py#L61): `RequestTransport.__init__(self, loop)`
- [RequestTransport.run](../backend/app/services/llm/cancellable_chat_service.py#L69): `RequestTransport.run(self, messages, settings, limits, tools = None)`
- [RequestTransport.call](../backend/app/services/llm/cancellable_chat_service.py#L81): `RequestTransport.call(self, messages, settings, limits, tools = None)`
- [RequestTransport.run_json](../backend/app/services/llm/cancellable_chat_service.py#L87): `RequestTransport.run_json(self, endpoint, body, headers, timeout, context, max_reply_bytes, method)`
- [RequestTransport.call_json](../backend/app/services/llm/cancellable_chat_service.py#L99): `RequestTransport.call_json(self, endpoint, body, headers, timeout, *, context = None, max_reply_bytes = MAX_REPLY_BYTES, method = 'POST')`
- [RequestTransport._submit](../backend/app/services/llm/cancellable_chat_service.py#L103): `RequestTransport._submit(self, operation)`
- [RequestTransport.register_connection](../backend/app/services/llm/cancellable_chat_service.py#L117): `RequestTransport.register_connection(self, connection)`
- [RequestTransport.stop](../backend/app/services/llm/cancellable_chat_service.py#L124): `RequestTransport.stop(self)`
- [execute_cancellable](../backend/app/services/llm/cancellable_chat_service.py#L144): `execute_cancellable(operation, disconnected, timeout = 180)`

</details>

<details>
<summary>backend/app/services/llm/chat_protocol.py</summary>

- [request_parts](../backend/app/services/llm/chat_protocol.py#L6): `request_parts(messages, settings, limits)`
- [completion](../backend/app/services/llm/chat_protocol.py#L28): `completion(payload, provider)`

</details>

<details>
<summary>backend/app/services/llm/llm_json.py</summary>

- Class [JsonReplyError](../backend/app/services/llm/llm_json.py#L14), bases: `RuntimeError`.
- [json_object](../backend/app/services/llm/llm_json.py#L18): `json_object(reply: str) -> dict`
- [ask_json](../backend/app/services/llm/llm_json.py#L31): `ask_json(system: str, prompt: str, user_settings: dict | None, parse: Callable[[str], T], *, complete: Callable, timeout: float, part: int, total: int, what: str) -> T`

</details>

<details>
<summary>backend/app/services/llm/llm_service.py</summary>

- [_diagnostic_failure](../backend/app/services/llm/llm_service.py#L14): `_diagnostic_failure(exc, **extra)`
- [_validate_diagnostic_url](../backend/app/services/llm/llm_service.py#L20): `_validate_diagnostic_url(base)`
- [_invalid_response](../backend/app/services/llm/llm_service.py#L30): `_invalid_response()`
- [test_embedding_connection](../backend/app/services/llm/llm_service.py#L34): `test_embedding_connection(payload: TestEmbeddingRequest) -> dict`
- [test_chat_connection](../backend/app/services/llm/llm_service.py#L95): `test_chat_connection(payload: TestChatRequest) -> dict`
- [chat_complete](../backend/app/services/llm/llm_service.py#L130): `chat_complete(system: str, user: str, user_settings: dict | None, timeout: float = 180, *, context_tokens: int | None = None, max_output_tokens: int | None = None) -> str`

</details>

<details>
<summary>backend/app/services/llm/llm_trace.py</summary>

- [call_context](../backend/app/services/llm/llm_trace.py#L23): `call_context(label: str)`
- [name](../backend/app/services/llm/llm_trace.py#L32): `name(what: str | None = None) -> str`
- [name_or](../backend/app/services/llm/llm_trace.py#L36): `name_or(fallback: str) -> str`
- [log_request](../backend/app/services/llm/llm_trace.py#L41): `log_request(provider: str, model: str, prompt_chars: int, timeout: float, *, what: str | None = None) -> float`
- [log_reply](../backend/app/services/llm/llm_trace.py#L53): `log_reply(started: float, provider: str, model: str, reply_chars: int, *, what: str | None = None) -> None`
- [log_failure](../backend/app/services/llm/llm_trace.py#L64): `log_failure(started: float, provider: str, model: str, error: object, *, what: str | None = None) -> None`

</details>

<details>
<summary>backend/app/services/llm/model_errors.py</summary>

- Class [ModelServiceError](../backend/app/services/llm/model_errors.py#L4), bases: `RuntimeError`.
- [ModelServiceError.__init__](../backend/app/services/llm/model_errors.py#L5): `ModelServiceError.__init__(self, message, *, code = 'provider_error', status_code = None)`
- Class [ModelRequestCancelled](../backend/app/services/llm/model_errors.py#L11), bases: `RuntimeError`.

</details>

<details>
<summary>backend/app/services/llm/model_transport.py</summary>

- [decode_payload](../backend/app/services/llm/model_transport.py#L14): `decode_payload(data)`
- [http_error](../backend/app/services/llm/model_transport.py#L26): `http_error(status)`
- [async_request_json](../backend/app/services/llm/model_transport.py#L32): `async_request_json(endpoint, body, headers, timeout, *, method = 'POST', verify = True, max_reply_bytes = MAX_REPLY_BYTES)`
- [request_json](../backend/app/services/llm/model_transport.py#L51): `request_json(endpoint, body, headers, timeout, *, method = 'POST', context = None, deadline = None, max_reply_bytes = MAX_REPLY_BYTES)`
- [async_post_json](../backend/app/services/llm/model_transport.py#L94): `async_post_json(endpoint, body, headers, timeout, **kwargs)`
- [post_json](../backend/app/services/llm/model_transport.py#L98): `post_json(endpoint, body, headers, timeout, **kwargs)`
- [get_json](../backend/app/services/llm/model_transport.py#L102): `get_json(endpoint, headers, timeout, **kwargs)`

</details>

<details>
<summary>backend/app/services/llm/reranker_backend.py</summary>

- [_load](../backend/app/services/llm/reranker_backend.py#L10): `_load(model: str, cache: str)`
- [load_ranker](../backend/app/services/llm/reranker_backend.py#L20): `load_ranker(model: str, cache: str)`
- [score](../backend/app/services/llm/reranker_backend.py#L25): `score(ranker, query, passages)`

</details>

<details>
<summary>backend/app/services/preprocessing/base.py</summary>

- Class [PreprocessingError](../backend/app/services/preprocessing/base.py#L5), bases: `Exception`.
- Class [FileType](../backend/app/services/preprocessing/base.py#L10), bases: `object`.
- Class [ToolStatus](../backend/app/services/preprocessing/base.py#L18), bases: `object`.
- Class [PreprocessResult](../backend/app/services/preprocessing/base.py#L24), bases: `object`.
- Class [Preprocessor](../backend/app/services/preprocessing/base.py#L31), bases: `ABC`.
- [Preprocessor.status](../backend/app/services/preprocessing/base.py#L37): `Preprocessor.status(self, user_settings: dict | None) -> ToolStatus`
- [Preprocessor.convert](../backend/app/services/preprocessing/base.py#L41): `Preprocessor.convert(self, filename: str, data: bytes, user_settings: dict | None) -> PreprocessResult`
- [decode_text](../backend/app/services/preprocessing/base.py#L45): `decode_text(data: bytes) -> str`

</details>

<details>
<summary>backend/app/services/preprocessing/docling.py</summary>

- [service_url](../backend/app/services/preprocessing/docling.py#L26): `service_url() -> str`
- [timeout_seconds](../backend/app/services/preprocessing/docling.py#L30): `timeout_seconds() -> float`
- [_headers](../backend/app/services/preprocessing/docling.py#L37): `_headers(content_type: str | None = None) -> dict`
- [_multipart](../backend/app/services/preprocessing/docling.py#L47): `_multipart(fields: list[tuple[str, str]], filename: str, data: bytes, content_type: str) -> tuple[bytes, str]`
- [_state](../backend/app/services/preprocessing/docling.py#L65): `_state(payload: dict, key: str) -> str`
- [_error_detail](../backend/app/services/preprocessing/docling.py#L69): `_error_detail(payload: dict) -> str`
- Class [DoclingServePreprocessor](../backend/app/services/preprocessing/docling.py#L79), bases: `Preprocessor`.
- [DoclingServePreprocessor.status](../backend/app/services/preprocessing/docling.py#L88): `DoclingServePreprocessor.status(self, user_settings: dict | None) -> ToolStatus`
- [DoclingServePreprocessor.convert](../backend/app/services/preprocessing/docling.py#L98): `DoclingServePreprocessor.convert(self, filename: str, data: bytes, user_settings: dict | None) -> PreprocessResult`
- [DoclingServePreprocessor._wait_for](../backend/app/services/preprocessing/docling.py#L120): `DoclingServePreprocessor._wait_for(self, task_id: str) -> dict`
- [DoclingServePreprocessor._to_result](../backend/app/services/preprocessing/docling.py#L134): `DoclingServePreprocessor._to_result(self, status: dict, payload: dict) -> PreprocessResult`
- [DoclingServePreprocessor._request](../backend/app/services/preprocessing/docling.py#L149): `DoclingServePreprocessor._request(self, method: str, path: str, body: bytes | None = None, content_type: str | None = None, timeout: float = 30) -> dict`

</details>

<details>
<summary>backend/app/services/preprocessing/legacy_office.py</summary>

- [soffice_path](../backend/app/services/preprocessing/legacy_office.py#L23): `soffice_path() -> str | None`
- [upgrade_legacy_office](../backend/app/services/preprocessing/legacy_office.py#L34): `upgrade_legacy_office(filename: str, data: bytes) -> tuple[str, bytes]`
- [_stop](../backend/app/services/preprocessing/legacy_office.py#L97): `_stop(process: subprocess.Popen) -> None`

</details>

<details>
<summary>backend/app/services/preprocessing/llm_markdown.py</summary>

- Class [Block](../backend/app/services/preprocessing/llm_markdown.py#L37), bases: `object`.
- [Block.is_heading](../backend/app/services/preprocessing/llm_markdown.py#L42): `Block.is_heading(self) -> bool`
- [split_blocks](../backend/app/services/preprocessing/llm_markdown.py#L46): `split_blocks(text: str) -> list[Block]`
- [group_sections](../backend/app/services/preprocessing/llm_markdown.py#L86): `group_sections(blocks: list[Block], max_chars: int = SECTION_CHARS) -> list[list[Block]]`
- [content_tokens](../backend/app/services/preprocessing/llm_markdown.py#L104): `content_tokens(text: str) -> Counter`
- [preserves_content](../backend/app/services/preprocessing/llm_markdown.py#L114): `preserves_content(original: str, rewritten: str) -> bool`
- [unwrap_reply](../backend/app/services/preprocessing/llm_markdown.py#L123): `unwrap_reply(reply: str) -> str`
- Class [LlmMarkdownPreprocessor](../backend/app/services/preprocessing/llm_markdown.py#L128), bases: `Preprocessor`.
- [LlmMarkdownPreprocessor.status](../backend/app/services/preprocessing/llm_markdown.py#L137): `LlmMarkdownPreprocessor.status(self, user_settings: dict | None) -> ToolStatus`
- [LlmMarkdownPreprocessor.convert](../backend/app/services/preprocessing/llm_markdown.py#L141): `LlmMarkdownPreprocessor.convert(self, filename: str, data: bytes, user_settings: dict | None) -> PreprocessResult`
- [LlmMarkdownPreprocessor._normalize_section](../backend/app/services/preprocessing/llm_markdown.py#L162): `LlmMarkdownPreprocessor._normalize_section(self, section: list[Block], user_settings: dict | None) -> str | None`

</details>

<details>
<summary>backend/app/services/preprocessing/original_markdown.py</summary>

- Class [OriginalMarkdownPreprocessor](../backend/app/services/preprocessing/original_markdown.py#L4), bases: `Preprocessor`.
- [OriginalMarkdownPreprocessor.convert](../backend/app/services/preprocessing/original_markdown.py#L10): `OriginalMarkdownPreprocessor.convert(self, filename: str, data: bytes, user_settings: dict | None) -> PreprocessResult`

</details>

<details>
<summary>backend/app/services/preprocessing/registry.py</summary>

- [get_file_type](../backend/app/services/preprocessing/registry.py#L23): `get_file_type(file_type_id: str) -> FileType | None`
- [file_type_for](../backend/app/services/preprocessing/registry.py#L27): `file_type_for(filename: str) -> FileType | None`
- [get_tool](../backend/app/services/preprocessing/registry.py#L32): `get_tool(tool_id: str) -> Preprocessor | None`
- [tools_for](../backend/app/services/preprocessing/registry.py#L36): `tools_for(file_type: FileType) -> list[Preprocessor]`
- [resolve_tool](../backend/app/services/preprocessing/registry.py#L41): `resolve_tool(file_type: FileType, choices: dict[str, str]) -> Preprocessor`
- [unsupported_message](../backend/app/services/preprocessing/registry.py#L48): `unsupported_message(filename: str) -> str`

</details>

<details>
<summary>backend/app/services/preprocessing/service.py</summary>

- [run_preprocessing](../backend/app/services/preprocessing/service.py#L12): `run_preprocessing(filename: str, data: bytes, user_id: int, user_settings: dict | None) -> PreprocessResult`
- [_check](../backend/app/services/preprocessing/service.py#L24): `_check(tool: Preprocessor, user_settings: dict | None) -> ToolStatus`
- [preprocessor_catalog](../backend/app/services/preprocessing/service.py#L32): `preprocessor_catalog(user_id: int, user_settings: dict | None) -> list[dict]`

</details>

<details>
<summary>backend/app/services/rag/chunker/fenced_code.py</summary>

- Class [MarkdownFence](../backend/app/services/rag/chunker/fenced_code.py#L9), bases: `object`.
- [MarkdownFence.__init__](../backend/app/services/rag/chunker/fenced_code.py#L17): `MarkdownFence.__init__(self) -> None`
- [MarkdownFence.consume](../backend/app/services/rag/chunker/fenced_code.py#L21): `MarkdownFence.consume(self, line: str) -> tuple[bool, bool]`

</details>

<details>
<summary>backend/app/services/rag/chunker/header_tracker.py</summary>

- Class [HeaderTrackerHook](../backend/app/services/rag/chunker/header_tracker.py#L29), bases: `object`.
- [is_empty_table_header_row](../backend/app/services/rag/chunker/header_tracker.py#L44): `is_empty_table_header_row(header: str) -> bool`
- [extract_separator_line](../backend/app/services/rag/chunker/header_tracker.py#L52): `extract_separator_line(header: str) -> str`
- [split_ends_with_paragraph_break](../backend/app/services/rag/chunker/header_tracker.py#L59): `split_ends_with_paragraph_break(split: str) -> bool`
- [split_table_cells](../backend/app/services/rag/chunker/header_tracker.py#L64): `split_table_cells(line: str) -> list[str]`
- [table_row_column_count](../backend/app/services/rag/chunker/header_tracker.py#L81): `table_row_column_count(line: str) -> int`
- [first_table_row_column_count](../backend/app/services/rag/chunker/header_tracker.py#L93): `first_table_row_column_count(text: str) -> int`
- [header_table_column_count](../backend/app/services/rag/chunker/header_tracker.py#L101): `header_table_column_count(header: str) -> int`
- [header_column_mismatch](../backend/app/services/rag/chunker/header_tracker.py#L112): `header_column_mismatch(headers: str, next_unit: str) -> bool`
- [header_column_row](../backend/app/services/rag/chunker/header_tracker.py#L119): `header_column_row(header: str) -> str`
- [header_already_present](../backend/app/services/rag/chunker/header_tracker.py#L130): `header_already_present(headers: str, overlap_text: str, unit_text: str) -> bool`
- Class [HeaderTracker](../backend/app/services/rag/chunker/header_tracker.py#L140), bases: `object`.
- [HeaderTracker.__init__](../backend/app/services/rag/chunker/header_tracker.py#L143): `HeaderTracker.__init__(self, hooks: tuple[HeaderTrackerHook, ...] = DEFAULT_HEADER_HOOKS) -> None`
- [HeaderTracker._clear_table_header](../backend/app/services/rag/chunker/header_tracker.py#L151): `HeaderTracker._clear_table_header(self, *, allow_new_start: bool = False) -> None`
- [HeaderTracker._end_table_header_on_column_mismatch](../backend/app/services/rag/chunker/header_tracker.py#L157): `HeaderTracker._end_table_header_on_column_mismatch(self, split: str) -> None`
- [HeaderTracker.update](../backend/app/services/rag/chunker/header_tracker.py#L167): `HeaderTracker.update(self, split: str) -> None`
- [HeaderTracker.get_headers](../backend/app/services/rag/chunker/header_tracker.py#L217): `HeaderTracker.get_headers(self) -> str`

</details>

<details>
<summary>backend/app/services/rag/chunker/heading_hierarchy.py</summary>

- Class [HeadingHierarchy](../backend/app/services/rag/chunker/heading_hierarchy.py#L11), bases: `object`.
- [HeadingHierarchy.__init__](../backend/app/services/rag/chunker/heading_hierarchy.py#L20): `HeadingHierarchy.__init__(self) -> None`
- [HeadingHierarchy.copy](../backend/app/services/rag/chunker/heading_hierarchy.py#L24): `HeadingHierarchy.copy(self) -> HeadingHierarchy`
- [HeadingHierarchy.observe](../backend/app/services/rag/chunker/heading_hierarchy.py#L30): `HeadingHierarchy.observe(self, line: str) -> tuple[int, str]`
- [HeadingHierarchy.breadcrumb](../backend/app/services/rag/chunker/heading_hierarchy.py#L53): `HeadingHierarchy.breadcrumb(self) -> str`
- [HeadingHierarchy.breadcrumb_with_hashes](../backend/app/services/rag/chunker/heading_hierarchy.py#L60): `HeadingHierarchy.breadcrumb_with_hashes(self) -> str`
- [HeadingHierarchy.depth](../backend/app/services/rag/chunker/heading_hierarchy.py#L71): `HeadingHierarchy.depth(self) -> int`
- [HeadingHierarchy.reset](../backend/app/services/rag/chunker/heading_hierarchy.py#L74): `HeadingHierarchy.reset(self) -> None`

</details>

<details>
<summary>backend/app/services/rag/chunker/heading_splitter.py</summary>

- Class [HeadingBoundary](../backend/app/services/rag/chunker/heading_splitter.py#L18), bases: `object`.
- Class [SectionBreadcrumb](../backend/app/services/rag/chunker/heading_splitter.py#L24), bases: `object`.
- [common_heading_prefix](../backend/app/services/rag/chunker/heading_splitter.py#L29): `common_heading_prefix(a: str, b: str) -> str`
- [coalesce_tiny_chunks](../backend/app/services/rag/chunker/heading_splitter.py#L45): `coalesce_tiny_chunks(chunks: list[Chunk], chunk_size: int) -> list[Chunk]`
- [find_heading_boundaries](../backend/app/services/rag/chunker/heading_splitter.py#L94): `find_heading_boundaries(text: str, primary_level: int) -> list[HeadingBoundary]`
- [observe_sub_headings](../backend/app/services/rag/chunker/heading_splitter.py#L124): `observe_sub_headings(section_text: str, primary_level: int, hierarchy: HeadingHierarchy) -> None`
- [section_breadcrumbs](../backend/app/services/rag/chunker/heading_splitter.py#L139): `section_breadcrumbs(section_text: str, primary_level: int, seed: HeadingHierarchy) -> list[SectionBreadcrumb]`
- [breadcrumb_at_offset](../backend/app/services/rag/chunker/heading_splitter.py#L169): `breadcrumb_at_offset(breadcrumbs: list[SectionBreadcrumb], offset: int, fallback: str) -> str`
- [split_by_headings](../backend/app/services/rag/chunker/heading_splitter.py#L182): `split_by_headings(text: str, cfg: SplitterConfig, profile: DocProfile | None = None) -> list[Chunk]`

</details>

<details>
<summary>backend/app/services/rag/chunker/heuristic_splitter.py</summary>

- Class [Boundary](../backend/app/services/rag/chunker/heuristic_splitter.py#L33), bases: `object`.
- [_drop_bounds_inside_spans](../backend/app/services/rag/chunker/heuristic_splitter.py#L38): `_drop_bounds_inside_spans(bounds: list[Boundary], spans: list[Span]) -> list[Boundary]`
- [find_heuristic_boundaries](../backend/app/services/rag/chunker/heuristic_splitter.py#L55): `find_heuristic_boundaries(text: str, langs: list[str] | None = None) -> list[Boundary]`
- [apply_overlap_aligned](../backend/app/services/rag/chunker/heuristic_splitter.py#L118): `apply_overlap_aligned(text: str, cur_end: int, overlap: int, bounds: list[Boundary], prev_chunk_start: int = 0) -> int`
- [_append_chunk](../backend/app/services/rag/chunker/heuristic_splitter.py#L152): `_append_chunk(out: list[Chunk], text: str, start: int, end: int) -> None`
- [_append_oversize_block](../backend/app/services/rag/chunker/heuristic_splitter.py#L161): `_append_oversize_block(out: list[Chunk], text: str, start: int, end: int, cfg: SplitterConfig) -> None`
- [split_by_heuristics](../backend/app/services/rag/chunker/heuristic_splitter.py#L183): `split_by_heuristics(text: str, cfg: SplitterConfig, _profile: DocProfile | None = None) -> list[Chunk]`

</details>

<details>
<summary>backend/app/services/rag/chunker/patterns.py</summary>

- [sentence_separators](../backend/app/services/rag/chunker/patterns.py#L80): `sentence_separators(lang: str) -> list[str]`
- [chapter_patterns_for_langs](../backend/app/services/rag/chunker/patterns.py#L89): `chapter_patterns_for_langs(langs: list[str] | tuple[str, ...] | None) -> list[re.Pattern[str]]`

</details>

<details>
<summary>backend/app/services/rag/chunker/profiler.py</summary>

- Class [StrategyTier](../backend/app/services/rag/chunker/profiler.py#L35), bases: `StrEnum`.
- Class [DocProfile](../backend/app/services/rag/chunker/profiler.py#L47), bases: `object`.
- [DocProfile.heading_density](../backend/app/services/rag/chunker/profiler.py#L79): `DocProfile.heading_density(self) -> float`
- [DocProfile.dominant_heading_level](../backend/app/services/rag/chunker/profiler.py#L84): `DocProfile.dominant_heading_level(self) -> int`
- [DocProfile.heuristic_marker_total](../backend/app/services/rag/chunker/profiler.py#L96): `DocProfile.heuristic_marker_total(self) -> int`
- [_match_heading](../backend/app/services/rag/chunker/profiler.py#L109): `_match_heading(clean_line: str, counts: dict[int, int]) -> bool`
- [profile_document](../backend/app/services/rag/chunker/profiler.py#L120): `profile_document(text: str) -> DocProfile`
- [select_strategy](../backend/app/services/rag/chunker/profiler.py#L192): `select_strategy(profile: DocProfile | None) -> list[StrategyTier]`

</details>

<details>
<summary>backend/app/services/rag/chunker/splitter.py</summary>

- Class [Chunk](../backend/app/services/rag/chunker/splitter.py#L21), bases: `object`.
- [Chunk.embedding_content](../backend/app/services/rag/chunker/splitter.py#L37): `Chunk.embedding_content(self) -> str`
- [Chunk.source_content](../backend/app/services/rag/chunker/splitter.py#L45): `Chunk.source_content(self) -> str`
- Class [ImageRef](../backend/app/services/rag/chunker/splitter.py#L57), bases: `object`.
- Class [SplitterConfig](../backend/app/services/rag/chunker/splitter.py#L65), bases: `object`.
- [SplitterConfig.copy](../backend/app/services/rag/chunker/splitter.py#L73): `SplitterConfig.copy(self) -> SplitterConfig`
- [default_config](../backend/app/services/rag/chunker/splitter.py#L84): `default_config() -> SplitterConfig`
- Class [Span](../backend/app/services/rag/chunker/splitter.py#L108), bases: `object`.
- Class [_SplitUnit](../backend/app/services/rag/chunker/splitter.py#L114), bases: `object`.
- [protected_spans](../backend/app/services/rag/chunker/splitter.py#L120): `protected_spans(text: str) -> list[Span]`
- [split_by_separators](../backend/app/services/rag/chunker/splitter.py#L145): `split_by_separators(text: str, separators: list[str], chunk_size: int) -> list[str]`
- [_build_units_with_protection](../backend/app/services/rag/chunker/splitter.py#L181): `_build_units_with_protection(text: str, protected: list[Span], separators: list[str], chunk_size: int) -> list[_SplitUnit]`
- [_units_text](../backend/app/services/rag/chunker/splitter.py#L238): `_units_text(units: list[_SplitUnit]) -> str`
- [_build_chunk](../backend/app/services/rag/chunker/splitter.py#L242): `_build_chunk(units: list[_SplitUnit], seq: int) -> Chunk`
- [_semantic_overlap_window](../backend/app/services/rag/chunker/splitter.py#L251): `_semantic_overlap_window(current: list[_SplitUnit], max_len: int) -> list[_SplitUnit]`
- [find_semantic_overlap_boundary_ending_at_or_after](../backend/app/services/rag/chunker/splitter.py#L285): `find_semantic_overlap_boundary_ending_at_or_after(text: str, min_end: int) -> tuple[int, bool]`
- [find_semantic_overlap_boundary](../backend/app/services/rag/chunker/splitter.py#L377): `find_semantic_overlap_boundary(text: str) -> tuple[int, bool]`
- [_trim_units_prefix](../backend/app/services/rag/chunker/splitter.py#L381): `_trim_units_prefix(units: list[_SplitUnit], prefix_len: int) -> list[_SplitUnit]`
- [_compute_overlap](../backend/app/services/rag/chunker/splitter.py#L406): `_compute_overlap(current: list[_SplitUnit], chunk_overlap: int, chunk_size: int, next_len: int) -> tuple[list[_SplitUnit], int]`
- [_merge_units](../backend/app/services/rag/chunker/splitter.py#L447): `_merge_units(units: list[_SplitUnit], chunk_size: int, chunk_overlap: int) -> list[Chunk]`
- [split_text](../backend/app/services/rag/chunker/splitter.py#L531): `split_text(text: str, cfg: SplitterConfig) -> list[Chunk]`
- Class [ChildChunk](../backend/app/services/rag/chunker/splitter.py#L546), bases: `object`.
- Class [ParentChildResult](../backend/app/services/rag/chunker/splitter.py#L552), bases: `object`.
- [map_children_to_source](../backend/app/services/rag/chunker/splitter.py#L557): `map_children_to_source(parent: Chunk, children: list[Chunk]) -> list[Chunk]`
- [split_text_parent_child](../backend/app/services/rag/chunker/splitter.py#L578): `split_text_parent_child(text: str, parent_cfg: SplitterConfig, child_cfg: SplitterConfig) -> ParentChildResult`
- [unwrap_linked_images](../backend/app/services/rag/chunker/splitter.py#L616): `unwrap_linked_images(text: str) -> str`
- [extract_image_refs](../backend/app/services/rag/chunker/splitter.py#L626): `extract_image_refs(text: str) -> list[ImageRef]`
- [restore_text_from_chunks](../backend/app/services/rag/chunker/splitter.py#L642): `restore_text_from_chunks(chunks: list[Chunk], *, preserve_gaps_newline: bool = False) -> str`

</details>

<details>
<summary>backend/app/services/rag/chunker/strategy.py</summary>

- Class [TierRejection](../backend/app/services/rag/chunker/strategy.py#L46), bases: `object`.
- Class [Diagnostics](../backend/app/services/rag/chunker/strategy.py#L52), bases: `object`.
- [_default_chunk_size_and_overlap](../backend/app/services/rag/chunker/strategy.py#L59): `_default_chunk_size_and_overlap(cfg: SplitterConfig) -> SplitterConfig`
- [normalize_splitter_config](../backend/app/services/rag/chunker/strategy.py#L69): `normalize_splitter_config(cfg: SplitterConfig) -> SplitterConfig`
- [normalize_line_endings](../backend/app/services/rag/chunker/strategy.py#L76): `normalize_line_endings(text: str) -> str`
- [ensure_defaults](../backend/app/services/rag/chunker/strategy.py#L82): `ensure_defaults(cfg: SplitterConfig) -> SplitterConfig`
- [derive_parent_child_configs](../backend/app/services/rag/chunker/strategy.py#L94): `derive_parent_child_configs(base: SplitterConfig, parent_size: int = 0, child_size: int = 0) -> tuple[SplitterConfig, SplitterConfig]`
- [merge_breadcrumbs](../backend/app/services/rag/chunker/strategy.py#L122): `merge_breadcrumbs(parent: str, child: str) -> str`
- [_resolve_chain_with_profile](../backend/app/services/rag/chunker/strategy.py#L136): `_resolve_chain_with_profile(text: str, cfg: SplitterConfig) -> tuple[list[StrategyTier], DocProfile | None]`
- [_run_tier](../backend/app/services/rag/chunker/strategy.py#L150): `_run_tier(tier: StrategyTier, text: str, cfg: SplitterConfig, profile: DocProfile | None) -> list[Chunk]`
- [split](../backend/app/services/rag/chunker/strategy.py#L163): `split(text: str, cfg: SplitterConfig) -> list[Chunk]`
- [split_with_diagnostics](../backend/app/services/rag/chunker/strategy.py#L187): `split_with_diagnostics(text: str, cfg: SplitterConfig) -> tuple[list[Chunk], Diagnostics]`
- [_split_parent_child_impl](../backend/app/services/rag/chunker/strategy.py#L221): `_split_parent_child_impl(text: str, parent_cfg: SplitterConfig, child_cfg: SplitterConfig, with_diagnostics: bool) -> tuple[ParentChildResult, Diagnostics | None]`
- [split_parent_child](../backend/app/services/rag/chunker/strategy.py#L258): `split_parent_child(text: str, parent_cfg: SplitterConfig, child_cfg: SplitterConfig) -> ParentChildResult`
- [split_parent_child_with_diagnostics](../backend/app/services/rag/chunker/strategy.py#L267): `split_parent_child_with_diagnostics(text: str, parent_cfg: SplitterConfig, child_cfg: SplitterConfig) -> tuple[ParentChildResult, Diagnostics]`

</details>

<details>
<summary>backend/app/services/rag/chunker/tokens.py</summary>

- [_is_cjk_char](../backend/app/services/rag/chunker/tokens.py#L35): `_is_cjk_char(ch: str) -> bool`
- [approx_token_count](../backend/app/services/rag/chunker/tokens.py#L49): `approx_token_count(text: str, lang: str = LANG_MIXED) -> int`
- [approx_token_count_from_len](../backend/app/services/rag/chunker/tokens.py#L56): `approx_token_count_from_len(char_len: int, lang: str = LANG_MIXED) -> int`
- [_has_german_words](../backend/app/services/rag/chunker/tokens.py#L67): `_has_german_words(text: str) -> bool`
- [detect_language](../backend/app/services/rag/chunker/tokens.py#L72): `detect_language(text: str) -> str`
- [chars_for_token_limit](../backend/app/services/rag/chunker/tokens.py#L104): `chars_for_token_limit(tokens: int, lang: str = LANG_MIXED) -> int`

</details>

<details>
<summary>backend/app/services/rag/chunker/validator.py</summary>

- Class [ValidationResult](../backend/app/services/rag/chunker/validator.py#L16), bases: `object`.
- [validate_chunks](../backend/app/services/rag/chunker/validator.py#L21): `validate_chunks(chunks: list[Chunk], total_chars: int, chunk_size: int) -> ValidationResult`

</details>

<details>
<summary>backend/app/services/rag/chunking_service.py</summary>

- [chunk_markdown](../backend/app/services/rag/chunking_service.py#L44): `chunk_markdown(content: str, chunk_size: int = 512, *, chunk_overlap: int | None = None, strategy: str = STRATEGY_AUTO, size_unit: str = 'tokens') -> list[ChunkItem]`
- [chunk_markdown_with_chonkie](../backend/app/services/rag/chunking_service.py#L140): `chunk_markdown_with_chonkie(content: str, chunk_size: int = 512, *, chunk_overlap: int | None = None, strategy: str = STRATEGY_AUTO) -> list[ChunkItem]`

</details>

<details>
<summary>backend/app/services/rag/embedding_service.py</summary>

- [generate_single_embedding](../backend/app/services/rag/embedding_service.py#L15): `generate_single_embedding(text: str, provider: str, base_url: str, model: str, api_key: str = '') -> Optional[List[float]]`
- [generate_embeddings_for_chunks](../backend/app/services/rag/embedding_service.py#L67): `generate_embeddings_for_chunks(texts: List[str], user_settings: Optional[dict] = None) -> List[Optional[List[float]]]`
- [generate_query_embedding](../backend/app/services/rag/embedding_service.py#L115): `generate_query_embedding(query: str, user_settings: Optional[dict] = None) -> Optional[List[float]]`

</details>

<details>
<summary>backend/app/services/rag/indexing_service.py</summary>

- Class [ReindexUnavailable](../backend/app/services/rag/indexing_service.py#L9), bases: `ValueError`.
- [document_for_indexing](../backend/app/services/rag/indexing_service.py#L13): `document_for_indexing(project_id, document_id, user_id)`
- [index_status](../backend/app/services/rag/indexing_service.py#L20): `index_status(project_id, document_id, user_id)`
- [reindex_document](../backend/app/services/rag/indexing_service.py#L36): `reindex_document(project_id, document_id, user_id)`

</details>

<details>
<summary>backend/app/services/rag/query_expansion_service.py</summary>

- Class [ExpansionReply](../backend/app/services/rag/query_expansion_service.py#L33), bases: `BaseModel`.
- [english_text](../backend/app/services/rag/query_expansion_service.py#L38): `english_text(value: str) -> bool`
- [search_text](../backend/app/services/rag/query_expansion_service.py#L44): `search_text(query: str, terms: tuple[str, ...]) -> str`
- [parse_terms](../backend/app/services/rag/query_expansion_service.py#L49): `parse_terms(content: str, query: str) -> tuple[str, ...]`
- [expand_query](../backend/app/services/rag/query_expansion_service.py#L69): `expand_query(ctx, query: str, model = None) -> tuple[str, ...]`

</details>

<details>
<summary>backend/app/services/rag/query_fusion_service.py</summary>

- [fuse_query_results](../backend/app/services/rag/query_fusion_service.py#L4): `fuse_query_results(variants, limit, rrf_k = 60)`

</details>

<details>
<summary>backend/app/services/rag/rag_service.py</summary>

- [interleave_chunks](../backend/app/services/rag/rag_service.py#L24): `interleave_chunks(preferred, general, top_k: int)`
- [execute_rag_chat](../backend/app/services/rag/rag_service.py#L35): `execute_rag_chat(project_id: int, user_id: int, query: str, history: Optional[List[ChatMessageItem]] = None, top_k: int = 4, mode: str = 'hybrid', document_ids: list[int] | None = None, limits: ModelLimits | None = None, preferred_document_ids: list[int] | None = None) -> ChatResponse`

</details>

<details>
<summary>backend/app/services/rag/reranker_service.py</summary>

- [settings](../backend/app/services/rag/reranker_service.py#L9): `settings()`
- [candidate_count](../backend/app/services/rag/reranker_service.py#L16): `candidate_count(top_k)`
- [_check_cancelled](../backend/app/services/rag/reranker_service.py#L22): `_check_cancelled()`
- [rerank](../backend/app/services/rag/reranker_service.py#L29): `rerank(query, candidates, top_k, mode = 'hybrid')`

</details>

<details>
<summary>backend/app/services/rag/retrieval_grader_service.py</summary>

- [grade_retrieval](../backend/app/services/rag/retrieval_grader_service.py#L34): `grade_retrieval(ctx, model = None)`
- [assessment_message](../backend/app/services/rag/retrieval_grader_service.py#L112): `assessment_message(report)`

</details>

<details>
<summary>backend/app/services/rag/retrieval_service.py</summary>

- [retrieve_project_chunks](../backend/app/services/rag/retrieval_service.py#L16): `retrieve_project_chunks(project_id: int, user_id: int, query: str, top_k: int = 5, rrf_k: int = 60, dense_weight: float = 1.0, sparse_weight: float = 1.0, mode: str = 'hybrid', document_ids: list[int] | None = None, expansion_terms: tuple[str, ...] = ()) -> RetrievalResponse`

</details>

<details>
<summary>backend/app/services/requirements/requirement_chat_service.py</summary>

- Class [RequirementChatError](../backend/app/services/requirements/requirement_chat_service.py#L27), bases: `RuntimeError`.
- [candidate_requirements](../backend/app/services/requirements/requirement_chat_service.py#L31): `candidate_requirements(question: str, rows: list[dict], embedded_ids: list[int]) -> list[dict]`
- [decision_lines](../backend/app/services/requirements/requirement_chat_service.py#L60): `decision_lines(candidates: list[dict], links: list[dict], rows: list[dict] | None = None) -> list[str]`
- [build_prompt](../backend/app/services/requirements/requirement_chat_service.py#L77): `build_prompt(question: str, history, candidates: list[dict], decisions: list[str] | None = None) -> str`
- [cited_requirements](../backend/app/services/requirements/requirement_chat_service.py#L101): `cited_requirements(answer: str, candidates: list[dict]) -> list[dict]`
- [answer_question](../backend/app/services/requirements/requirement_chat_service.py#L116): `answer_question(project_id: int, user_id: int, question: str, history, user_settings: dict | None, complete = None, fallback = None) -> dict`

</details>

<details>
<summary>backend/app/services/requirements/requirement_link_service.py</summary>

- Class [RequirementLinkError](../backend/app/services/requirements/requirement_link_service.py#L48), bases: `JsonReplyError`.
- Class [PairVerdict](../backend/app/services/requirements/requirement_link_service.py#L52), bases: `BaseModel`.
- Class [LinkReply](../backend/app/services/requirements/requirement_link_service.py#L60), bases: `BaseModel`.
- [clean](../backend/app/services/requirements/requirement_link_service.py#L64): `clean(text: str, limit: int) -> str`
- [words](../backend/app/services/requirements/requirement_link_service.py#L68): `words(text: str) -> set[str]`
- [lexical_neighbours](../backend/app/services/requirements/requirement_link_service.py#L72): `lexical_neighbours(requirement: dict, others: list[dict], limit: int) -> list[int]`
- [feature_neighbours](../backend/app/services/requirements/requirement_link_service.py#L87): `feature_neighbours(requirement: dict, others: list[dict], limit: int) -> list[int]`
- [normalise_feature](../backend/app/services/requirements/requirement_link_service.py#L153): `normalise_feature(value: str) -> str`
- [normalise_path](../backend/app/services/requirements/requirement_link_service.py#L162): `normalise_path(path: str) -> str`
- [endpoint_keys](../backend/app/services/requirements/requirement_link_service.py#L170): `endpoint_keys(text: str) -> set[str]`
- [_values](../backend/app/services/requirements/requirement_link_service.py#L182): `_values(text: str) -> list[tuple[int, str, float]]`
- [named_metric_values](../backend/app/services/requirements/requirement_link_service.py#L196): `named_metric_values(text: str) -> dict[str, float]`
- [metric_values](../backend/app/services/requirements/requirement_link_service.py#L216): `metric_values(text: str) -> dict[str, float]`
- [endpoint_param_counts](../backend/app/services/requirements/requirement_link_service.py#L226): `endpoint_param_counts(text: str) -> dict[str, int]`
- [forced_pairs](../backend/app/services/requirements/requirement_link_service.py#L236): `forced_pairs(pending: list[dict], rows: list[dict]) -> dict[tuple[int, int], tuple[int, int]]`
- [is_functional](../backend/app/services/requirements/requirement_link_service.py#L297): `is_functional(row: dict) -> bool`
- [_snippet](../backend/app/services/requirements/requirement_link_service.py#L301): `_snippet(text: str, term: str, limit: int = 160) -> str`
- [fr_rule_conflict](../backend/app/services/requirements/requirement_link_service.py#L309): `fr_rule_conflict(fr_text: str, rule_text: str) -> dict | None`
- [_pair_row](../backend/app/services/requirements/requirement_link_service.py#L347): `_pair_row(pair: dict, prefix: str) -> dict`
- [fr_rule_candidates](../backend/app/services/requirements/requirement_link_service.py#L356): `fr_rule_candidates(pairs: list[dict], skip: set[tuple[int, int]]) -> list[dict]`
- [_llm_fr_rule_links](../backend/app/services/requirements/requirement_link_service.py#L399): `_llm_fr_rule_links(candidates: list[dict], user_settings: dict, complete) -> list[dict]`
- [sync_fr_rule_conflicts](../backend/app/services/requirements/requirement_link_service.py#L439): `sync_fr_rule_conflicts(project_id: int, user_id: int | None = None, user_settings: dict | None = None, complete = None, only_fr_ids: list[int] | None = None, use_llm: bool = False) -> dict`
- [candidate_pairs](../backend/app/services/requirements/requirement_link_service.py#L512): `candidate_pairs(project_id: int, pending: list[dict], rows: list[dict]) -> dict[tuple[int, int], tuple[int, int]]`
- [build_prompt](../backend/app/services/requirements/requirement_link_service.py#L547): `build_prompt(pairs: list[tuple[dict, dict]]) -> str`
- [parse_reply](../backend/app/services/requirements/requirement_link_service.py#L561): `parse_reply(reply: str, allowed: set[tuple[int, int]]) -> list[dict]`
- [analyse_links](../backend/app/services/requirements/requirement_link_service.py#L592): `analyse_links(project_id: int, user_id: int, user_settings: dict | None, force: bool = False, complete = None, only_ids: list[int] | None = None) -> dict`

</details>

<details>
<summary>backend/app/services/requirements/requirement_note_service.py</summary>

- [add_note](../backend/app/services/requirements/requirement_note_service.py#L11): `add_note(project_id: int, user_id: int, text: str, kind: str, code: str, title: str, user_settings: dict | None) -> dict`

</details>

<details>
<summary>backend/app/services/requirements/requirement_rule_service.py</summary>

- [_concurrency](../backend/app/services/requirements/requirement_rule_service.py#L56): `_concurrency() -> int`
- Class [RuleMatchError](../backend/app/services/requirements/requirement_rule_service.py#L87), bases: `RuntimeError`.
- Class [RuleMatchJsonError](../backend/app/services/requirements/requirement_rule_service.py#L91), bases: `JsonReplyError`.
- Class [TriageVerdict](../backend/app/services/requirements/requirement_rule_service.py#L95), bases: `BaseModel`.
- Class [TriageBatchReply](../backend/app/services/requirements/requirement_rule_service.py#L101), bases: `BaseModel`.
- Class [RuleVerdict](../backend/app/services/requirements/requirement_rule_service.py#L105), bases: `BaseModel`.
- Class [JudgeReply](../backend/app/services/requirements/requirement_rule_service.py#L112), bases: `BaseModel`.
- Class [RuleMatchState](../backend/app/services/requirements/requirement_rule_service.py#L116), bases: `TypedDict`.
- [clean](../backend/app/services/requirements/requirement_rule_service.py#L134): `clean(text: str, limit: int) -> str`
- [build_triage_prompt](../backend/app/services/requirements/requirement_rule_service.py#L141): `build_triage_prompt(rules: list[dict]) -> str`
- [build_judge_prompt](../backend/app/services/requirements/requirement_rule_service.py#L149): `build_judge_prompt(fr: dict, rules: list[dict]) -> str`
- [parse_triage](../backend/app/services/requirements/requirement_rule_service.py#L158): `parse_triage(reply: str, allowed: set[int]) -> dict[int, dict]`
- [parse_judge](../backend/app/services/requirements/requirement_rule_service.py#L181): `parse_judge(reply: str, allowed: set[int]) -> list[dict]`
- [_lexical](../backend/app/services/requirements/requirement_rule_service.py#L202): `_lexical(source: dict, pool: list[dict], limit: int) -> list[tuple[float, int]]`
- [_feature](../backend/app/services/requirements/requirement_rule_service.py#L220): `_feature(source: dict, pool: list[dict], limit: int) -> list[int]`
- [_code_reference](../backend/app/services/requirements/requirement_rule_service.py#L227): `_code_reference(source: dict, pool: list[dict]) -> list[int]`
- [recall](../backend/app/services/requirements/requirement_rule_service.py#L234): `recall(project_id: int, source: dict, pool: list[dict], wanted_kinds: tuple[str, ...]) -> list[int]`
- [triage_node](../backend/app/services/requirements/requirement_rule_service.py#L283): `triage_node(state: RuleMatchState) -> dict`
- [recall_node](../backend/app/services/requirements/requirement_rule_service.py#L312): `recall_node(state: RuleMatchState) -> dict`
- [judge_node](../backend/app/services/requirements/requirement_rule_service.py#L333): `judge_node(state: RuleMatchState) -> dict`
- [persist_node](../backend/app/services/requirements/requirement_rule_service.py#L408): `persist_node(state: RuleMatchState) -> dict`
- [build_rule_match_graph](../backend/app/services/requirements/requirement_rule_service.py#L426): `build_rule_match_graph()`
- [match_rules](../backend/app/services/requirements/requirement_rule_service.py#L440): `match_rules(project_id: int, user_id: int, user_settings: dict | None, force: bool = False, complete = None) -> dict`

</details>

<details>
<summary>backend/app/services/requirements/requirement_service.py</summary>

- Class [RequirementExtractionError](../backend/app/services/requirements/requirement_service.py#L40), bases: `JsonReplyError`.
- Class [RequirementItem](../backend/app/services/requirements/requirement_service.py#L44), bases: `BaseModel`.
- Class [RequirementReply](../backend/app/services/requirements/requirement_service.py#L54), bases: `BaseModel`.
- Class [ExtractedRequirement](../backend/app/services/requirements/requirement_service.py#L59), bases: `object`.
- [ExtractedRequirement.key](../backend/app/services/requirements/requirement_service.py#L69): `ExtractedRequirement.key(self) -> str`
- [ExtractedRequirement.absorb](../backend/app/services/requirements/requirement_service.py#L72): `ExtractedRequirement.absorb(self, other: 'ExtractedRequirement') -> None`
- [text_key](../backend/app/services/requirements/requirement_service.py#L80): `text_key(text: str) -> str`
- [clean](../backend/app/services/requirements/requirement_service.py#L84): `clean(text: str, limit: int) -> str`
- [normalise_kind](../backend/app/services/requirements/requirement_service.py#L109): `normalise_kind(kind: str) -> str`
- [category_system_prompt](../backend/app/services/requirements/requirement_service.py#L136): `category_system_prompt(category: str) -> str`
- [parse_reply](../backend/app/services/requirements/requirement_service.py#L140): `parse_reply(reply: str, allowed: set[int], category: str = 'requirements') -> list[ExtractedRequirement]`
- [extract_requirements](../backend/app/services/requirements/requirement_service.py#L175): `extract_requirements(texts: list[str], user_settings: dict | None, complete = None, category: str = 'requirements') -> list[ExtractedRequirement]`
- [embed_requirements](../backend/app/services/requirements/requirement_service.py#L212): `embed_requirements(requirements: list[ExtractedRequirement], user_settings: dict | None) -> list[list[float] | None]`

</details>

<details>
<summary>backend/app/services/requirements/requirement_wording_service.py</summary>

- [vague_words](../backend/app/services/requirements/requirement_wording_service.py#L20): `vague_words(text: str) -> list[str]`
- [lint_requirement](../backend/app/services/requirements/requirement_wording_service.py#L30): `lint_requirement(row: dict) -> list[dict]`

</details>

<details>
<summary>backend/app/services/visualization/chart_service.py</summary>

- Class [ChartError](../backend/app/services/visualization/chart_service.py#L30), bases: `RuntimeError`.
- Class [NoTableError](../backend/app/services/visualization/chart_service.py#L34), bases: `LookupError`.
- Class [ChartSpecReply](../backend/app/services/visualization/chart_service.py#L38), bases: `BaseModel`.
- [clean](../backend/app/services/visualization/chart_service.py#L46): `clean(text: str, limit: int) -> str`
- [time_like](../backend/app/services/visualization/chart_service.py#L50): `time_like(values: list[str]) -> bool`
- [heuristic_form](../backend/app/services/visualization/chart_service.py#L55): `heuristic_form(x_values: list[str], series_count: int) -> str`
- [table_words](../backend/app/services/visualization/chart_service.py#L61): `table_words(table: dict) -> set[str]`
- [pick_table](../backend/app/services/visualization/chart_service.py#L66): `pick_table(question: str, tables: list[dict]) -> dict | None`
- [build_prompt](../backend/app/services/visualization/chart_service.py#L81): `build_prompt(question: str, table: dict) -> str`
- [parse_spec](../backend/app/services/visualization/chart_service.py#L94): `parse_spec(reply: str, table: dict, question: str) -> dict`
- [build_chart](../backend/app/services/visualization/chart_service.py#L141): `build_chart(project_id: int, user_id: int, question: str, user_settings: dict | None, document_id: int | None = None, table_index: int | None = None, complete = None) -> dict`

</details>

<details>
<summary>backend/app/services/visualization/table_service.py</summary>

- [split_row](../backend/app/services/visualization/table_service.py#L16): `split_row(line: str) -> list[str]`
- [parse_number](../backend/app/services/visualization/table_service.py#L25): `parse_number(cell: str) -> float | None`
- [extract_tables](../backend/app/services/visualization/table_service.py#L50): `extract_tables(markdown: str) -> list[dict]`
- [numeric_columns](../backend/app/services/visualization/table_service.py#L93): `numeric_columns(table: dict) -> dict[str, list[float | None]]`
- [_reconstruct_document_markdown](../backend/app/services/visualization/table_service.py#L105): `_reconstruct_document_markdown(chunks: list[dict]) -> str`
- [document_tables](../backend/app/services/visualization/table_service.py#L127): `document_tables(document: dict, user_id: int) -> list[dict]`
- [project_tables](../backend/app/services/visualization/table_service.py#L147): `project_tables(project_id: int, user_id: int) -> list[dict]`

</details>

### 12.6 Test Case Index

Statically extracted test functions and methods across `backend/tests/` and `backend/unit_tests/`.

<details>
<summary>backend/tests/conftest.py: 2 test functions/methods</summary>

- [test_database](../backend/tests/conftest.py#L37)
- [test_storage](../backend/tests/conftest.py#L55)

</details>

<details>
<summary>backend/tests/test_agents.py: 7 test functions/methods</summary>

- [test_basic_agent_reads_real_project_sources](../backend/tests/test_agents.py#L35)
- [test_expansion_retrieves_english_evidence_for_chinese_question](../backend/tests/test_agents.py#L50)
- [test_academic_draft_uses_real_concepts_without_saving](../backend/tests/test_agents.py#L84)
- [test_expansion_concepts_are_scoped_and_exclude_unready_documents](../backend/tests/test_agents.py#L109)
- [test_retrieval_grader_uses_real_passage_ids](../backend/tests/test_agents.py#L123)
- [test_agent_discards_answer_after_document_status_changes](../backend/tests/test_agents.py#L147)
- [test_requirement_agent_lists_rules_for_a_functional_requirement](../backend/tests/test_agents.py#L161)

</details>

<details>
<summary>backend/tests/test_assessments.py: 5 test functions/methods</summary>

- [test_a_blueprint_becomes_a_graded_mock_assessment](../backend/tests/test_assessments.py#L45)
- [test_unsupported_questions_are_dropped_and_marking_can_be_retried](../backend/tests/test_assessments.py#L95)
- [test_generation_failures_are_recorded_on_the_assessment](../backend/tests/test_assessments.py#L115)
- [test_a_template_is_read_into_a_blueprint_the_user_can_confirm](../backend/tests/test_assessments.py#L128)
- [test_assessments_are_private_and_removable](../backend/tests/test_assessments.py#L147)

</details>

<details>
<summary>backend/tests/test_auth.py: 12 test functions/methods</summary>

- [test_register_creates_account_without_sending_email](../backend/tests/test_auth.py#L6)
- [test_registered_user_can_sign_in_immediately](../backend/tests/test_auth.py#L15)
- [test_verified_user_can_sign_in_and_starts_without_a_nickname](../backend/tests/test_auth.py#L25)
- [test_wrong_password_is_rejected](../backend/tests/test_auth.py#L37)
- [test_weak_passwords_are_rejected](../backend/tests/test_auth.py#L44)
- [test_registration_does_not_ask_for_a_username](../backend/tests/test_auth.py#L52)
- [test_email_cannot_be_registered_twice](../backend/tests/test_auth.py#L62)
- [test_email_lookup_ignores_case](../backend/tests/test_auth.py#L71)
- [test_password_can_be_reset_without_code](../backend/tests/test_auth.py#L77)
- [test_reset_password_unknown_email_rejected](../backend/tests/test_auth.py#L88)
- [test_me_requires_a_session](../backend/tests/test_auth.py#L96)
- [test_logout_clears_the_session](../backend/tests/test_auth.py#L100)

</details>

<details>
<summary>backend/tests/test_charts.py: 6 test functions/methods</summary>

- [test_tables_are_listed_and_charted_from_their_own_numbers](../backend/tests/test_charts.py#L46)
- [test_questions_without_a_matching_table_are_refused](../backend/tests/test_charts.py#L79)
- [test_tables_survive_being_split_across_chunks](../backend/tests/test_charts.py#L96)
- [test_numbers_are_parsed_from_table_cells](../backend/tests/test_charts.py#L112)
- [test_markdown_tables_are_extracted_with_their_titles](../backend/tests/test_charts.py#L116)
- [test_specs_are_validated_against_the_table](../backend/tests/test_charts.py#L126)

</details>

<details>
<summary>backend/tests/test_chat.py: 4 test functions/methods</summary>

- [test_rag_chat_requires_auth](../backend/tests/test_chat.py#L12)
- [test_rag_chat_nonexistent_project](../backend/tests/test_chat.py#L17)
- [test_rag_chat_success_with_sources](../backend/tests/test_chat.py#L22)
- [test_rag_chat_fails_when_llm_unconfigured](../backend/tests/test_chat.py#L64)

</details>

<details>
<summary>backend/tests/test_chat_routing.py: 5 test functions/methods</summary>

- [test_sparse_queries_are_or_matched_on_meaningful_terms](../backend/tests/test_chat_routing.py#L35)
- [test_natural_questions_still_match_sparse_and_nothing_is_padded](../backend/tests/test_chat_routing.py#L41)
- [test_a_wrongly_routed_file_cannot_starve_the_context](../backend/tests/test_chat_routing.py#L81)
- [test_a_file_named_in_the_question_keeps_the_answer_to_that_file](../backend/tests/test_chat_routing.py#L98)
- [test_unclear_scope_and_whole_file_requests_are_answered_from_passages](../backend/tests/test_chat_routing.py#L109)

</details>

<details>
<summary>backend/tests/test_chunking.py: 5 test functions/methods</summary>

- [test_chunking_requires_authentication](../backend/tests/test_chunking.py#L4)
- [test_chunking_rejects_non_md_files](../backend/tests/test_chunking.py#L9)
- [test_chunking_markdown_success](../backend/tests/test_chunking.py#L25)
- [test_chunking_supports_semantic_overlap_and_context_headers](../backend/tests/test_chunking.py#L56)
- [test_chunking_file_upload](../backend/tests/test_chunking.py#L91)

</details>

<details>
<summary>backend/tests/test_collections.py: 14 test functions/methods</summary>

- [test_new_collection_starts_empty](../backend/tests/test_collections.py#L11)
- [test_collections_are_listed_for_their_owner](../backend/tests/test_collections.py#L17)
- [test_blank_title_is_rejected](../backend/tests/test_collections.py#L23)
- [test_project_can_be_added_and_removed](../backend/tests/test_collections.py#L27)
- [test_adding_the_same_project_twice_is_idempotent](../backend/tests/test_collections.py#L39)
- [test_a_project_can_belong_to_several_collections](../backend/tests/test_collections.py#L49)
- [test_collection_can_be_renamed](../backend/tests/test_collections.py#L59)
- [test_deleting_a_collection_keeps_the_projects](../backend/tests/test_collections.py#L66)
- [test_deleting_a_project_removes_it_from_collections](../backend/tests/test_collections.py#L75)
- [test_missing_collection_returns_404](../backend/tests/test_collections.py#L83)
- [test_unknown_project_cannot_be_added](../backend/tests/test_collections.py#L88)
- [test_collections_require_a_session](../backend/tests/test_collections.py#L94)
- [test_another_user_cannot_reach_a_collection](../backend/tests/test_collections.py#L99)
- [test_a_project_from_another_user_cannot_be_collected](../backend/tests/test_collections.py#L109)

</details>

<details>
<summary>backend/tests/test_concept_tree.py: 14 test functions/methods</summary>

- [test_uploads_organise_the_concepts_into_topics](../backend/tests/test_concept_tree.py#L51)
- [test_organising_nests_concepts_and_keeps_order](../backend/tests/test_concept_tree.py#L65)
- [test_reorganising_replaces_the_previous_topics](../backend/tests/test_concept_tree.py#L95)
- [test_concepts_left_out_by_the_model_stay_unsorted](../backend/tests/test_concept_tree.py#L109)
- [test_deleting_a_file_detaches_its_concepts_from_the_tree](../backend/tests/test_concept_tree.py#L123)
- [test_organising_waits_for_the_last_file_of_a_batch](../backend/tests/test_concept_tree.py#L151)
- [test_a_failed_file_still_organises_the_concepts_waiting_on_it](../backend/tests/test_concept_tree.py#L170)
- [test_files_without_new_concepts_leave_the_tree_alone](../backend/tests/test_concept_tree.py#L185)
- [test_deleting_the_last_file_of_a_topic_removes_the_topic](../backend/tests/test_concept_tree.py#L196)
- [test_organising_reports_model_problems](../backend/tests/test_concept_tree.py#L212)
- [test_organising_needs_concepts_and_an_owner](../backend/tests/test_concept_tree.py#L231)
- [test_replies_are_cleaned_before_they_reach_the_database](../backend/tests/test_concept_tree.py#L243)
- [test_replies_that_are_not_tree_json_are_rejected](../backend/tests/test_concept_tree.py#L265)
- [test_prompts_list_every_concept_with_its_description](../backend/tests/test_concept_tree.py#L270)

</details>

<details>
<summary>backend/tests/test_concepts.py: 16 test functions/methods</summary>

- [test_upload_extracts_concepts_linked_to_their_chunks](../backend/tests/test_concepts.py#L56)
- [test_the_same_concept_in_two_files_is_stored_once](../backend/tests/test_concepts.py#L75)
- [test_concepts_are_ranked_by_how_often_they_appear](../backend/tests/test_concepts.py#L88)
- [test_deleting_a_file_removes_only_the_concepts_it_alone_mentioned](../backend/tests/test_concepts.py#L104)
- [test_a_failed_extraction_marks_the_file_and_can_be_retried](../backend/tests/test_concepts.py#L124)
- [test_unusable_replies_fail_the_file_with_advice](../backend/tests/test_concepts.py#L142)
- [test_retrying_a_file_keeps_its_concept_ids](../backend/tests/test_concepts.py#L156)
- [test_concepts_are_private_to_their_owner](../backend/tests/test_concepts.py#L169)
- [test_deleting_a_project_removes_its_concepts](../backend/tests/test_concepts.py#L186)
- [test_name_key_ignores_case_width_and_spacing](../backend/tests/test_concepts.py#L197)
- [test_concepts_without_a_listed_chunk_are_dropped](../backend/tests/test_concepts.py#L203)
- [test_replies_that_are_not_concept_json_are_rejected](../backend/tests/test_concepts.py#L224)
- [test_long_documents_are_sent_in_batches](../backend/tests/test_concepts.py#L229)
- [test_empty_concepts_cannot_mark_uploaded_file_ready](../backend/tests/test_concepts.py#L250)
- [test_empty_batch_is_allowed_if_other_batches_have_concepts](../backend/tests/test_concepts.py#L260)
- [test_an_unusable_reply_is_asked_for_again_once](../backend/tests/test_concepts.py#L267)

</details>

<details>
<summary>backend/tests/test_documents.py: 18 test functions/methods</summary>

- [test_delete_cleanup_failure_rolls_back_document_and_chunks](../backend/tests/test_documents.py#L13)
- [test_documents_requires_auth](../backend/tests/test_documents.py#L32)
- [test_upload_document_success_and_lifecycle](../backend/tests/test_documents.py#L37)
- [test_upload_rejects_unsupported_file](../backend/tests/test_documents.py#L92)
- [test_download_keeps_non_ascii_filenames](../backend/tests/test_documents.py#L111)
- [test_download_header_cannot_be_broken_by_the_filename](../backend/tests/test_documents.py#L126)
- [test_documents_user_isolation](../backend/tests/test_documents.py#L134)
- [test_upload_fails_when_llm_not_configured](../backend/tests/test_documents.py#L155)
- [test_files_over_the_limit_are_rejected](../backend/tests/test_documents.py#L203)
- [test_oversized_requests_are_refused_before_the_body_is_read](../backend/tests/test_documents.py#L219)
- [test_request_size_limit_also_counts_streamed_bodies](../backend/tests/test_documents.py#L235)
- [test_storage_keys_ignore_folders_in_the_filename](../backend/tests/test_documents.py#L255)
- [test_a_failed_file_can_be_retried](../backend/tests/test_documents.py#L267)
- [test_only_failed_files_can_be_retried](../backend/tests/test_documents.py#L286)
- [test_retry_is_limited_to_the_owner](../backend/tests/test_documents.py#L296)
- [test_processing_cut_off_by_a_shutdown_fails_on_the_next_start](../backend/tests/test_documents.py#L306)
- [test_retry_explains_when_the_original_file_is_gone](../backend/tests/test_documents.py#L331)
- [test_unexpected_errors_never_leave_a_file_processing](../backend/tests/test_documents.py#L348)

</details>

<details>
<summary>backend/tests/test_evidence_boundaries.py: 6 test functions/methods</summary>

- [test_empty_retrieval_stays_unverifiable_without_revision](../backend/tests/test_evidence_boundaries.py#L60)
- [test_related_passage_does_not_make_unsupported_amount_verified](../backend/tests/test_evidence_boundaries.py#L73)
- [test_conflicting_limits_are_revised_with_both_sources](../backend/tests/test_evidence_boundaries.py#L86)
- [test_explicit_replacement_evidence_reaches_answer_and_review](../backend/tests/test_evidence_boundaries.py#L110)
- [test_review_outage_is_not_missing_evidence](../backend/tests/test_evidence_boundaries.py#L125)
- [test_retrieval_failure_does_not_become_no_answer](../backend/tests/test_evidence_boundaries.py#L136)

</details>

<details>
<summary>backend/tests/test_frs.py: 8 test functions/methods</summary>

- [test_documents_produce_functional_drafts_alongside_rules](../backend/tests/test_frs.py#L61)
- [test_a_draft_can_be_edited_and_deleted](../backend/tests/test_frs.py#L77)
- [test_drafts_are_not_matched_until_confirmed](../backend/tests/test_frs.py#L94)
- [test_new_rules_attach_to_already_confirmed_frs](../backend/tests/test_frs.py#L114)
- [test_reanalysing_a_document_preserves_confirmed_frs](../backend/tests/test_frs.py#L126)
- [test_the_template_import_surface_is_gone](../backend/tests/test_frs.py#L142)
- [test_the_fr_surface_is_only_for_requirement_projects](../backend/tests/test_frs.py#L152)
- [test_toggle_fr_completed](../backend/tests/test_frs.py#L158)

</details>

<details>
<summary>backend/tests/test_health.py: 1 test functions/methods</summary>

- [test_health_reports_the_database](../backend/tests/test_health.py#L1)

</details>

<details>
<summary>backend/tests/test_llm_endpoints.py: 13 test functions/methods</summary>

- [test_chat_endpoint_never_doubles_the_version](../backend/tests/test_llm_endpoints.py#L75)
- [test_embeddings_endpoint_never_doubles_the_version](../backend/tests/test_llm_endpoints.py#L79)
- [test_summary_calls_the_same_url_as_the_settings_test](../backend/tests/test_llm_endpoints.py#L83)
- [test_online_embedding_provider_is_actually_used](../backend/tests/test_llm_endpoints.py#L89)
- [test_chat_complete_uses_the_ollama_chat_api](../backend/tests/test_llm_endpoints.py#L96)
- [test_chat_complete_uses_the_openai_shape_for_online_models](../backend/tests/test_llm_endpoints.py#L109)
- [test_chat_complete_explains_a_missing_api_key](../backend/tests/test_llm_endpoints.py#L116)
- [test_chat_complete_rejects_an_empty_reply](../backend/tests/test_llm_endpoints.py#L123)
- [test_chat_complete_explains_a_dropped_connection](../backend/tests/test_llm_endpoints.py#L129)
- [test_chat_complete_explains_a_reply_that_is_not_json](../backend/tests/test_llm_endpoints.py#L137)
- [test_chat_complete_classifies_an_unreachable_address](../backend/tests/test_llm_endpoints.py#L145)
- [test_parse_json_dict](../backend/tests/test_llm_endpoints.py#L152)
- [test_chunk_summaries_parse_provider_output](../backend/tests/test_llm_endpoints.py#L166)

</details>

<details>
<summary>backend/tests/test_llm_logging.py: 4 test functions/methods</summary>

- [test_a_chat_call_is_logged_with_the_stage_that_made_it](../backend/tests/test_llm_logging.py#L38)
- [test_a_rate_limit_is_logged_and_the_error_says_so](../backend/tests/test_llm_logging.py#L51)
- [test_ask_json_names_the_stage_for_every_call](../backend/tests/test_llm_logging.py#L71)
- [test_log_level_follows_the_environment](../backend/tests/test_llm_logging.py#L100)

</details>

<details>
<summary>backend/tests/test_preprocessing.py: 54 test functions/methods</summary>

- [test_supported_file_types_and_defaults_match_the_issue](../backend/tests/test_preprocessing.py#L233)
- [test_every_default_tool_can_process_its_file_type](../backend/tests/test_preprocessing.py#L244)
- [test_every_tool_only_claims_known_file_types](../backend/tests/test_preprocessing.py#L250)
- [test_each_extension_maps_to_exactly_one_file_type](../backend/tests/test_preprocessing.py#L256)
- [test_file_type_is_detected_from_the_extension](../backend/tests/test_preprocessing.py#L267)
- [test_older_formats_share_a_card_with_their_newer_format](../backend/tests/test_preprocessing.py#L272)
- [test_unknown_formats_list_what_is_supported](../backend/tests/test_preprocessing.py#L276)
- [test_preprocessor_settings_require_a_session](../backend/tests/test_preprocessing.py#L286)
- [test_new_users_get_the_default_tools](../backend/tests/test_preprocessing.py#L291)
- [test_choice_is_saved_for_one_file_type_only](../backend/tests/test_preprocessing.py#L303)
- [test_choice_can_be_changed_again](../backend/tests/test_preprocessing.py#L313)
- [test_a_tool_that_cannot_read_the_type_is_rejected](../backend/tests/test_preprocessing.py#L320)
- [test_unknown_file_type_is_a_404](../backend/tests/test_preprocessing.py#L328)
- [test_choices_are_private_to_each_user](../backend/tests/test_preprocessing.py#L332)
- [test_status_shows_when_docling_is_unreachable](../backend/tests/test_preprocessing.py#L339)
- [test_status_shows_when_docling_is_running](../backend/tests/test_preprocessing.py#L346)
- [test_formatting_changes_are_kept](../backend/tests/test_preprocessing.py#L354)
- [test_renumbering_a_list_counts_as_formatting](../backend/tests/test_preprocessing.py#L361)
- [test_reworded_sections_are_kept_as_written](../backend/tests/test_preprocessing.py#L367)
- [test_sections_that_lose_words_are_kept_as_written](../backend/tests/test_preprocessing.py#L375)
- [test_chinese_text_is_compared_character_by_character](../backend/tests/test_preprocessing.py#L381)
- [test_code_blocks_never_reach_the_model_and_come_back_unchanged](../backend/tests/test_preprocessing.py#L387)
- [test_a_reply_that_drops_a_code_block_is_rejected](../backend/tests/test_preprocessing.py#L394)
- [test_a_reply_that_invents_a_code_fence_is_rejected](../backend/tests/test_preprocessing.py#L400)
- [test_a_reply_wrapped_in_a_fence_is_unwrapped](../backend/tests/test_preprocessing.py#L407)
- [test_front_matter_is_left_alone](../backend/tests/test_preprocessing.py#L413)
- [test_long_documents_are_sent_in_sections](../backend/tests/test_preprocessing.py#L419)
- [test_fences_inside_code_blocks_do_not_end_them](../backend/tests/test_preprocessing.py#L427)
- [test_model_errors_explain_how_to_recover](../backend/tests/test_preprocessing.py#L433)
- [test_empty_markdown_is_rejected](../backend/tests/test_preprocessing.py#L439)
- [test_docling_converts_through_the_async_api](../backend/tests/test_preprocessing.py#L447)
- [test_docling_reports_its_own_error_message](../backend/tests/test_preprocessing.py#L455)
- [test_docling_failure_is_reported_even_without_a_result](../backend/tests/test_preprocessing.py#L462)
- [test_document_level_failure_uses_the_error_list](../backend/tests/test_preprocessing.py#L470)
- [test_skipped_files_are_failures](../backend/tests/test_preprocessing.py#L477)
- [test_partial_success_task_stops_polling](../backend/tests/test_preprocessing.py#L483)
- [test_docling_output_without_text_is_an_error](../backend/tests/test_preprocessing.py#L492)
- [test_docling_partial_success_is_kept_with_a_note](../backend/tests/test_preprocessing.py#L498)
- [test_docling_gives_up_after_the_timeout](../backend/tests/test_preprocessing.py#L505)
- [test_docling_api_key_is_sent_when_configured](../backend/tests/test_preprocessing.py#L512)
- [test_docling_unreachable_names_the_address](../backend/tests/test_preprocessing.py#L518)
- [test_older_office_files_are_upgraded_with_libreoffice](../backend/tests/test_preprocessing.py#L532)
- [test_newer_formats_skip_libreoffice](../backend/tests/test_preprocessing.py#L540)
- [test_missing_libreoffice_explains_what_to_do](../backend/tests/test_preprocessing.py#L546)
- [test_files_libreoffice_cannot_open_fail_with_a_hint](../backend/tests/test_preprocessing.py#L552)
- [test_libreoffice_is_stopped_when_it_hangs](../backend/tests/test_preprocessing.py#L558)
- [test_markdown_uploads_are_normalized_by_default](../backend/tests/test_preprocessing.py#L570)
- [test_keep_original_skips_the_model](../backend/tests/test_preprocessing.py#L578)
- [test_pdf_uploads_go_through_docling](../backend/tests/test_preprocessing.py#L586)
- [test_markdown_can_be_routed_to_docling](../backend/tests/test_preprocessing.py#L593)
- [test_unreachable_docling_fails_the_upload_at_preprocessing](../backend/tests/test_preprocessing.py#L601)
- [test_old_word_uploads_reach_the_tool_as_docx](../backend/tests/test_preprocessing.py#L608)
- [test_old_files_fail_clearly_without_libreoffice](../backend/tests/test_preprocessing.py#L617)
- [test_model_failure_fails_the_upload_with_guidance](../backend/tests/test_preprocessing.py#L625)

</details>

<details>
<summary>backend/tests/test_profile.py: 12 test functions/methods</summary>

- [test_profile_starts_empty](../backend/tests/test_profile.py#L4)
- [test_nickname_phone_and_birthday_can_be_saved](../backend/tests/test_profile.py#L11)
- [test_optional_fields_can_be_cleared](../backend/tests/test_profile.py#L26)
- [test_nickname_is_trimmed](../backend/tests/test_profile.py#L34)
- [test_blank_nickname_is_rejected](../backend/tests/test_profile.py#L38)
- [test_nickname_length_is_capped](../backend/tests/test_profile.py#L43)
- [test_nickname_is_required](../backend/tests/test_profile.py#L47)
- [test_phone_only_accepts_number_characters](../backend/tests/test_profile.py#L51)
- [test_birthday_must_be_a_realistic_past_date](../backend/tests/test_profile.py#L57)
- [test_profile_requires_a_session](../backend/tests/test_profile.py#L63)
- [test_nicknames_do_not_have_to_be_unique](../backend/tests/test_profile.py#L67)
- [test_one_user_cannot_change_another_profile](../backend/tests/test_profile.py#L73)

</details>

<details>
<summary>backend/tests/test_projects.py: 18 test functions/methods</summary>

- [test_new_project_starts_unpinned_and_unarchived](../backend/tests/test_projects.py#L7)
- [test_new_projects_use_the_default_mode_and_accept_supported_modes](../backend/tests/test_projects.py#L14)
- [test_expert_cannot_be_changed_after_creation](../backend/tests/test_projects.py#L27)
- [test_projects_are_listed_for_their_owner](../backend/tests/test_projects.py#L40)
- [test_project_can_be_fetched_by_id](../backend/tests/test_projects.py#L47)
- [test_title_can_be_renamed](../backend/tests/test_projects.py#L54)
- [test_title_is_trimmed_and_cannot_be_blank](../backend/tests/test_projects.py#L61)
- [test_title_length_is_capped](../backend/tests/test_projects.py#L67)
- [test_pin_can_be_toggled](../backend/tests/test_projects.py#L71)
- [test_archive_can_be_toggled](../backend/tests/test_projects.py#L77)
- [test_archiving_can_clear_the_pin_in_one_request](../backend/tests/test_projects.py#L83)
- [test_untouched_flags_survive_a_rename](../backend/tests/test_projects.py#L93)
- [test_empty_patch_is_rejected](../backend/tests/test_projects.py#L100)
- [test_project_can_be_deleted](../backend/tests/test_projects.py#L105)
- [test_deleting_a_project_removes_its_files_from_storage](../backend/tests/test_projects.py#L111)
- [test_deleting_a_missing_project_is_a_404](../backend/tests/test_projects.py#L133)
- [test_projects_require_a_session](../backend/tests/test_projects.py#L137)
- [test_another_user_cannot_see_or_change_a_project](../backend/tests/test_projects.py#L142)

</details>

<details>
<summary>backend/tests/test_requirement_chat.py: 6 test functions/methods</summary>

- [test_questions_are_answered_from_the_matching_requirements](../backend/tests/test_requirement_chat.py#L38)
- [test_questions_the_requirements_do_not_touch_go_to_the_document_chat](../backend/tests/test_requirement_chat.py#L60)
- [test_model_problems_are_reported](../backend/tests/test_requirement_chat.py#L79)
- [test_ask_is_private_and_for_requirement_projects_only](../backend/tests/test_requirement_chat.py#L90)
- [test_candidates_prefer_feature_names_and_shared_words](../backend/tests/test_requirement_chat.py#L101)
- [test_citations_are_matched_by_code_or_id](../backend/tests/test_requirement_chat.py#L113)

</details>

<details>
<summary>backend/tests/test_requirement_export.py: 2 test functions/methods</summary>

- [test_requirements_and_relations_can_be_exported](../backend/tests/test_requirement_export.py#L35)
- [test_export_is_private_and_validated](../backend/tests/test_requirement_export.py#L73)

</details>

<details>
<summary>backend/tests/test_requirement_links.py: 16 test functions/methods</summary>

- [test_relations_are_found_across_files_once_the_project_is_idle](../backend/tests/test_requirement_links.py#L60)
- [test_relations_can_be_rechecked_and_go_when_a_document_takes_its_requirements_with_it](../backend/tests/test_requirement_links.py#L82)
- [test_a_contradiction_can_be_decided_and_the_decision_survives_a_recheck](../backend/tests/test_requirement_links.py#L108)
- [test_similar_wording_suggests_requirements_that_are_not_linked_yet](../backend/tests/test_requirement_links.py#L151)
- [test_open_relations_of_a_superseded_requirement_are_set_aside_with_it](../backend/tests/test_requirement_links.py#L169)
- [test_model_problems_are_reported_and_retried](../backend/tests/test_requirement_links.py#L197)
- [test_links_are_private_and_only_for_requirement_projects](../backend/tests/test_requirement_links.py#L218)
- [test_replies_are_cleaned_before_they_reach_the_database](../backend/tests/test_requirement_links.py#L230)
- [test_reconcile_marks_value_and_parameter_mismatches_even_when_one_is_stricter](../backend/tests/test_requirement_links.py#L247)
- [test_replies_that_are_not_link_json_are_rejected](../backend/tests/test_requirement_links.py#L263)
- [test_functional_requirements_are_not_compared_with_each_other](../backend/tests/test_requirement_links.py#L268)
- [test_confirmed_functional_requirements_are_not_queued_for_relation_analysis](../backend/tests/test_requirement_links.py#L280)
- [test_deterministic_keys_normalise_features_endpoints_and_metrics](../backend/tests/test_requirement_links.py#L297)
- [test_fr_rule_conflicts_are_deterministic](../backend/tests/test_requirement_links.py#L308)
- [test_forced_pairs_reach_rules_the_neighbour_cap_would_miss](../backend/tests/test_requirement_links.py#L319)
- [test_prompts_and_lexical_neighbours](../backend/tests/test_requirement_links.py#L343)

</details>

<details>
<summary>backend/tests/test_requirement_notes.py: 6 test functions/methods</summary>

- [test_a_note_is_checked_against_the_existing_requirements](../backend/tests/test_requirement_notes.py#L33)
- [test_a_note_can_be_rolled_back](../backend/tests/test_requirement_notes.py#L61)
- [test_notes_that_fit_are_kept_quietly_and_survive_file_deletion](../backend/tests/test_requirement_notes.py#L74)
- [test_a_note_is_saved_even_when_the_check_fails](../backend/tests/test_requirement_notes.py#L87)
- [test_notes_feed_the_requirement_chat](../backend/tests/test_requirement_notes.py#L98)
- [test_notes_are_validated_and_private](../backend/tests/test_requirement_notes.py#L110)

</details>

<details>
<summary>backend/tests/test_requirement_rules.py: 21 test functions/methods</summary>

- [test_new_functional_requirements_link_to_relevant_rules](../backend/tests/test_requirement_rules.py#L66)
- [test_global_rule_is_not_materialised_per_requirement](../backend/tests/test_requirement_rules.py#L81)
- [test_project_wide_rules_are_read_once_not_per_requirement](../backend/tests/test_requirement_rules.py#L92)
- [test_a_rule_that_becomes_scoped_loses_its_project_wide_edge](../backend/tests/test_requirement_rules.py#L114)
- [test_clearing_a_global_edge_keeps_a_human_decision](../backend/tests/test_requirement_rules.py#L127)
- [test_reverse_lookup_lists_functional_requirements](../backend/tests/test_requirement_rules.py#L143)
- [test_global_rule_reverse_lookup_has_no_functional_requirements](../backend/tests/test_requirement_rules.py#L158)
- [test_human_decision_survives_a_forced_rerun](../backend/tests/test_requirement_rules.py#L170)
- [test_a_dismissed_rule_can_be_switched_back_on](../backend/tests/test_requirement_rules.py#L202)
- [test_fr_and_its_rule_warn_when_values_disagree](../backend/tests/test_requirement_rules.py#L220)
- [test_a_semantic_fr_rule_conflict_comes_from_the_model](../backend/tests/test_requirement_rules.py#L243)
- [test_a_global_rule_can_be_ignored_for_one_fr_only](../backend/tests/test_requirement_rules.py#L278)
- [test_a_rule_can_be_deleted_from_the_whole_project](../backend/tests/test_requirement_rules.py#L308)
- [test_fr_rules_warn_about_disagreeing_rules](../backend/tests/test_requirement_rules.py#L324)
- [test_fr_rules_do_not_warn_about_duplicates_or_plain_refinements](../backend/tests/test_requirement_rules.py#L357)
- [test_analyse_endpoint_reports_completion](../backend/tests/test_requirement_rules.py#L379)
- [test_matching_is_rejected_for_non_requirement_projects](../backend/tests/test_requirement_rules.py#L391)
- [test_rule_scope_is_asked_in_one_batch](../backend/tests/test_requirement_rules.py#L397)
- [test_recall_reserves_slots_for_every_rule_kind](../backend/tests/test_requirement_rules.py#L411)
- [test_a_scope_verdict_that_is_missing_or_odd_counts_as_scoped](../backend/tests/test_requirement_rules.py#L438)
- [test_a_forced_rerun_drops_edges_the_model_no_longer_finds](../backend/tests/test_requirement_rules.py#L457)

</details>

<details>
<summary>backend/tests/test_requirement_wording.py: 2 test functions/methods</summary>

- [test_rules_flag_vague_unmeasured_weak_compound_and_passive_wording](../backend/tests/test_requirement_wording.py#L43)
- [test_inline_hints_are_served_with_the_requirements](../backend/tests/test_requirement_wording.py#L58)

</details>

<details>
<summary>backend/tests/test_requirements.py: 15 test functions/methods</summary>

- [test_requirement_projects_draft_functional_requirements_and_keep_the_rules](../backend/tests/test_requirements.py#L57)
- [test_other_modes_do_not_extract_requirements](../backend/tests/test_requirements.py#L84)
- [test_passages_are_served_and_private](../backend/tests/test_requirements.py#L101)
- [test_failed_extraction_marks_the_file_and_retry_recovers](../backend/tests/test_requirements.py#L121)
- [test_analyse_runs_the_files_that_have_no_requirements](../backend/tests/test_requirements.py#L143)
- [test_deleting_a_file_keeps_what_it_extracted_unless_asked](../backend/tests/test_requirements.py#L172)
- [test_deleting_a_file_can_take_its_requirements_with_it](../backend/tests/test_requirements.py#L194)
- [test_deleting_a_file_can_keep_frs_while_taking_the_rules](../backend/tests/test_requirements.py#L208)
- [test_replies_are_cleaned_before_they_reach_the_database](../backend/tests/test_requirements.py#L218)
- [test_replies_that_are_not_requirement_json_are_rejected](../backend/tests/test_requirements.py#L238)
- [test_a_supporting_document_never_yields_functional_requirements](../backend/tests/test_requirements.py#L243)
- [test_the_supporting_channel_keeps_functional_requirements_out](../backend/tests/test_requirements.py#L255)
- [test_a_file_moves_between_channels_by_delete_and_re_upload](../backend/tests/test_requirements.py#L267)
- [test_an_unknown_channel_is_rejected](../backend/tests/test_requirements.py#L285)
- [test_channels_only_apply_to_requirement_projects](../backend/tests/test_requirements.py#L297)

</details>

<details>
<summary>backend/tests/test_retrieval.py: 4 test functions/methods</summary>

- [test_extractive_summary](../backend/tests/test_retrieval.py#L6)
- [test_retrieval_requires_auth](../backend/tests/test_retrieval.py#L18)
- [test_retrieval_nonexistent_project](../backend/tests/test_retrieval.py#L23)
- [test_hybrid_retrieval_with_document_summary](../backend/tests/test_retrieval.py#L28)

</details>

<details>
<summary>backend/tests/test_review.py: 5 test functions/methods</summary>

- [test_wrong_answers_are_explained_from_the_passages](../backend/tests/test_review.py#L36)
- [test_explanations_are_reused_until_there_are_new_answers](../backend/tests/test_review.py#L63)
- [test_explanations_need_wrong_answers_and_a_working_model](../backend/tests/test_review.py#L84)
- [test_explanations_are_private_to_the_owner](../backend/tests/test_review.py#L104)
- [test_prompts_describe_each_wrong_answer](../backend/tests/test_review.py#L121)

</details>

<details>
<summary>backend/tests/test_settings.py: 6 test functions/methods</summary>

- [test_settings_starts_with_defaults](../backend/tests/test_settings.py#L7)
- [test_update_settings](../backend/tests/test_settings.py#L19)
- [test_update_settings_invalid_dimension](../backend/tests/test_settings.py#L47)
- [test_test_embedding_ollama_mocked_success](../backend/tests/test_settings.py#L60)
- [test_test_embedding_connection_refused](../backend/tests/test_settings.py#L94)
- [test_test_chat_ollama_mocked](../backend/tests/test_settings.py#L111)

</details>

<details>
<summary>backend/tests/test_storage.py: 12 test functions/methods</summary>

- [test_uploads_fail_clearly_while_storage_is_down](../backend/tests/test_storage.py#L50)
- [test_storage_is_tried_again_after_the_wait](../backend/tests/test_storage.py#L64)
- [test_uploads_work_again_once_storage_is_back](../backend/tests/test_storage.py#L74)
- [test_downloads_report_a_storage_outage](../backend/tests/test_storage.py#L87)
- [test_processing_explains_a_storage_outage](../backend/tests/test_storage.py#L98)
- [test_files_can_be_removed_while_storage_is_down](../backend/tests/test_storage.py#L114)
- [test_health_includes_storage](../backend/tests/test_storage.py#L123)
- [test_health_shows_a_storage_outage](../backend/tests/test_storage.py#L127)
- [test_local_storage_keeps_files_in_its_folder](../backend/tests/test_storage.py#L134)
- [test_local_storage_refuses_keys_outside_its_folder](../backend/tests/test_storage.py#L147)
- [test_s3_storage_does_not_read_from_local_disk](../backend/tests/test_storage.py#L156)
- [test_unknown_storage_backends_are_rejected](../backend/tests/test_storage.py#L166)

</details>

<details>
<summary>backend/tests/test_study.py: 27 test functions/methods</summary>

- [test_generated_flashcards_cite_their_passages](../backend/tests/test_study.py#L61)
- [test_unsupported_items_are_dropped_and_reported](../backend/tests/test_study.py#L85)
- [test_items_stay_unverified_when_the_check_cannot_run](../backend/tests/test_study.py#L107)
- [test_quiz_answers_stay_hidden_until_checked](../backend/tests/test_study.py#L126)
- [test_flashcard_ratings_count_good_and_easy_as_correct](../backend/tests/test_study.py#L149)
- [test_attempts_are_validated_for_their_kind](../backend/tests/test_study.py#L161)
- [test_generation_covers_the_least_practised_concepts_first](../backend/tests/test_study.py#L175)
- [test_generation_turns_to_weak_concepts_first](../backend/tests/test_study.py#L194)
- [test_explicit_concepts_split_the_requested_count](../backend/tests/test_study.py#L210)
- [test_ids_beyond_the_database_range_are_rejected](../backend/tests/test_study.py#L222)
- [test_generation_needs_a_configured_chat_model](../backend/tests/test_study.py#L235)
- [test_generation_explains_when_there_is_nothing_to_study](../backend/tests/test_study.py#L256)
- [test_model_problems_are_reported_not_hidden](../backend/tests/test_study.py#L265)
- [test_items_can_be_starred_and_kept_as_mistakes](../backend/tests/test_study.py#L288)
- [test_study_data_is_private_to_the_owner](../backend/tests/test_study.py#L310)
- [test_items_can_be_removed_with_their_attempts](../backend/tests/test_study.py#L325)
- [test_progress_tracks_mastery_per_concept](../backend/tests/test_study.py#L338)
- [test_deleting_a_file_removes_items_built_only_on_it](../backend/tests/test_study.py#L361)
- [test_prompts_carry_passages_and_existing_items](../backend/tests/test_study.py#L401)
- [test_flashcard_replies_are_filtered_and_deduplicated](../backend/tests/test_study.py#L411)
- [test_quiz_replies_need_distinct_options_and_a_valid_answer](../backend/tests/test_study.py#L432)
- [test_replies_without_study_json_are_rejected](../backend/tests/test_study.py#L453)
- [test_concepts_are_batched_by_passage_size](../backend/tests/test_study.py#L458)
- [test_public_payloads_hide_quiz_answers_only](../backend/tests/test_study.py#L468)
- [test_grading_follows_the_item_kind](../backend/tests/test_study.py#L474)
- [test_quiz_review_evidence_is_scoped_bounded_and_includes_later_success](../backend/tests/test_study.py#L488)
- [test_mistake_history_combines_sources_and_keeps_independent_status](../backend/tests/test_study.py#L512)

</details>

<details>
<summary>backend/unit_tests/agents_tests.py: 60 test functions/methods</summary>

- [AgentGraphTests.test_disabled_fulltext_tools_are_not_offered](../backend/unit_tests/agents_tests.py#L61)
- [AgentGraphTests.test_same_failed_tool_is_not_executed_twice_and_loop_finishes](../backend/unit_tests/agents_tests.py#L75)
- [AgentGraphTests.test_changed_arguments_can_recover_after_a_tool_error](../backend/unit_tests/agents_tests.py#L92)
- [AgentGraphTests.test_duplicate_search_and_read_keep_one_complete_passage](../backend/unit_tests/agents_tests.py#L103)
- [AgentGraphTests.test_retrieval_admits_whole_passages_and_reports_omissions](../backend/unit_tests/agents_tests.py#L128)
- [AgentGraphTests.test_new_tool_evidence_cannot_overflow_the_next_model_call](../backend/unit_tests/agents_tests.py#L151)
- [AgentGraphTests.test_cached_evidence_still_checks_document_version](../backend/unit_tests/agents_tests.py#L170)
- [AgentGraphTests.test_agent_can_increase_and_decrease_retrieval_after_initial_five](../backend/unit_tests/agents_tests.py#L181)
- [AgentGraphTests.test_search_then_read_preserves_retrieval_score](../backend/unit_tests/agents_tests.py#L194)
- [AgentGraphTests.test_read_without_search_does_not_invent_score](../backend/unit_tests/agents_tests.py#L210)
- [AgentGraphTests.test_expert_allowlists_resolve_to_exact_tool_sets](../backend/unit_tests/agents_tests.py#L216)
- [AgentGraphTests.test_invalid_expert_tool_registration_fails_before_execution](../backend/unit_tests/agents_tests.py#L227)
- [AgentGraphTests.test_real_graph_calls_tool_and_uses_observation](../backend/unit_tests/agents_tests.py#L236)
- [AgentGraphTests.test_basic_cannot_call_academic_tool](../backend/unit_tests/agents_tests.py#L247)
- [AgentGraphTests.test_model_cannot_inject_user_or_project_id](../backend/unit_tests/agents_tests.py#L255)
- [AgentGraphTests.test_round_and_tool_caps](../backend/unit_tests/agents_tests.py#L262)
- [AgentGraphTests.test_oversized_result_is_not_silently_truncated_or_cited](../backend/unit_tests/agents_tests.py#L270)
- [AgentGraphTests.test_context_and_cumulative_budgets](../backend/unit_tests/agents_tests.py#L280)
- [AgentGraphTests.test_cross_project_document_is_rejected_before_read](../backend/unit_tests/agents_tests.py#L289)
- [AgentGraphTests.test_deleted_or_changed_sources_reject_answer](../backend/unit_tests/agents_tests.py#L297)
- [AgentGraphTests.test_changed_passage_rejects_answer](../backend/unit_tests/agents_tests.py#L307)
- [AgentGraphTests.test_review_attempts_include_recovery_and_are_read_only](../backend/unit_tests/agents_tests.py#L314)
- [AgentGraphTests.test_review_attempts_reject_inaccessible_concept_before_reading](../backend/unit_tests/agents_tests.py#L329)
- [AgentGraphTests.test_review_tool_is_academic_only_and_bounded](../backend/unit_tests/agents_tests.py#L338)
- [AgentGraphTests.test_progress_uses_actual_recent_attempts](../backend/unit_tests/agents_tests.py#L354)
- [AgentGraphTests.test_draft_filters_unverified_and_does_not_save](../backend/unit_tests/agents_tests.py#L364)
- [AgentGraphTests.test_study_existing_write_wrapper_still_saves](../backend/unit_tests/agents_tests.py#L381)
- [ProtocolTests.test_online_and_ollama_tool_calls](../backend/unit_tests/agents_tests.py#L391)
- [ProtocolTests.test_malformed_truncated_and_duplicate_calls](../backend/unit_tests/agents_tests.py#L401)
- [AgentHttpTests.test_expansion_endpoint_is_separate_and_marks_general_knowledge](../backend/unit_tests/agents_tests.py#L415)
- [AgentHttpTests.test_expansion_requires_access_and_nonempty_input](../backend/unit_tests/agents_tests.py#L424)
- [AgentHttpTests.test_retrieval_precedes_first_model_answer_for_both_experts](../backend/unit_tests/agents_tests.py#L456)
- [AgentHttpTests.test_required_retrieval_failure_prevents_generation](../backend/unit_tests/agents_tests.py#L475)
- [AgentHttpTests.test_oversized_required_evidence_prevents_generation](../backend/unit_tests/agents_tests.py#L482)
- [AgentHttpTests.test_empty_retrieval_is_passed_to_model_without_fabricated_sources](../backend/unit_tests/agents_tests.py#L489)
- [AgentHttpTests.test_streamed_progress_includes_rag_tools_validation_and_answer](../backend/unit_tests/agents_tests.py#L500)
- [AgentHttpTests.test_streamed_retrieval_failure_has_no_successful_answer](../backend/unit_tests/agents_tests.py#L522)
- [AgentHttpTests.test_stream_requires_project_access_before_starting](../backend/unit_tests/agents_tests.py#L533)
- [AgentHttpTests.test_real_http_agent_loop_and_client_system_demotion](../backend/unit_tests/agents_tests.py#L540)
- [AgentHttpTests.test_academic_dispatch_and_sources](../backend/unit_tests/agents_tests.py#L562)
- [AgentHttpTests.test_expansion_once_before_retrieval_preserves_original_question_over_http](../backend/unit_tests/agents_tests.py#L575)
- [AgentHttpTests.test_invalid_expansion_falls_back_without_retry_over_http](../backend/unit_tests/agents_tests.py#L612)
- [AgentHttpTests.test_grader_http_followup_rechecks_new_evidence_and_streams_english_progress](../backend/unit_tests/agents_tests.py#L632)
- [AgentHttpTests.test_verification_over_real_transport_returns_structured_report](../backend/unit_tests/agents_tests.py#L681)
- [AgentHttpTests.test_verifier_provider_error_is_streamed_without_retry_or_losing_answer](../backend/unit_tests/agents_tests.py#L710)
- [AgentHttpTests.test_revision_replaces_draft_in_json_and_streamed_response](../backend/unit_tests/agents_tests.py#L740)
- [AgentHttpTests.test_verification_can_be_switched_off_for_ablation_runs](../backend/unit_tests/agents_tests.py#L775)
- [AgentHttpTests.test_explicit_rollback_and_other_experts](../backend/unit_tests/agents_tests.py#L789)
- [AgentHttpTests.test_agent_errors_are_not_success_or_silent_fallback](../backend/unit_tests/agents_tests.py#L798)
- [PhaseBudgetTests.test_oversized_tool_batch_finishes_with_existing_evidence](../backend/unit_tests/agents_tests.py#L807)
- [PhaseBudgetTests.test_tool_batch_at_limit_executes_then_answers](../backend/unit_tests/agents_tests.py#L838)
- [PhaseBudgetTests.test_exploration_preserves_answer_and_review_capacity](../backend/unit_tests/agents_tests.py#L854)
- [PhaseBudgetTests.test_low_budget_finishes_graph_without_another_tool_decision](../backend/unit_tests/agents_tests.py#L865)
- [PhaseBudgetTests.test_time_reserved_and_phase_restored_after_failure](../backend/unit_tests/agents_tests.py#L878)
- [PhaseBudgetTests.test_nested_model_budget_exhaustion_still_allows_answer_and_review](../backend/unit_tests/agents_tests.py#L891)
- [PhaseBudgetTests.test_usage_refunds_only_valid_reported_output](../backend/unit_tests/agents_tests.py#L912)
- [PhaseBudgetTests.test_environment_stage_overrides_and_validation](../backend/unit_tests/agents_tests.py#L930)
- [AdmissionTransportTests.test_worker_transport_settles_usage_and_restores_context](../backend/unit_tests/agents_tests.py#L947)
- [AdmissionTransportTests.test_progress_arrives_before_completion_and_disconnect_joins_worker](../backend/unit_tests/agents_tests.py#L976)
- [AdmissionTransportTests.test_nested_calls_are_charged_and_cancelled](../backend/unit_tests/agents_tests.py#L995)

</details>

<details>
<summary>backend/unit_tests/test_adaptive_chunker.py: 16 test functions/methods</summary>

- [TokenAndLanguageTests.test_approx_token_count_and_language_detection](../backend/unit_tests/test_adaptive_chunker.py#L52)
- [FenceAndProtectedSpanTests.test_heading_scans_respect_code_fences](../backend/unit_tests/test_adaptive_chunker.py#L86)
- [FenceAndProtectedSpanTests.test_invalid_fence_openers_do_not_hide_headings](../backend/unit_tests/test_adaptive_chunker.py#L111)
- [FenceAndProtectedSpanTests.test_ocr_stray_bracket_does_not_swallow_document](../backend/unit_tests/test_adaptive_chunker.py#L119)
- [FenceAndProtectedSpanTests.test_single_line_links_and_images_protected_multiline_unprotected](../backend/unit_tests/test_adaptive_chunker.py#L139)
- [FenceAndProtectedSpanTests.test_unwrap_linked_images_and_extract_image_refs](../backend/unit_tests/test_adaptive_chunker.py#L152)
- [OverlapAndTableHeaderTests.test_semantic_overlap_priority_and_strict_bound](../backend/unit_tests/test_adaptive_chunker.py#L166)
- [OverlapAndTableHeaderTests.test_table_header_tracking_and_lossless_restoration](../backend/unit_tests/test_adaptive_chunker.py#L187)
- [OverlapAndTableHeaderTests.test_two_tables_with_different_column_counts_do_not_bleed_headers](../backend/unit_tests/test_adaptive_chunker.py#L215)
- [AdaptiveTierAndParentChildTests.test_tier1_heading_breadcrumbs_and_deep_subheadings](../backend/unit_tests/test_adaptive_chunker.py#L232)
- [AdaptiveTierAndParentChildTests.test_tier2_heuristic_srs_and_chapter_splitting_with_overlap](../backend/unit_tests/test_adaptive_chunker.py#L260)
- [AdaptiveTierAndParentChildTests.test_parent_child_offsets_with_synthetic_table_headers](../backend/unit_tests/test_adaptive_chunker.py#L280)
- [PipelineCompatibilityTests.test_chunk_markdown_service_and_chonkie_alias](../backend/unit_tests/test_adaptive_chunker.py#L295)
- [PipelineCompatibilityTests.test_fulltext_locate_and_validate_with_overlap_and_split_tables](../backend/unit_tests/test_adaptive_chunker.py#L330)
- [PipelineCompatibilityTests.test_upload_pipeline_embeds_context_header_but_stores_verbatim_content](../backend/unit_tests/test_adaptive_chunker.py#L380)
- [PipelineCompatibilityTests.test_upload_pipeline_incorporates_chunk_summaries](../backend/unit_tests/test_adaptive_chunker.py#L432)

</details>

<details>
<summary>backend/unit_tests/test_concept_model_limits.py: 2 test functions/methods</summary>

- [ConceptModelLimitsTests.test_concept_requests_set_budgets_without_forcing_json_mode](../backend/unit_tests/test_concept_model_limits.py#L11)
- [ConceptModelLimitsTests.test_truncated_concept_output_is_not_accepted](../backend/unit_tests/test_concept_model_limits.py#L26)

</details>

<details>
<summary>backend/unit_tests/test_contextual_index.py: 11 test functions/methods</summary>

- [ContextualIndexTests.test_input_format_and_empty_context](../backend/unit_tests/test_contextual_index.py#L30)
- [ContextualIndexTests.test_upload_and_rebuild_send_identical_text](../backend/unit_tests/test_contextual_index.py#L36)
- [ContextualIndexTests.test_invalid_or_partial_generation_does_not_write](../backend/unit_tests/test_contextual_index.py#L59)
- [ContextualIndexTests.test_mixed_dimensions_do_not_write](../backend/unit_tests/test_contextual_index.py#L66)
- [ContextualIndexTests.test_transport_exception_does_not_write](../backend/unit_tests/test_contextual_index.py#L73)
- [ContextualIndexTests.test_empty_index_is_not_reported_current](../backend/unit_tests/test_contextual_index.py#L79)
- [ContextualIndexTests.test_upload_rejects_mixed_dimensions_before_writing](../backend/unit_tests/test_contextual_index.py#L83)
- [ContextualIndexTests.test_retrieval_passes_model_identity_and_rejects_invalid_vector](../backend/unit_tests/test_contextual_index.py#L87)
- [ContextualIndexTests.test_settings_change_does_not_write](../backend/unit_tests/test_contextual_index.py#L99)
- [ContextualIndexTests.test_status_requires_matching_input_and_profile](../backend/unit_tests/test_contextual_index.py#L106)
- [ContextualIndexTests.test_index_http_routes_and_errors](../backend/unit_tests/test_contextual_index.py#L114)

</details>

<details>
<summary>backend/unit_tests/test_contextual_index_postgres.py: 1 test functions/methods</summary>

- [ContextualPostgresTests.test_atomic_replacement_and_context_change](../backend/unit_tests/test_contextual_index_postgres.py#L13)

</details>

<details>
<summary>backend/unit_tests/test_document_chat.py: 58 test functions/methods</summary>

- [ChatTests.test_fulltext_entire_tail_one_answer_call_real_sources](../backend/unit_tests/test_document_chat.py#L68)
- [ChatTests.test_direct_generation_failure_has_no_success_response](../backend/unit_tests/test_document_chat.py#L80)
- [ChatTests.test_legacy_response_without_path_is_valid](../backend/unit_tests/test_document_chat.py#L85)
- [ChatTests.test_analysis_uses_same_single_fulltext_call](../backend/unit_tests/test_document_chat.py#L91)
- [ChatTests.test_disabled_no_new_config_or_model](../backend/unit_tests/test_document_chat.py#L96)
- [ChatTests.test_missing_profile_local_rag_remains_available_with_explicit_error](../backend/unit_tests/test_document_chat.py#L102)
- [ChatTests.test_local_scoped_filter_passed_before_retrieval](../backend/unit_tests/test_document_chat.py#L110)
- [ChatTests.test_local_project_compatible_top_k_and_mode](../backend/unit_tests/test_document_chat.py#L116)
- [ChatTests.test_clarification_falls_back_to_project_retrieval](../backend/unit_tests/test_document_chat.py#L123)
- [ChatTests.test_multiple_files_answer_from_passages_with_a_notice](../backend/unit_tests/test_document_chat.py#L131)
- [ChatTests.test_explicit_name_cannot_be_dropped](../backend/unit_tests/test_document_chat.py#L141)
- [ChatTests.test_forged_file_id_denied](../backend/unit_tests/test_document_chat.py#L146)
- [ChatTests.test_project_permission_denied_before_routing](../backend/unit_tests/test_document_chat.py#L153)
- [ChatTests.test_changed_file_permission_denied_before_fulltext](../backend/unit_tests/test_document_chat.py#L159)
- [ChatTests.test_wrong_project_denied](../backend/unit_tests/test_document_chat.py#L165)
- [ChatTests.test_processing_and_failed_states_denied](../backend/unit_tests/test_document_chat.py#L170)
- [ChatTests.test_old_file_no_implicit_preprocessing](../backend/unit_tests/test_document_chat.py#L178)
- [ChatTests.test_fulltext_flag_off_does_not_break_local_rag](../backend/unit_tests/test_document_chat.py#L183)
- [ChatTests.test_partial_unknown_conversion_rejected](../backend/unit_tests/test_document_chat.py#L188)
- [ChatTests.test_hash_corruption_rejected](../backend/unit_tests/test_document_chat.py#L197)
- [ChatTests.test_invalid_source_ranges_rejected](../backend/unit_tests/test_document_chat.py#L203)
- [ChatTests.test_version_change_during_answer_discards_answer](../backend/unit_tests/test_document_chat.py#L208)
- [ChatTests.test_removed_permission_after_answer_discards_answer](../backend/unit_tests/test_document_chat.py#L213)
- [ChatTests.test_oversized_fulltext_no_answer_call_or_truncation](../backend/unit_tests/test_document_chat.py#L218)
- [ChatTests.test_oversized_catalog_no_model](../backend/unit_tests/test_document_chat.py#L229)
- [ChatTests.test_history_is_data_and_not_silently_truncated](../backend/unit_tests/test_document_chat.py#L234)
- [BudgetTransportTests.test_budget_boundary_and_multilingual_bytes](../backend/unit_tests/test_document_chat.py#L255)
- [BudgetTransportTests.test_budget_blocks_before_http](../backend/unit_tests/test_document_chat.py#L262)
- [BudgetTransportTests.test_ollama_output_context_and_timeout_independent](../backend/unit_tests/test_document_chat.py#L266)
- [BudgetTransportTests.test_ollama_length_or_missing_reason_rejected](../backend/unit_tests/test_document_chat.py#L275)
- [BudgetTransportTests.test_openai_stop_and_length](../backend/unit_tests/test_document_chat.py#L281)
- [BudgetTransportTests.test_missing_api_key_error](../backend/unit_tests/test_document_chat.py#L292)
- [BudgetTransportTests.test_network_timeout_is_explicit](../backend/unit_tests/test_document_chat.py#L297)
- [BudgetTransportTests.test_empty_and_invalid_provider_reply_rejected](../backend/unit_tests/test_document_chat.py#L302)
- [BudgetTransportTests.test_total_deadline_discards_late_response](../backend/unit_tests/test_document_chat.py#L308)
- [BudgetTransportTests.test_generation_slot_busy_is_bounded](../backend/unit_tests/test_document_chat.py#L314)
- [BudgetTransportTests.test_invalid_config_rejected](../backend/unit_tests/test_document_chat.py#L322)
- [BudgetTransportTests.test_route_contract_rejects_fences_extra_keys_bool_ids](../backend/unit_tests/test_document_chat.py#L328)
- [PersistenceTests.test_hash_exact_utf8](../backend/unit_tests/test_document_chat.py#L336)
- [PersistenceTests.test_ranges_repeated_text_and_tail](../backend/unit_tests/test_document_chat.py#L340)
- [PersistenceTests.test_save_exact_text_metadata_version_and_ranges](../backend/unit_tests/test_document_chat.py#L347)
- [PersistenceTests.test_fulltext_sql_authorization](../backend/unit_tests/test_document_chat.py#L360)
- [PersistenceTests.test_docling_partial_persisted_as_partial](../backend/unit_tests/test_document_chat.py#L369)
- [PersistenceTests.test_original_storage_roundtrip_and_traversal_guard](../backend/unit_tests/test_document_chat.py#L374)
- [PersistenceTests.test_upload_pipeline_persists_before_summary_without_extra_generation](../backend/unit_tests/test_document_chat.py#L387)
- [PersistenceTests.test_fulltext_storage_failure_marks_upload_failed](../backend/unit_tests/test_document_chat.py#L412)
- [PersistenceTests.test_scoped_native_sql_filters_before_order_limit](../backend/unit_tests/test_document_chat.py#L423)
- [PersistenceTests.test_scoped_fallback_never_uses_out_of_scope_chunks](../backend/unit_tests/test_document_chat.py#L436)
- [PersistenceTests.test_retry_invalidates_fulltext_without_reprocessing_in_chat](../backend/unit_tests/test_document_chat.py#L447)
- [PersistenceTests.test_retry_works_before_new_table_exists](../backend/unit_tests/test_document_chat.py#L457)
- [PersistenceTests.test_original_s3_backend_does_not_receive_normalized_text](../backend/unit_tests/test_document_chat.py#L465)
- [PersistenceTests.test_local_rag_keeps_retrieval_and_uses_bounded_transport](../backend/unit_tests/test_document_chat.py#L473)
- [PersistenceTests.test_empty_scope_does_not_query](../backend/unit_tests/test_document_chat.py#L486)
- [PersistenceTests.test_chat_request_unchanged_and_score_nullable](../backend/unit_tests/test_document_chat.py#L491)
- [HttpCompatibilityTests.test_chat_still_requires_cookie_auth](../backend/unit_tests/test_document_chat.py#L511)
- [HttpCompatibilityTests.test_original_request_and_response_with_nullable_fulltext_score](../backend/unit_tests/test_document_chat.py#L515)
- [HttpCompatibilityTests.test_api_rejects_other_project](../backend/unit_tests/test_document_chat.py#L525)
- [HttpCompatibilityTests.test_stopping_error_stays_http_error_not_successful_answer](../backend/unit_tests/test_document_chat.py#L532)

</details>

<details>
<summary>backend/unit_tests/test_document_repositories.py: 5 test functions/methods</summary>

- [DocumentRepositoryTests.test_facade_binds_current_connection_factory](../backend/unit_tests/test_document_repositories.py#L10)
- [DocumentRepositoryTests.test_delete_hooks_receive_the_same_transaction](../backend/unit_tests/test_document_repositories.py#L16)
- [DocumentRepositoryTests.test_delete_hook_failure_exits_transaction_as_failure](../backend/unit_tests/test_document_repositories.py#L30)
- [DocumentRepositoryTests.test_invalid_chunk_batch_does_not_open_connection](../backend/unit_tests/test_document_repositories.py#L43)
- [DocumentRepositoryTests.test_index_facade_preserves_snapshot_and_profile](../backend/unit_tests/test_document_repositories.py#L49)

</details>

<details>
<summary>backend/unit_tests/test_embedding_index.py: 10 test functions/methods</summary>

- [EmbeddingIndexTests.test_identity_detects_same_dimension_different_models_and_endpoints](../backend/unit_tests/test_embedding_index.py#L18)
- [EmbeddingIndexTests.test_invalid_vectors_are_rejected](../backend/unit_tests/test_embedding_index.py#L26)
- [EmbeddingIndexTests.test_complete_rebuild_preserves_chunk_identities](../backend/unit_tests/test_embedding_index.py#L44)
- [EmbeddingIndexTests.test_failed_or_mixed_dimension_batch_never_writes](../backend/unit_tests/test_embedding_index.py#L52)
- [EmbeddingIndexTests.test_settings_change_never_commits_stale_generation](../backend/unit_tests/test_embedding_index.py#L60)
- [EmbeddingIndexTests.test_deleted_or_other_project_document_is_rejected](../backend/unit_tests/test_embedding_index.py#L67)
- [EmbeddingIndexTests.test_unknown_legacy_profile_requires_rebuild](../backend/unit_tests/test_embedding_index.py#L72)
- [EmbeddingIndexTests.test_mismatch_blocks_dense_but_keeps_sparse](../backend/unit_tests/test_embedding_index.py#L81)
- [EmbeddingIndexTests.test_dense_only_mismatch_is_failure_not_empty](../backend/unit_tests/test_embedding_index.py#L96)
- [EmbeddingIndexTests.test_stale_document_blocks_atomic_update](../backend/unit_tests/test_embedding_index.py#L105)

</details>

<details>
<summary>backend/unit_tests/test_embedding_index_postgres.py: 1 test functions/methods</summary>

- [EmbeddingPostgresTests.test_mixed_dimensions_scope_and_atomic_rebuild](../backend/unit_tests/test_embedding_index_postgres.py#L15)

</details>

<details>
<summary>backend/unit_tests/test_hierarchy.py: 18 test functions/methods</summary>

- [StructureTests.test_lossless_generic_structures_and_tail](../backend/unit_tests/test_hierarchy.py#L15)
- [StructureTests.test_limits_do_not_drop_tail](../backend/unit_tests/test_hierarchy.py#L32)
- [HierarchyTests.test_tail_and_cross_group_exception_and_final](../backend/unit_tests/test_hierarchy.py#L55)
- [HierarchyTests.test_partial_failure_no_final](../backend/unit_tests/test_hierarchy.py#L69)
- [HierarchyTests.test_permission_or_version_failure_before_model](../backend/unit_tests/test_hierarchy.py#L75)
- [HierarchyTests.test_plan_cap_rejects_before_calls](../backend/unit_tests/test_hierarchy.py#L82)
- [HierarchyTests.test_readback_requires_literal_basis](../backend/unit_tests/test_hierarchy.py#L89)
- [HierarchyTests.test_budget_caps_and_time_reserve](../backend/unit_tests/test_hierarchy.py#L95)
- [HierarchyTests.test_invalid_notes_fail_closed](../backend/unit_tests/test_hierarchy.py#L105)
- [HierarchyTests.test_merge_progress_and_final_fit_exemption](../backend/unit_tests/test_hierarchy.py#L111)
- [CancellationTests.test_disconnect_cancels_and_joins_model](../backend/unit_tests/test_hierarchy.py#L132)
- [CancellationTests.test_deadline_cancels_and_joins_model](../backend/unit_tests/test_hierarchy.py#L150)
- [CancellationTests.test_stop_reasons](../backend/unit_tests/test_hierarchy.py#L162)
- [AsyncHttpTests.test_http_payload_and_finish_reason](../backend/unit_tests/test_hierarchy.py#L170)
- [AsyncHttpTests.test_stream_timeout_closes_response_and_releases_slot](../backend/unit_tests/test_hierarchy.py#L185)
- [AsyncHttpTests.test_concurrency_slot_is_shared_across_requests](../backend/unit_tests/test_hierarchy.py#L201)
- [IntegrationTests.test_hierarchy_entry_and_legacy_paths](../backend/unit_tests/test_hierarchy.py#L222)
- [DatabaseCancellationTests.test_connection_registration_and_cancel](../backend/unit_tests/test_hierarchy.py#L273)

</details>

<details>
<summary>backend/unit_tests/test_ingestion_service.py: 3 test functions/methods</summary>

- [IngestionOrchestrationTests.test_background_runs_processing_then_project_analysis](../backend/unit_tests/test_ingestion_service.py#L9)
- [IngestionOrchestrationTests.test_unexpected_failure_marks_only_this_document_before_post_analysis](../backend/unit_tests/test_ingestion_service.py#L18)
- [IngestionOrchestrationTests.test_startup_recovers_interrupted_documents](../backend/unit_tests/test_ingestion_service.py#L29)

</details>

<details>
<summary>backend/unit_tests/test_knowledge_expansion.py: 3 test functions/methods</summary>

- [ExpansionTests.test_general_knowledge_uses_question_and_answer_with_no_retrieval_or_verification](../backend/unit_tests/test_knowledge_expansion.py#L9)
- [ExpansionTests.test_access_revocation_does_not_return_generated_content](../backend/unit_tests/test_knowledge_expansion.py#L23)
- [ExpansionTests.test_no_access_prevents_model_call](../backend/unit_tests/test_knowledge_expansion.py#L31)

</details>

<details>
<summary>backend/unit_tests/test_model_diagnostics.py: 8 test functions/methods</summary>

- [DiagnosticTests.test_invalid_endpoint_returns_diagnostic_failure](../backend/unit_tests/test_model_diagnostics.py#L16)
- [DiagnosticTests.test_tags_uses_get_without_body](../backend/unit_tests/test_model_diagnostics.py#L22)
- [DiagnosticTests.test_chat_rejects_empty_and_malformed_replies](../backend/unit_tests/test_model_diagnostics.py#L29)
- [DiagnosticTests.test_embedding_rejects_invalid_vectors](../backend/unit_tests/test_model_diagnostics.py#L36)
- [DiagnosticTests.test_http_failure_is_safe_and_does_not_retry_rate_limits](../backend/unit_tests/test_model_diagnostics.py#L42)
- [DiagnosticTests.test_ollama_fallback_reports_actual_endpoint_and_dimension](../backend/unit_tests/test_model_diagnostics.py#L52)
- [DiagnosticTests.test_cancellation_propagates](../backend/unit_tests/test_model_diagnostics.py#L62)
- [DiagnosticTests.test_legacy_rag_uses_transport](../backend/unit_tests/test_model_diagnostics.py#L67)

</details>

<details>
<summary>backend/unit_tests/test_model_failures.py: 6 test functions/methods</summary>

- [ResponseFailureTests.test_distinguishes_envelope_failures_without_accepting_partial_reviews](../backend/unit_tests/test_model_failures.py#L21)
- [ResponseFailureTests.test_online_metadata_reads_actual_message_without_logging_content](../backend/unit_tests/test_model_failures.py#L39)
- [ResponseFailureTests.test_valid_online_and_ollama_completions_remain_accepted](../backend/unit_tests/test_model_failures.py#L50)
- [TransportFailureTests.test_no_tools_request_omits_tools_but_keeps_raw_response_mode](../backend/unit_tests/test_model_failures.py#L63)
- [TransportFailureTests.test_http_and_body_errors_have_safe_distinct_codes](../backend/unit_tests/test_model_failures.py#L75)
- [TransportFailureTests.test_timeout_and_connection_error_are_distinguished](../backend/unit_tests/test_model_failures.py#L91)

</details>

<details>
<summary>backend/unit_tests/test_model_transport.py: 7 test functions/methods</summary>

- [SyncTransportTests.test_provider_body_is_not_exposed](../backend/unit_tests/test_model_transport.py#L18)
- [SyncTransportTests.test_size_and_payload_validation](../backend/unit_tests/test_model_transport.py#L27)
- [SyncTransportTests.test_embedding_cancellation_does_not_retry_or_become_empty](../backend/unit_tests/test_model_transport.py#L34)
- [SyncTransportTests.test_summary_fallback_is_limited_to_validation_errors](../backend/unit_tests/test_model_transport.py#L43)
- [AsyncTransportTests.test_get_uses_request_scoped_transport_without_body](../backend/unit_tests/test_model_transport.py#L64)
- [AsyncTransportTests.test_async_error_classification_matches_sync](../backend/unit_tests/test_model_transport.py#L79)
- [AsyncTransportTests.test_raw_embedding_request_is_cancelled_and_joined](../backend/unit_tests/test_model_transport.py#L94)

</details>

<details>
<summary>backend/unit_tests/test_query_expansion.py: 13 test functions/methods</summary>

- [ExpansionTests.test_one_attempt_per_request_and_deduplication](../backend/unit_tests/test_query_expansion.py#L34)
- [ExpansionTests.test_disabled_and_budget_shortage_do_not_call_model](../backend/unit_tests/test_query_expansion.py#L45)
- [ExpansionTests.test_expansion_is_charged_and_preserves_answer_review](../backend/unit_tests/test_query_expansion.py#L60)
- [ExpansionTests.test_invalid_and_failed_expansion_never_retries_or_leaks_payload](../backend/unit_tests/test_query_expansion.py#L78)
- [ExpansionTests.test_cancellation_and_access_errors_propagate](../backend/unit_tests/test_query_expansion.py#L101)
- [ExpansionTests.test_empty_terms_and_english_only_output](../backend/unit_tests/test_query_expansion.py#L113)
- [ExpansionTests.test_company_concept_is_supplied_for_related_term_inference](../backend/unit_tests/test_query_expansion.py#L124)
- [ExpansionTests.test_concept_context_is_bounded](../backend/unit_tests/test_query_expansion.py#L136)
- [ExpansionTests.test_config_overrides_and_validation](../backend/unit_tests/test_query_expansion.py#L145)
- [ExpandedRetrievalTests.test_long_sparse_query_leaves_room_for_expansion](../backend/unit_tests/test_query_expansion.py#L162)
- [ExpandedRetrievalTests.test_chinese_question_can_use_english_synonyms](../backend/unit_tests/test_query_expansion.py#L170)
- [ExpandedRetrievalTests.test_one_hybrid_search_and_embedding_with_scope_preserved](../backend/unit_tests/test_query_expansion.py#L175)
- [ExpandedRetrievalTests.test_sparse_mode_does_not_request_embeddings](../backend/unit_tests/test_query_expansion.py#L189)

</details>

<details>
<summary>backend/unit_tests/test_query_fusion.py: 3 test functions/methods</summary>

- [QueryFusionHelperTests.test_fuses_duplicate_evidence_without_mutation](../backend/unit_tests/test_query_fusion.py#L12)
- [QueryFusionHelperTests.test_rejects_changed_or_duplicate_evidence](../backend/unit_tests/test_query_fusion.py#L20)
- [QueryFusionHelperTests.test_pool_is_bounded](../backend/unit_tests/test_query_fusion.py#L26)

</details>

<details>
<summary>backend/unit_tests/test_reranker.py: 8 test functions/methods</summary>

- [RerankerTests.test_original_content_and_rrf_scores_are_preserved](../backend/unit_tests/test_reranker.py#L21)
- [RerankerTests.test_bad_model_output_falls_back_to_rrf](../backend/unit_tests/test_reranker.py#L33)
- [RerankerTests.test_missing_weights_are_explicit](../backend/unit_tests/test_reranker.py#L44)
- [RerankerTests.test_disabled_and_empty_do_not_load_model](../backend/unit_tests/test_reranker.py#L50)
- [RerankerTests.test_candidate_pool_bounds](../backend/unit_tests/test_reranker.py#L57)
- [RerankerTests.test_service_uses_original_query_and_returns_final_k](../backend/unit_tests/test_reranker.py#L62)
- [RerankerTests.test_service_reports_unavailable_reranker](../backend/unit_tests/test_reranker.py#L75)
- [RerankerTests.test_real_model_prefers_relevant_passage](../backend/unit_tests/test_reranker.py#L84)

</details>

<details>
<summary>backend/unit_tests/test_retrieval_grader.py: 10 test functions/methods</summary>

- [GraderTests.test_passage_grades_are_cached_for_unchanged_evidence](../backend/unit_tests/test_retrieval_grader.py#L39)
- [GraderTests.test_at_most_two_calls_and_new_evidence_is_not_given_a_stale_grade](../backend/unit_tests/test_retrieval_grader.py#L53)
- [GraderTests.test_empty_evidence_is_insufficient_without_a_model_call](../backend/unit_tests/test_retrieval_grader.py#L66)
- [GraderTests.test_disabled_and_budget_exhaustion](../backend/unit_tests/test_retrieval_grader.py#L75)
- [GraderTests.test_grading_uses_its_own_limits_and_settles_usage](../backend/unit_tests/test_retrieval_grader.py#L88)
- [GraderTests.test_invalid_ids_missing_ids_duplicates_and_contradictory_coverage_are_rejected](../backend/unit_tests/test_retrieval_grader.py#L101)
- [GraderTests.test_timeout_does_not_retry_or_discard_evidence_but_cancellation_propagates](../backend/unit_tests/test_retrieval_grader.py#L122)
- [GraderTests.test_only_whole_passages_are_graded_and_omissions_prevent_sufficient_label](../backend/unit_tests/test_retrieval_grader.py#L139)
- [GraderTests.test_grader_routes_one_followup_with_original_question_and_document_scope](../backend/unit_tests/test_retrieval_grader.py#L152)
- [GraderTests.test_config_validation](../backend/unit_tests/test_retrieval_grader.py#L179)

</details>

<details>
<summary>backend/unit_tests/test_retrieval_revision.py: 9 test functions/methods</summary>

- [RetrievalRevisionTests.test_disabled_branches_never_execute_or_contribute](../backend/unit_tests/test_retrieval_revision.py#L24)
- [RetrievalRevisionTests.test_dense_without_embedding_does_not_switch_to_sparse](../backend/unit_tests/test_retrieval_revision.py#L37)
- [RetrievalRevisionTests.test_hybrid_missing_vector_is_explicitly_degraded](../backend/unit_tests/test_retrieval_revision.py#L43)
- [RetrievalRevisionTests.test_empty_and_failed_are_distinct](../backend/unit_tests/test_retrieval_revision.py#L54)
- [RetrievalRevisionTests.test_rrf_fuses_only_bounded_branch_candidates](../backend/unit_tests/test_retrieval_revision.py#L66)
- [RetrievalRevisionTests.test_cancellation_is_not_converted_to_empty](../backend/unit_tests/test_retrieval_revision.py#L79)
- [RetrievalRevisionTests.test_failed_index_inspection_keeps_sparse_available](../backend/unit_tests/test_retrieval_revision.py#L84)
- [RetrievalRevisionTests.test_agent_receives_error_without_admitting_evidence](../backend/unit_tests/test_retrieval_revision.py#L93)
- [RetrievalRevisionTests.test_rag_does_not_generate_after_retrieval_failure](../backend/unit_tests/test_retrieval_revision.py#L105)

</details>

<details>
<summary>backend/unit_tests/test_runtime_reservations.py: 3 test functions/methods</summary>

- [RuntimeReservationTests.test_disabled_verification_releases_reservations](../backend/unit_tests/test_runtime_reservations.py#L14)
- [RuntimeReservationTests.test_enabled_verification_preserves_review_budget](../backend/unit_tests/test_runtime_reservations.py#L24)
- [RuntimeReservationTests.test_disabled_review_releases_input_and_output_budgets](../backend/unit_tests/test_runtime_reservations.py#L33)

</details>

<details>
<summary>backend/unit_tests/test_sparse_search.py: 6 test functions/methods</summary>

- [SparseSearchTests.test_single_digits_decimals_and_identifiers_are_kept](../backend/unit_tests/test_sparse_search.py#L6)
- [SparseSearchTests.test_expansion_does_not_displace_original](../backend/unit_tests/test_sparse_search.py#L11)
- [SparseSearchTests.test_synonyms_use_only_remaining_slots](../backend/unit_tests/test_sparse_search.py#L17)
- [SparseSearchTests.test_user_text_never_becomes_sql](../backend/unit_tests/test_sparse_search.py#L21)
- [SparseSearchTests.test_phrase_and_anchor_work_is_bounded](../backend/unit_tests/test_sparse_search.py#L30)
- [SparseSearchTests.test_empty_or_unsupported_query_has_no_fake_terms](../backend/unit_tests/test_sparse_search.py#L35)

</details>

<details>
<summary>backend/unit_tests/test_study_recovery.py: 11 test functions/methods</summary>

- [StudyRecoveryTests.test_generation_recovers_only_when_project_has_no_concepts](../backend/unit_tests/test_study_recovery.py#L10)
- [StudyRecoveryTests.test_recovery_maps_indices_to_existing_chunks_and_checks_version](../backend/unit_tests/test_study_recovery.py#L19)
- [StudyRecoveryTests.test_empty_recovery_reports_model_failure_without_saving](../backend/unit_tests/test_study_recovery.py#L33)
- [StudyRecoveryTests.test_partial_batch_is_refilled_to_five](../backend/unit_tests/test_study_recovery.py#L66)
- [StudyRecoveryTests.test_duplicate_refills_do_not_pad_the_count](../backend/unit_tests/test_study_recovery.py#L77)
- [StudyRecoveryTests.test_refill_failure_keeps_accepted_items](../backend/unit_tests/test_study_recovery.py#L84)
- [StudyRecoveryTests.test_full_batch_does_not_retry](../backend/unit_tests/test_study_recovery.py#L90)
- [StudyRecoveryTests.test_rejected_draft_can_be_corrected_with_same_question](../backend/unit_tests/test_study_recovery.py#L103)
- [StudyRecoveryTests.test_empty_generation_is_retried](../backend/unit_tests/test_study_recovery.py#L111)
- [StudyRecoveryTests.test_repeated_rejection_stops_without_saving_unsupported_items](../backend/unit_tests/test_study_recovery.py#L115)
- [StudyRecoveryTests.test_missing_verdict_is_not_reported_as_checked](../backend/unit_tests/test_study_recovery.py#L119)

</details>

<details>
<summary>backend/unit_tests/test_summary_budget.py: 9 test functions/methods</summary>

- [SummaryBudgetTests.test_language_budgets_and_hard_limits](../backend/unit_tests/test_summary_budget.py#L9)
- [SummaryBudgetTests.test_short_outputs_are_not_padded](../backend/unit_tests/test_summary_budget.py#L19)
- [SummaryBudgetTests.test_prompt_and_output_use_each_chunk_budget](../backend/unit_tests/test_summary_budget.py#L24)
- [SummaryBudgetTests.test_all_tiny_chunks_skip_model](../backend/unit_tests/test_summary_budget.py#L38)
- [SummaryBudgetTests.test_batches_preserve_global_indices_and_missing_results](../backend/unit_tests/test_summary_budget.py#L43)
- [SummaryBudgetTests.test_failure_keeps_empty_summaries](../backend/unit_tests/test_summary_budget.py#L52)
- [ModelConfigurationTests.test_installed_model_is_checked_in_test_environment](../backend/unit_tests/test_summary_budget.py#L60)
- [ModelConfigurationTests.test_missing_model_is_not_accepted](../backend/unit_tests/test_summary_budget.py#L67)
- [ModelConfigurationTests.test_provider_failure_is_not_accepted](../backend/unit_tests/test_summary_budget.py#L73)

</details>

<details>
<summary>backend/unit_tests/test_verification.py: 27 test functions/methods</summary>

- [VerificationTests.test_failures_keep_answer_and_emit_specific_safe_progress_without_retry](../backend/unit_tests/test_verification.py#L30)
- [VerificationTests.test_supported_uses_one_call_with_sources_and_no_tools](../backend/unit_tests/test_verification.py#L73)
- [VerificationTests.test_all_four_results_preserve_answer_when_revision_disabled](../backend/unit_tests/test_verification.py#L87)
- [VerificationTests.test_invalid_or_truncated_result_does_not_retry_or_replace_answer](../backend/unit_tests/test_verification.py#L98)
- [VerificationTests.test_no_sources_cannot_pass_and_is_not_retried](../backend/unit_tests/test_verification.py#L109)
- [VerificationTests.test_valid_classification_without_explanation_is_preserved](../backend/unit_tests/test_verification.py#L119)
- [VerificationTests.test_specific_evidence_explanation_is_preserved](../backend/unit_tests/test_verification.py#L126)
- [VerificationTests.test_actionable_classification_returns_to_original_agent](../backend/unit_tests/test_verification.py#L133)
- [VerificationTests.test_three_revisions_stop_with_actual_classification_and_specific_issue](../backend/unit_tests/test_verification.py#L149)
- [VerificationTests.test_default_allows_one_revision_and_recheck](../backend/unit_tests/test_verification.py#L165)
- [VerificationTests.test_insufficient_evidence_or_missing_feedback_does_not_generate_again](../backend/unit_tests/test_verification.py#L174)
- [VerificationTests.test_revision_skipped_when_no_time_remains_for_recheck](../backend/unit_tests/test_verification.py#L184)
- [VerificationTests.test_reason_is_forwarded_verbatim_to_original_agent](../backend/unit_tests/test_verification.py#L192)
- [VerificationTests.test_revision_failure_preserves_last_reviewed_answer_and_issue](../backend/unit_tests/test_verification.py#L205)
- [VerificationTests.test_second_revision_timeout_preserves_latest_reviewed_answer](../backend/unit_tests/test_verification.py#L216)
- [VerificationTests.test_review_transport_failure_does_not_apply_previous_verdict](../backend/unit_tests/test_verification.py#L228)
- [VerificationTests.test_revision_cancellation_is_not_recoverable](../backend/unit_tests/test_verification.py#L236)
- [VerificationTests.test_recheck_failure_does_not_apply_old_verdict_to_new_answer](../backend/unit_tests/test_verification.py#L241)
- [VerificationTests.test_total_deadline_keeps_the_answer_and_marks_review_unavailable](../backend/unit_tests/test_verification.py#L250)
- [VerificationTests.test_expired_deadline_is_recoverable_in_the_context](../backend/unit_tests/test_verification.py#L259)
- [VerificationTests.test_access_and_cancellation_are_not_swallowed](../backend/unit_tests/test_verification.py#L265)
- [VerificationTests.test_unchanged_answer_is_rejected_even_with_claimed_changes](../backend/unit_tests/test_verification.py#L271)
- [VerificationTests.test_revision_without_change_record_is_not_accepted](../backend/unit_tests/test_verification.py#L281)
- [VerificationTests.test_supported_revision_requires_explicit_feedback_resolution](../backend/unit_tests/test_verification.py#L288)
- [VerificationTests.test_progress_contains_related_sources](../backend/unit_tests/test_verification.py#L301)
- [RetrievalMinimumTests.test_defaults_and_validation](../backend/unit_tests/test_verification.py#L314)
- [RetrievalMinimumTests.test_service_clamps_internal_calls_without_inventing_sources](../backend/unit_tests/test_verification.py#L323)

</details>

### 12.7 Extraction Summary

- Covers **216** backend runtime, configuration, and test files.
- Statically extracted **89** HTTP route declarations and **27** SQL table definitions.

## 13. LangGraph Topology and End-to-End Request Lifecycle

This chapter traces the end-to-end chat control flow verified against the **2026-11-06** workspace source tree — from the HTTP entry point through query expansion, mandatory initial retrieval, the LangGraph execution loop, pre-answer retrieval grading with bounded follow-up search, post-answer support verification, and final source validation. Keep the distinction clear between **application-level orchestration steps** and **nodes actually registered inside `StateGraph`** — not every box in the end-to-end pipeline is a separate sub-agent.

### 13.1 From HTTP Request to Final Response

The HTTP entry point is [routers/chat.py](../backend/app/routers/chat.py) and the orchestration center is [runtime.py](../backend/app/agents/runtime.py). Only the database `projects.expert` column determines the expert system prompt and tool allowlist (`basic`, `academic`, or `requirement`); client-submitted `history` cannot escalate permissions, switch experts, or inject `system` messages.

```mermaid
flowchart TD
    A["POST /api/projects/{project_id}/chat"] --> B{"AGENTS_ENABLED=true and expert in basic/academic/requirement?"}
    B -->|No - enterprise or disabled| L["execute_project_chat: classic RAG / fulltext_direct / fulltext_hierarchical"]
    B -->|Yes| C["Verify project ownership and LLM readiness; build AgentContext and tool allowlist"]
    C --> D["Optional Query Expansion (up to 5 English terms)"]
    D --> E["Mandatory server-side search_knowledge (top_k = 5)"]
    E --> F{"Initial retrieval returned error?"}
    F -->|Yes| X["Fail request immediately (HTTP 400 or NDJSON error event); skip graph"]
    F -->|No - including 0 hits| G["LangGraph main loop (agent <-> tools)"]
    G --> H["Optional verify_answer: support check and at most 1 toolless revision"]
    H --> I["validate_sources + cited_requirements: recheck document versions/text and extract FR refs"]
    I --> J["ChatResponse: English answer, sources, requirements, verification, retrieval_grading"]
```

`runtime.py` inserts the single trusted expert `system` message first, downgrades every role other than `assistant` in client `history` (including forged `system` entries) to `user`, and appends the current `query`. By binding `CURRENT_MODEL_ADMISSION` (`ctx.charge`) and `CURRENT_MODEL_SETTLEMENT` (`ctx.settle`) ContextVars around execution, nested model calls triggered inside tools (such as `draft_practice` or `analyze_document`) draw from and settle against the exact same request-level budget; the `finally` block guarantees ContextVar reset and structured budget telemetry even on cancellation or error.

The initial retrieval step calls `execute_tools` directly outside the StateGraph with fixed `top_k=5` and increments `ctx.tool_calls` (the HTTP payload's `top_k` is stored in `ctx.top_k` as the fallback default if the model later calls `search_knowledge` without specifying `top_k`). Consequently, no model can bypass initial project retrieval; if the project yields zero matching chunks, execution still enters the graph where the shared prompt instructs the expert to state clearly in English that project sources lack supporting evidence.

### 13.2 Registered LangGraph Topology

Source: [graph.py](../backend/app/agents/graph.py), [nodes.py](../backend/app/agents/nodes.py).

```mermaid
flowchart LR
    S([START]) --> A["agent / call_model"]
    A --> R{"next_step: last message has tool_calls?"}
    R -->|Yes| T["tools / execute_tools"]
    T --> A
    R -->|No| E([END])
```

`build_agent` registers exactly two nodes — `agent` and `tools`: the Evidence Grader runs synchronously inside `agent`; Query Expansion, mandatory initial search, and post-answer `verify_answer` wrap the graph in `runtime.py`; and toolless verification revisions reuse `build_agent(ctx, {})` with an empty tool dictionary. `execute_tools` runs requested calls sequentially in list order rather than via a parallel `ToolNode`, keeping budget deductions and source-snapshot rollbacks strictly deterministic.

| Runtime Object | Exact Responsibility and Boundary |
|---|---|
| `AgentState.messages` | Protocol message list sent to the model; nodes return complete updated lists without LangGraph's `add_messages` reducer |
| `AgentState.rounds` | Number of `agent` node turns executed so far (capped at `max_rounds=6`), distinct from underlying LLM call or tool call counts |
| `AgentState.phase` | Optional phase tag; `revision-*` phases bypass the Evidence Grader and use revision token/timeout budgets |
| `AgentContext` | Controlled request identity, user LLM settings, stage budgets, document versions, `sources`, `requirements`, call cache, and grader fingerprints |
| `next_step` | Inspects only whether the trailing message carries non-empty `tool_calls` to route to `"tools"` or `END` |
| `recursion_limit` | Set to `max_rounds * 2 + 2` as a framework safety net; domain round and budget checks trip earlier with structured errors |

Note that a single `agent` node turn can either inject a server-authored follow-up search *without* calling the main chat model, or invoke both a `decision` model call and an `answer` model call in the same round. Do not equate `max_rounds=6` with "at most 6 LLM calls" — total provider calls are bounded separately by `max_model_calls=12`.

### 13.3 Execution Order Inside `agent` and Convergence (`finishing`)

```mermaid
flowchart TD
    A["Verify project access and round cap; strip prior retrieval_assessment"] --> B{"In revision-* phase?"}
    B -->|No| C["Run grade_retrieval; append fresh advisory assessment if within context budget"]
    B -->|Yes| D["Skip Grader"]
    C --> E["Compute finishing convergence flag"]
    D --> E
    E --> F{"Eligible for single server-injected follow-up search?"}
    F -->|Yes| G["Synthesize and inject retrieval_grader_followup tool call"]
    F -->|No| H{"Is finishing True?"}
    H -->|Yes| I["Clear tool schemas; invoke answer or revision model directly"]
    H -->|No| J["decision phase: invoke model with tool schemas (call tools or reply READY)"]
    J --> K{"Model returned no tool_calls (ready_to_answer)?"}
    K -->|Yes| L["Switch to toolless answer phase to generate full English response"]
    K -->|No| M["Keep model-requested tool_calls batch"]
    G --> N["Increment rounds + 1 and return state to next_step"]
    I --> N
    L --> N
    M --> N
```

`finishing` becomes `True` as soon as any of the following holds: `ctx.stalled_steps >= 2` (two consecutive tool steps without new progress), the final round is reached (`rounds >= max_rounds - 1`), `ctx.tool_calls >= max_tools`, no tool schemas are bound (e.g., toolless revision), or remaining budget cannot start another `decision` call while preserving downstream answer + verification reserves (`not ctx.can_start("decision", ...)`). Once `finishing` is set, tool schemas are stripped and a convergence prompt instructs the model to answer strictly from collected evidence while stating any coverage gaps; if a misbehaving provider still emits `tool_calls`, `AgentBudgetExceeded` is raised immediately.

During normal exploratory rounds, [model.py](../backend/app/agents/model.py) runs the `decision` call first ("call tools if more evidence is needed, or reply `READY`" — any completion without `tool_calls` normalizes to `ready_to_answer=True`), after which `call_model` immediately runs a toolless `answer` call with the full `4096`-token output budget so detailed answers are never clipped by the `1024`-token `decision` ceiling.

### 13.4 Query Expansion, Evidence Grader, and Bounded Follow-Up Search

Source: [query_expansion_service.py](../backend/app/services/rag/query_expansion_service.py), [retrieval_grader_service.py](../backend/app/services/rag/retrieval_grader_service.py), [retrieval_grading.py](../backend/app/schemas/retrieval_grading.py). For full design rationale, see [Agentic Retrieval](agentic-retrieval.md).

| Stage | Inputs | Outputs and Hard Guardrails |
|---|---|---|
| Initial Query Expansion | User question + up to 20 project concept parent/child/sibling relations (<=4,000 UTF-8 bytes) | At most 1 lightweight LLM call (output cap 512, timeout 10s) producing up to 5 English search terms; degrades silently to `[]` on any failure |
| Evidence Grader | User question + collected `ctx.sources` passages | At most 2 LLM calls per request (output cap 1536, timeout 15s), cached by SHA-256 `(question, sources)` fingerprint; evaluates up to 20 passages / 24,000 UTF-8 bytes (clamping `sufficient` -> `partial` whenever sources were omitted) |
| Schema validation | Raw JSON reply + exact `(document_id, chunk_index)` set sent for grading | `GradingReply` (`strict=True, extra="forbid"`) enforces exact 1-to-1 passage ID coverage; invalid replies or timeouts record `coverage="unavailable"` |
| Server-injected follow-up search | Original question + `report["suggested_query"]` + last valid `document_ids` scope | Triggered at most once per request when `coverage` is `partial`/`insufficient`, `suggested_query` is non-empty and novel, and `not finishing`; injects `search_knowledge(top_k=5)` |
| Advisory assessment message | Coverage verdict, `missing_aspects`, and chunk tags marked `irrelevant` | Appended as temporary `name="retrieval_assessment"` message explicitly labeled as fallible guidance for tool planning, stripped before the next round |

The server-authored follow-up query is constructed as:

```python
query = ctx.question + "\nAdditional retrieval focus: " + report["suggested_query"].strip()
arguments = {"query": query, "document_ids": scope, "top_k": 5}
```

Retaining `ctx.question` prevents semantic drift while preserving any `document_ids` scope established by prior valid searches. Automatic follow-up runs at most once per request, though the main model remains free to invoke `search_knowledge` (`top_k` in `1..20`), `read_passages`, or domain tools within remaining round and tool budgets.

### 13.5 Post-Generation Support Verification and Bounded Revision

Source: [verification.py](../backend/app/agents/verification.py). For detailed examples, see [Verification Agent](verification-agent.md). Whereas the Evidence Grader asks **before answering** whether retrieved passages cover the question, the Verifier asks **after generation** whether every substantive claim in the draft answer is actually supported by `ctx.sources`.

```mermaid
flowchart TD
    A["Candidate English answer from main graph"] --> B["classify_answer: toolless check against question and full ctx.sources"]
    B --> C{"Support classification"}
    C -->|supported| Z["Return answer and report (status = pass)"]
    C -->|Transport/parse error or deadline exceeded| U["Keep last reviewed answer; mark status = unavailable"]
    C -->|insufficient| V["Underlying evidence lacking; skip futile rewrite (status = unverifiable)"]
    C -->|partially_supported / contradicted| D{"Actionable feedback present, revisions remaining, and time/budget available?"}
    D -->|No| Z
    D -->|Yes| E["build_agent(ctx, {}): run toolless revision phase requiring JSON answer + changes"]
    E --> F{"Valid JSON with non-empty changes and substantively modified answer?"}
    F -->|No - including unchanged text| Z
    F -->|Yes| G["Re-run classify_answer with prior issues and declared changes"]
    G --> B
    U --> Z
    V --> Z
```

Key safety invariants:
- When `ctx.sources` is empty, the verifier never permits a `supported` classification (overriding optimistic model replies and blocking pointless revision loops).
- `VERIFICATION_MAX_REVISIONS` defaults to `1` (`0..3`). Revisions run with zero tools — the model may only remove unsupported claims, narrow scope qualifiers, or fix citations, returning `{"answer": "...", "changes": ["..."]}`; unchanged text aborts immediately with `revision_not_applied`.
- Re-verification after a revision additionally requires `feedback_resolved=true` before upgrading status to `supported`, preventing cosmetic rewording from masking unresolved contradictions.

## 14. Context Compaction and Admission Budgets

### 14.1 Implemented Deterministic Compaction vs Unimplemented Capabilities

**The backend does NOT perform LLM-based multi-turn `user`/`assistant` conversation history summarization.** In this codebase, context compaction refers specifically to deterministic evidence deduplication, identical-call caching, and whole-passage budget trimming in [observations.py](../backend/app/agents/observations.py) and [nodes.py](../backend/app/agents/nodes.py):

| Mechanism | Status and Implementation Location |
|---|---|
| Deduplicating repeated chunk text after first full delivery into `content_reference` pointers | **Implemented** (`agents/observations.py`) |
| Reusing identical tool calls within a request (collapsing non-source tools into `result_reference`) | **Implemented** (`agents/nodes.py`) |
| Retaining maximal rank-ordered **complete passages** with `omitted_count` when payloads exceed byte/context caps | **Implemented** (`agents/observations.py`) |
| Stripping prior-round `retrieval_assessment` messages so grader metadata never accumulates | **Implemented** (`agents/nodes.py`) |
| LLM-generated summarization/pruning of older multi-turn chat `history` | **Not implemented** |
| Sliding-window eviction of earlier `tool` messages | **Not implemented** (dropping earlier `tool` messages would dangle later `content_reference` pointers) |
| Cross-request persistent LangGraph Checkpointer memory | **Not implemented** |

### 14.2 Dual-Track Separation Between Compact Model Messages and Full Server State

The runtime maintains two distinct representations:
1. **`AgentState.messages` (compact protocol view sent to the LLM)**: `known_sources` scans prior `tool` messages for `(document_id, chunk_index, content)` triples already present in full; whenever a later search or read returns the same unchanged chunk (including duplicates inside the same batch), `compact_result` strips `content` and substitutes:
   ```json
   {
     "document_id": 7,
     "filename": "srs.md",
     "chunk_index": 0,
     "content_reference": "Earlier tool evidence: [srs.md | Chunk #0]"
   }
   ```
2. **`AgentContext.sources` and `AgentContext.requirements` (authoritative server-side store)**: always retain complete, uncompacted passage text and requirement records for the Evidence Grader, Answer Verifier, `validate_sources` tamper checks, and final `ChatResponse` citation cards.

### 14.3 Cache Lookup, Admission Checks, and Whole-Passage Trimming

```mermaid
flowchart TD
    A["Validate and canonicalize strict tool arguments"] --> B{"Hit in ctx.tool_results cache?"}
    B -->|Yes| C["Reuse cached payload and re-verify referenced document versions"]
    B -->|No| D["Execute underlying tool function"]
    C --> E["compact_result: fold previously delivered chunks into content_reference"]
    D --> E
    E --> F{"Encoded size <= 18000 UTF-8 bytes and fits next-turn context (1024 reserve)?"}
    F -->|Yes| J["Admit payload and append tool observation"]
    F -->|No| G{"Is tool search_knowledge or read_passages?"}
    G -->|Yes| H["Keep maximal prefix of complete passages; set budget_limited and omitted_count"]
    H --> I{"At least 1 complete passage fits within budget?"}
    I -->|Yes| J
    I -->|No| K["Return error_code = evidence_budget; roll back newly added sources/requirements"]
    G -->|No| K
    J --> L["Commit only admitted sources; update stalled_steps"]
    K --> L
```

Crucial detail: whenever `search_knowledge` or `read_passages` undergoes partial admission (e.g., 10 chunks were fetched from PostgreSQL but only the first 4 fit into the context window), `execute_tools` reconciles `ctx.sources` to `prior_sources U admitted_4_sources`, guaranteeing chunks 5-10 that the model never saw cannot leak into `ChatResponse.sources` or `verify_answer`.

### 14.4 Conservative UTF-8 Admission Units and Output Token Settlement (`charge` / `settle`)

Source: [context.py](../backend/app/agents/context.py), [document_chat.py](../backend/app/core/document_chat.py), [config.py](../backend/app/agents/config.py).

Rather than coupling to vendor-specific tokenizers, admission control uses conservative **UTF-8 byte units** (`input_units`) computed over serialized `messages` plus `tools` JSON schemas with framing overhead, enforcing:

```text
serialized_input_units + stage_max_output_tokens + safety_tokens(default 512 + extra reserve) <= AGENT_CONTEXT_UNITS(default 65536)
```

During exploratory phases (`decision`, `tool`, `expansion`, `grading`), `ctx.reserves(phase)` holds back enough model calls, input units, output tokens, and wall-clock seconds for **at least 1 final `answer` call plus (when enabled) 1 post-answer `verification` call**; `answer` and `revision` phases hold back 1 `verification` reserve. Before each call, `charge` reserves the stage's `max_output_tokens` against `AGENT_MAX_TOTAL_OUTPUT_TOKENS` (`20000`); once the provider responds with a positive integer completion count (Ollama `eval_count` or OpenAI `usage.completion_tokens`), `settle` replaces the worst-case reservation with actual output tokens and increments `output_actual`, preventing generous per-call output ceilings from prematurely starving cumulative output budgets.

## 15. Expert Dispatch and Academic Skill Mechanism

### 15.1 Capability Matrix Across the 3 LangGraph Experts

[experts/__init__.py](../backend/app/agents/experts/__init__.py) and [tools/registry.py](../backend/app/agents/tools/registry.py) run all three experts on the exact same compiled StateGraph and budget machinery, isolating behavior strictly through system instructions and tool allowlists:

| Expert Mode | Target Workflow | Allowlisted Tools | Citation and Output Rules |
|---|---|---|---|
| `basic` | General project document QA, cross-file comparison, and long-document reading | 5 shared document tools: `list_documents`, `search_knowledge`, `read_passages`, `read_document`*, `analyze_document`* | English-only output; cites `[filename \| Chunk #index]` |
| `academic` | Course concept tutoring, weak-topic diagnosis, unsaved practice drafting, and mistake review | 5 document tools + 6 study tools: `list_concepts`, `read_concept`, `get_learning_progress`, `get_review_attempts`, `list_mistakes`, `draft_practice` | English-only output; injects `review-mistakes` Skill; explicitly labels `saved=false` drafts |
| `requirement` | Software specification (SRS/URS) implementation Q&A, FR constraint lookup, and rule tracing | 5 document tools + 3 requirement tools: `list_requirements` (excludes draft FRs), `read_requirement`, `rules_for_requirement` | English-only output; cites `[FR-3]` or `[#id]`, extracted via `ctx.cited_requirements` into structured cards |

(*Note*: `read_document` and `analyze_document` are exposed only when `DOCUMENT_FULLTEXT_CHAT_ENABLED` / `DOCUMENT_CHAT_ROUTING_ENABLED` are enabled.)

### 15.2 Academic `review-mistakes` Skill Loading and Pedagogical Boundaries

At import time, [skills/__init__.py](../backend/app/agents/skills/__init__.py) loads [review-mistakes/SKILL.md](../backend/app/agents/skills/review-mistakes/SKILL.md) from its fixed repository path, strips YAML frontmatter, and appends the Markdown body to `ACADEMIC.instruction`. This is a static, version-controlled prompt composition mechanism (not a runtime plugin loader executing arbitrary external scripts or expanding tool permissions).

```mermaid
flowchart LR
    A["Student asks to review mistakes"] --> B["Call list_mistakes for cross-source misses and review_status"]
    B --> C["Call get_learning_progress / get_review_attempts as needed for attempt history"]
    C --> D["Call read_concept or inspect retrieved course chunks for ground truth"]
    D --> E{"Does stem, answer key, or grading conflict with course material?"}
    E -->|Conflict found| F["Flag potential item ambiguity or key flaw honestly; defer to course text"]
    E -->|Consistent| G["Share objective observation and tentative diagnosis (slip vs confusion vs gap)"]
    G --> H{"Is root cause already clear from evidence?"}
    H -->|No| I["Ask at most 1 brief diagnostic question and wait for student reply"]
    H -->|Yes| J["Provide targeted English explanation or call draft_practice (saved=false)"]
```

Operational boundaries:
- Even when a student asks directly about missed questions, `runtime.py` still runs the mandatory initial `search_knowledge(top_k=5)` first, after which the Academic expert calls `list_mistakes` in round 1 following the Skill protocol.
- The Skill strictly separates Flashcard self-ratings (`again`/`hard`), objective Quiz wrong choices, and partial-mark Assessment responses; it forbids extrapolating a single miss into a chronic misconception or inventing unrecorded telemetry such as time-on-question or hint usage.
- Mistake `review_status` (`not_reviewed`, `in_progress`, `reviewed`) is updated manually by the student via `PATCH /study/mistakes/...` in the Mistake Center UI; every Academic Agent tool is strictly read-only or produces unsaved drafts, never mutating review workflow states or mastery scores behind the scenes.

## 16. Maintenance and Verification Guide

### 16.1 Capability-to-Source-to-Test Matrix

| Subsystem / Capability | Primary Implementation Modules | Executable Verification Suites |
|---|---|---|
| LangGraph loop, two-phase calls, 3-expert allowlists, and NDJSON previews | `agents/runtime.py`, `graph.py`, `nodes.py`, `model.py`, `context.py`, `services/agent_progress.py` | `backend/unit_tests/agents_tests.py` (60 tests), `backend/tests/test_agents.py`, `backend/tests/test_chat_routing.py` |
| `content_reference` deduplication and whole-passage budget trimming | `agents/observations.py` | `backend/unit_tests/agents_tests.py` |
| Concept-aware Query Expansion, 2-call Grader cap, and single follow-up search | `services/rag/query_expansion_service.py`, `retrieval_grader_service.py`, `agents/nodes.py` | `backend/unit_tests/test_query_expansion.py`, `test_retrieval_grader.py`, `test_retrieval_revision.py` |
| Post-answer support verification and toolless JSON revision | `agents/verification.py`, `schemas/verification.py` | `backend/unit_tests/test_verification.py`, `test_runtime_reservations.py` |
| Pure-Python 3-tier adaptive chunker, per-chunk summaries, and atomic index rebuild | `services/rag/chunker/*`, `chunking_service.py`, `summary_service.py`, `indexing_service.py`, `repositories/*` | `backend/unit_tests/test_adaptive_chunker.py`, `test_summary_budget.py`, `test_contextual_index*.py`, `test_embedding_index*.py` |
| Local FlashRank cross-encoder reranking and sparse identifier features | `services/llm/reranker_backend.py`, `services/rag/reranker_service.py`, `core/sparse_search.py` | `backend/unit_tests/test_reranker.py`, `test_sparse_search.py` |
| Unified HTTP model transport and failure/cancellation isolation | `services/llm/model_transport.py`, `cancellable_chat_service.py`, `model_errors.py` | `backend/unit_tests/test_model_transport.py`, `test_model_failures.py`, `test_model_diagnostics.py` |
| Academic mock Assessments, study recovery, and unified Mistake Center | `services/academic/assessment_service.py`, `study_service.py`, `mistake_service.py` | `backend/tests/test_assessments.py`, `test_study.py`, `backend/unit_tests/test_study_recovery.py` |
| Requirement FR confirmation, link analysis, LangGraph rule matching, and wording lint | `routers/frs.py`, `routers/requirements.py`, `services/requirements/*`, `analysis_service.py` | `backend/tests/test_frs.py`, `test_requirements.py`, `test_requirement_links.py`, `test_requirement_rules.py`, `test_requirement_wording.py` |
| Document Markdown table restoration and chart generation | `services/visualization/table_service.py`, `chart_service.py`, `routers/charts.py` | `backend/tests/test_charts.py` |

From the repository root in an environment with backend dependencies installed, run the core offline regression suite directly via:

```bash
python -m pytest -c backend/pytest.ini \
  backend/unit_tests/agents_tests.py \
  backend/unit_tests/test_adaptive_chunker.py \
  backend/unit_tests/test_contextual_index.py \
  backend/unit_tests/test_embedding_index.py \
  backend/unit_tests/test_model_transport.py \
  backend/unit_tests/test_query_expansion.py \
  backend/unit_tests/test_reranker.py \
  backend/unit_tests/test_retrieval_grader.py \
  backend/unit_tests/test_verification.py
```

### 16.2 Distinguishing Engineering Invariants from Empirical Pedagogical or Domain Accuracy

Automated test suites and runtime guardrails (`RetrievalGrade`, `VerificationReport`, study source verification, and requirement-rule audit states) enforce **deterministic protocol invariants, authorization boundaries, and citation consistency relative to currently uploaded project documents** — they are not ground-truth accuracy labels. Higher retrieval recall or verification pass rates do not substitute for controlled student retention studies or human software-inspection benchmarks; empirical model quality evaluations should be conducted separately with dedicated benchmark datasets and blind human review.

### 16.3 Summary of Full Source Alignment (`2026-11-06`)

This edition aligns Sections 1-11, the auto-extracted Section 12 reference appendix, and Sections 13-16 against the **2026-11-06** workspace source tree:
- Covers all **216** backend runtime, configuration, and test files, **16** router modules, **89** HTTP route declarations, and **27** SQL tables alongside the regenerated AST/SQL reference index in Section 12.
- Documents the pure-Python 3-tier adaptive Markdown chunker (replacing `chonkie`), batched per-chunk contextual summaries and in-place vector index rebuilds, `FlashRank` cross-encoder reranking, unified `model_transport` HTTP execution, simplified SMTP-free auth, the end-to-end English-only output rule, the `requirement` LangGraph expert and FR-centric rule-matching pipeline, Academic mock Assessments and the unified Mistake Center, Markdown table restoration and chart generation, and the boundary of uncollected drafts under `backend/specifications/`.
- The companion Chinese edition of this guide is maintained at [temp/backend-complete-guide.zh-CN.md](../temp/backend-complete-guide.zh-CN.md).
