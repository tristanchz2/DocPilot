# Basic, Academic, and Requirement Agents Technical Guide

Chat for **Basic, Academic, and Requirement** projects runs on LangGraph `1.2.16` (only `enterprise` projects, or explicit rollback via `AGENTS_ENABLED=false`, dispatch directly through the legacy `document_chat_service` router). On every Agent request, the server optionally expands search terms using project concepts, runs a mandatory initial `search_knowledge` retrieval, grades retrieval coverage (injecting at most one focused follow-up search when needed), executes a two-phase model loop (`decision` to call tools or reply `READY`, followed by a tool-free `answer` generation call), verifies answer support with bounded revision, and re-validates source permissions and versions before returning. Existing ingestion, hybrid retrieval, full-document analysis, concept extraction, study/mistake tracking, and requirement/rule matching services provide the underlying domain capabilities. Updated against the workspace implementation as of **2026-11-06**.

Agents are enabled by default (`AGENTS_ENABLED=true`) with an environment-flag rollback path. In addition to inspecting concepts and mastery and generating source-checked **unsaved practice drafts** (persistent exercises remain in the Study UI), the Academic expert diagnoses saved Flashcard, Quiz, and Assessment mistakes and recent review attempts (`list_mistakes`, `get_review_attempts`) guided by the built-in `review-mistakes` skill. The Requirement expert inspects confirmed requirements and their applicable business rules, non-functional requirements, and constraints (`list_requirements`, `read_requirement`, `rules_for_requirement`), returning clickable requirement citation chips to the UI.

For detailed coverage of concept-guided query expansion, retrieval grading, contextual embeddings, and shared model transport, see [agentic-retrieval.md](agentic-retrieval.md). For answer verification, bounded revision, `Thinking` progress summaries, and on-demand related-knowledge expansion, see [verification-agent.md](verification-agent.md).

## Architecture and Responsibilities

```mermaid
flowchart TD
    UI[React Chat UI] --> API[FastAPI chat router]
    API --> AUTH[Authenticate user and project]
    AUTH --> MODE{Project expert mode & AGENTS_ENABLED}
    MODE -->|Basic / Academic / Requirement & enabled| RUN[execute_cancellable Agent execution]
    MODE -->|Enterprise or AGENTS_ENABLED=false| OLD[Legacy document_chat_service]
    RUN --> EXP[Optional expand_query: at most once]
    EXP --> RAG[Server-forced initial search_knowledge]
    RAG --> GRADE[Retrieval coverage grading grade_retrieval: max 2 calls]
    GRADE -->|Incomplete coverage & retry unused| FOLLOWUP[Server-injected retrieval_grader_followup]
    FOLLOWUP --> TOOLS
    GRADE -->|Proceed to model| DECIDE[call_model decision phase: tool_calls or READY]
    DECIDE -->|tool_calls| TOOLS[execute_tools validation, auth & observation admission]
    TOOLS --> SERVICES[Document / Academic / Requirement services]
    SERVICES --> OBS[Deduplicated observations appended to messages]
    OBS --> GRADE
    DECIDE -->|READY or exploration limit| ANS[call_model tool-free phase writes English answer]
    ANS --> VERIFY[Optional verify_answer & bounded revision]
    VERIFY --> CHECK[validate_sources re-checks access & chunk integrity]
    CHECK --> RESPONSE[ChatResponse]
```

The compiled LangGraph graph itself contains two nodes—`agent` (`call_model`) and `tools` (`execute_tools`)—connected by the conditional edge `next_step`, which checks whether the latest assistant message carries `tool_calls`. If tool calls are present, execution routes to `tools` and loops back to `agent`; otherwise the graph terminates at `END`. Execution runs on a real `StateGraph`, not a fixed Python procedural script masquerading as an agent.

Expert selection is governed exclusively by `projects.expert` in PostgreSQL; neither HTTP request fields nor model arguments can override the expert mode. Basic, Academic, and Requirement share the same graph topology while declaring their own system instructions and explicit `tool_names` allowlists. There is currently no multi-agent supervisor, cross-expert delegation, or inter-agent debate.

| Layer | File(s) | Responsibility |
| --- | --- | --- |
| HTTP Entry | `backend/app/routers/chat.py` | Authentication, project access check, Agent vs legacy dispatch, `/chat/expand` general-knowledge endpoint, HTTP error mapping |
| Runtime Entry | `backend/app/agents/runtime.py` | Load user model settings, resolve expert, run query expansion & initial retrieval, invoke graph, verify answer, validate sources, extract requirement citations |
| Graph Topology | `backend/app/agents/graph.py` | Wire the `agent` node, `tools` node, and `next_step` conditional edge |
| Graph Nodes | `backend/app/agents/nodes.py` | Trigger retrieval grading, inject single follow-up search, run two-phase `call_model` (`decision` / `answer`), validate & execute tool batches, track stalled steps |
| Result Admission | `backend/app/agents/observations.py` | Deduplicate previously seen passages via `content_reference`, enforce per-result byte and next-turn context budgets without cutting passage text |
| Answer Verification | `backend/app/agents/verification.py` | Four-way answer/source support review (`classify_answer`) and bounded in-context revision loop (`verify_answer`) |
| Graph State | `backend/app/agents/state.py` | Request-local `AgentState` (`messages`, `rounds`, optional `phase`) |
| Configuration | `backend/app/agents/config.py` | Environment flags, stage output/timeout limits, and cumulative budget validation |
| Trusted Context | `backend/app/agents/context.py` | Authenticated user/project IDs, phase reserves, model admission/settlement accounting, document version pinning, source & requirement tracking |
| Expert Definitions | `backend/app/agents/experts/` | Shared safety/English-only prompt rules (`base.py`), `basic.py`, `academic.py`, `requirement.py`, and `EXPERTS` registry |
| Expert Skills | `backend/app/agents/skills/` | Repository-owned skill loader (`__init__.py`) and `review-mistakes/SKILL.md` workflow for Academic mistake diagnosis |
| Tool Implementations | `backend/app/agents/tools/` | Document (`documents.py`), Academic (`academic.py`), and Requirement (`requirement.py`) tools paired with strict Pydantic argument models |
| Tool Registry | `backend/app/agents/tools/registry.py` | Assemble each expert's allowlisted tools, enforce fulltext feature gates, reject duplicate or unknown tool names |
| Model Adapter | `backend/app/agents/model.py` | Native OpenAI-compatible and Ollama tool-call parsing, `READY` decision prompt framing, whitelisted completion diagnostics |
| Query Expansion | `backend/app/services/rag/query_expansion_service.py` | Concept-guided generation of up to 5 related English search terms prior to initial retrieval |
| Retrieval Grading | `backend/app/services/rag/retrieval_grader_service.py` | Per-passage relevance labeling, collective coverage grading, SHA-256 evidence caching, and focused follow-up suggestion |
| HTTP & Cancellation | `backend/app/services/llm/cancellable_chat_service.py`, `model_transport.py` | Async `httpx` request transport, disconnect monitoring, deadlines, model & JSON request cancellation, connection-local DB cancellation |
| Progress Streaming | `backend/app/services/agent_progress.py` | Request-scoped progress contextvar, bounded `request`/`response` previews, NDJSON streaming, and 10s keepalive lines |

Models access project data strictly through allowlisted tools; they never generate SQL, hold database connections, or receive API keys. User and project identities are injected exclusively from the server-owned `AgentContext`.

## Mandatory Retrieval, Evidence Boundaries, and Output Language

After running optional `expand_query` once and before the model's first decision turn, `runtime.py` constructs a server-controlled `search_knowledge` call (`id="initial_project_retrieval"`) and executes it through `execute_tools()`. Initial retrieval queries the authenticated project using the current `query` (augmented with English expansion terms when available) and requested `mode`, always requesting `top_k=5` passages across the whole authorized project (`document_ids=[]`). On subsequent `search_knowledge` calls, the model can adjust `top_k` between `1` and `20`; fewer passages may be returned when the project has fewer matches. The genuine assistant `tool_calls` and `tool` observation pair is appended to `messages` and recorded in `ctx.sources`, consuming 1 tool call (`AGENT_MAX_TOOL_CALLS`) and wall-clock time without consuming a reasoning round (`rounds`).

At the start of `call_model` (outside revision passes), `grade_retrieval(ctx)` evaluates currently admitted passages against the original question when `RETRIEVAL_GRADER_ENABLED=true` (at most 2 grading LLM calls per request, reusing cached assessments when the evidence set is unchanged). If coverage is `partial` or `insufficient`, the grader suggests a focused query, no follow-up retry has been used yet, and exploration budget remains, `call_model` injects at most one `retrieval_grader_followup` `search_knowledge` call—preserving the original question and latest valid `document_ids` scope, requesting 5 chunks, and consuming both 1 tool call and 1 reasoning round (`AGENT_MAX_ROUNDS`).

If initial retrieval fails or hits a budget error, execution aborts immediately rather than silently answering without retrieval. All-project substring/zero-score fallback scans have been removed from retrieval: `RetrievalResponse.status` explicitly distinguishes `ok`, `empty`, `degraded`, and `failed`. When retrieval succeeds with `sources=[]` or retrieved evidence is insufficient, the agent may call additional tools or proceed to answer, and its prompt requires explicitly reporting missing project evidence and needed clarification **without filling gaps from model memory** (optional general-knowledge supplements live separately in `POST /api/projects/{project_id}/chat/expand`). `read_document` is exposed only when `DOCUMENT_FULLTEXT_CHAT_ENABLED=true`; `analyze_document` additionally requires `DOCUMENT_CHAT_ROUTING_ENABLED=true`.

Repeated calls with identical tool names and normalized arguments reuse cached results within the same request after re-validating source access and document versions (returning a compact `result_reference` when no `sources` list is present). Duplicate passage bodies across tool turns are replaced by `observations.py` with `content_reference` pointers (`Earlier tool evidence: [filename | Chunk #index]`). After two consecutive stalled tool steps (errors, cached reuses, or search/read calls adding zero new passages), or upon reaching the round limit, tool-call cap, or exploration budget reserve, `call_model` strips tool schemas and instructs the model to answer from existing evidence while stating coverage limitations.

Sources in `ctx.sources` are deduplicated by `(document_id, chunk_index)`. Reading an already retrieved chunk via `read_passages` or `read_document` preserves its earlier `rrf_score` rather than overwriting it with `score=None`; passages read without retrieval carry `score: null`. The frontend renders four-decimal `retrieval score` badges or `not retrieval-scored`, and `SourcesAccordion.tsx` displays `Answered based on the full document.` on direct/hierarchical fulltext responses while keeping chunk evidence expandable.

Agent prompts require inline `[filename | Chunk #index]` citations immediately after each supported claim (plus `[CODE]` or `[#id]` citations for Requirement items). **All answer generation paths—Agent, legacy RAG, `fulltext_direct`, and every stage (`extract`, `merge`, `final`) of hierarchical document analysis—enforce English-only responses**, regardless of the language of the user's question, conversation history, or source documents: non-English source content is translated into English while preserving exact filenames, citation identifiers, and code verbatim.

On the frontend, `ChatMarkdown.tsx` renders headings, lists, emphasis, code blocks, and GFM tables via `react-markdown` and `remark-gfm` without raw HTML execution; clickable requirement chips, `SourcesAccordion.tsx`, `VerificationAccordion.tsx`, and `KnowledgeExpansion.tsx` render independently below the answer.

## Live Execution Activity (NDJSON and `Thinking`)

Sending `Accept: application/x-ndjson` to `POST /api/projects/{project_id}/chat` subscribes the chat UI to real-time execution events for Basic, Academic, and Requirement agents. On the wire, `AgentProgress.stage` uses four transport categories (`retrieval`, `tool`, `model`, `validation`), which combine with structured step `id` prefixes to represent **8 logical execution stages** in `AgentSteps.tsx`:

1. **Expansion (`expansion`)**: `id="query-expansion"`, `stage="model"` — labeled `Preparing search terms` (displays up to 5 added English search terms or fallback to the original question).
2. **Retrieval (`retrieval`)**: `id="tool-{n}"`, `stage="retrieval"`, `tool="search_knowledge"` — labeled `Finding relevant sources` (displays search query, returned passage count, budget-limit notice, and up to 3 source filenames).
3. **Grading (`grading`)**: `id="retrieval-grade-{n}"`, `stage="validation"` — labeled `Assessing retrieved evidence` (displays `Sufficient evidence`, `Partial coverage`, `Insufficient evidence`, or `Assessment unavailable` with a brief English summary).
4. **Tool Call (`tool`)**: `id="tool-{n}"`, `stage="tool"`, `tool="<name>"` — labeled `Checking available documents` (`list_documents`) or `Reading supporting material` (other document, academic, mistake, practice, and requirement tools).
5. **Model Decision & Answer (`model`)**: `id="model-{n}"` (decision phase) and `id="model-{n}-answer"` (dedicated answer-writing phase), `stage="model"` — labeled `Choosing supporting material`, `Finishing source lookup`, or `Preparing the answer`.
6. **Verification (`verification`)**: `id="verification-{n}"`, `stage="validation"` — labeled `Verifying answer · round {n}` (displays the four-way verdict and concise reason, or a fixed English failure message mapped from `error_code`).
7. **Revision (`revision`)**: `id="revision-{n}"`, `stage="validation"` — labeled `Improving the answer · Revision {n}` (`AgentSteps.tsx` suppresses nested `revision-{n}-model-*` steps when the outer `revision-{n}` wrapper is present).
8. **Source Validation (`validation`)**: `id="validate-sources"`, `stage="validation"` — labeled `Checking source access and versions` (verifies permissions, readiness, document versions, and stored chunk integrity only—not semantic correctness).

Each step transitions from `running` to `completed` or `failed`. **Bounded public `request` and `response` previews (plus `error_code` on failures) ARE included in progress events** via `agent_progress.preview()`, which caps string/collection sizes without splitting JSON mid-object; API keys, system prompts, and hidden model chain-of-thought are never emitted. While streaming, `AgentSteps.tsx` displays the **latest 5 steps** (noting how many earlier steps are hidden) and collapses the full list into a `<details>` `Thinking` disclosure once the answer arrives. Activity lives in client component state only, not a database-persisted LangGraph checkpointer.

NDJSON emits one JSON object per line (not SSE and not token-by-token text streaming). Example event sequence:

```jsonl
{"type":"progress","data":{"id":"query-expansion","stage":"model","status":"running"}}
{"type":"progress","data":{"id":"query-expansion","stage":"model","response":"{\"outcome\": \"expanded\", \"terms\": [\"regularization\", \"overfitting\"]}","status":"completed"}}
{"type":"progress","data":{"id":"tool-1","stage":"retrieval","tool":"search_knowledge","request":"{\"query\": \"Explain regularization from the course notes\", \"document_ids\": [], \"top_k\": 5}","status":"running"}}
{"type":"progress","data":{"id":"tool-1","stage":"retrieval","tool":"search_knowledge","request":"{\"query\": \"Explain regularization from the course notes\", \"document_ids\": [], \"top_k\": 5}","response":"{\"scope\": \"retrieved passages, not complete-file coverage\", \"returned_count\": 5}","status":"completed"}}
{"type":"progress","data":{"id":"retrieval-grade-1","stage":"validation","status":"running"}}
{"type":"progress","data":{"id":"retrieval-grade-1","stage":"validation","response":"{\"coverage\": \"sufficient\", \"summary\": \"Passages directly define L1 and L2 regularization.\", \"graded_passages\": 5, \"total_passages\": 5}","status":"completed"}}
{"type":"progress","data":{"id":"model-1","stage":"model","status":"running"}}
{"type":"progress","data":{"id":"model-1","stage":"model","response":"Evidence gathering complete. Preparing the final answer.","status":"completed"}}
{"type":"progress","data":{"id":"model-1-answer","stage":"model","status":"running"}}
{"type":"progress","data":{"id":"model-1-answer","stage":"model","response":"Answer ready. Checking source access before displaying it.","status":"completed"}}
{"type":"progress","data":{"id":"verification-1","stage":"validation","request":"{...}","status":"running"}}
{"type":"progress","data":{"id":"verification-1","stage":"validation","request":"{...}","response":"supported: All claims match the retrieved course passages.","status":"completed"}}
{"type":"progress","data":{"id":"validate-sources","stage":"validation","status":"running"}}
{"type":"progress","data":{"id":"validate-sources","stage":"validation","status":"completed"}}
```

A terminal `{"type":"result","data":{...}}` line delivers the complete `ChatResponse`, whereas in-stream failures emit `{"type":"error","detail":"..."}`. Because HTTP `200` headers are already sent once streaming starts, clients must inspect the terminal event rather than relying on the HTTP status code alone. Blank `\n` lines are sent every 10 seconds as keepalives. Clients omitting `Accept: application/x-ndjson`—and requests routed to `enterprise` or `AGENTS_ENABLED=false`—receive a standard single JSON response.

## Package Layout and Argument Models

```text
backend/app/agents/
├── runtime.py                      Single-request entry point, mandatory retrieval, verification & finalization
├── graph.py                        LangGraph StateGraph wiring
├── nodes.py                        Retrieval grading hook, two-phase model execution & tool batch runner
├── observations.py                 Passage deduplication (content_reference) & budget-aware result admission
├── verification.py                 Four-way support verification & bounded in-context revision loop
├── state.py                        AgentState TypedDict (messages, rounds, phase)
├── context.py                      Trusted identity, phase reserves, admission/settlement & provenance tracking
├── config.py                       Environment flags, per-phase limits & validation
├── model.py                        OpenAI-compatible / Ollama native tool-calling adapter & READY framing
│
├── experts/
│   ├── __init__.py                 EXPERTS registry (basic, academic, requirement)
│   ├── base.py                     Expert dataclass, shared safety/English-only prompt & DOCUMENT_TOOLS
│   ├── basic.py                    Basic expert instructions & tool allowlist
│   ├── academic.py                 Academic instructions, review-mistakes skill injection & tool allowlist
│   └── requirement.py              Requirement instructions & tool allowlist
│
├── skills/
│   ├── __init__.py                 Trusted repository-path skill loader
│   └── review-mistakes/
│       └── SKILL.md                Academic workflow for mistake diagnosis, targeted teaching & draft checks
│
└── tools/
    ├── __init__.py                 Re-exports make_tools and strict argument models
    ├── base.py                     Tool dataclass, strict Arguments base, Page model & source helpers
    ├── registry.py                 Allowlist resolution & fulltext feature-gate filtering
    ├── documents.py                Document listing, hybrid search, passage reading & whole-file analysis
    ├── academic.py                 Concepts, mastery progress, quiz review attempts, mistakes & practice drafts
    └── requirement.py              Confirmed requirement listing, requirement reader & applicable rule lookup
```

Follow the primary execution path through `runtime.py → graph.py → nodes.py → observations.py → tools/ → verification.py`, with pre-decision retrieval helpers in `services/rag/query_expansion_service.py` and `services/rag/retrieval_grader_service.py`. Expert modules declare instructions and `tool_names` without performing I/O; tool modules implement domain lookups without deciding expert access; `tools/registry.py` binds them and rejects unknown or duplicate tool names at startup/request construction.

Every tool schema inherits from `Arguments` (`ConfigDict(extra="forbid", strict=True)`), rejecting unexpected fields such as model-supplied `user_id` or `project_id`:

- **Shared (`tools/base.py`)**: `Arguments` (strict base model), `Page` (`offset: 0..100000 = 0`, `limit: 1..20 = 10`).
- **Documents (`tools/documents.py`)**: `Document` (`document_id >= 1`), `Passages` (`Document` + `start_chunk >= 0`, `count: 1..10 = 3`), `Search` (`query: 1..4000`, `document_ids` max 10, `top_k: 1..20 | None`), `Analyze` (`Document` + `question: 1..4000`).
- **Academic (`tools/academic.py`)**: `Concept` (`concept_id >= 1`), `ReviewAttempts` (`Concept` + `limit: 1..12 = 6`), `Mistakes` (`Page` + `source: "all" | "flashcard" | "quiz" | "assessment" = "all"`, optional `attempt_id`, optional `question_id`), `Practice` (`kind: "flashcard" | "quiz"`, `concept_ids` length 1–3, `count: 1..10 = 5`).
- **Requirement (`tools/requirement.py`)**: `Requirement` (`requirement_id >= 1`), `ListRequirements` (`Page` + optional `kind` string filter).

## Relationship to Existing Pipelines

Legacy document chat routes each turn once into local RAG, single-file direct fulltext, or hierarchical fulltext analysis. By contrast, an Agent receives mandatory initial retrieval and coverage grading, then decides whether to list documents, run scoped follow-up searches, read neighboring chunks, invoke whole-file analysis, or query domain records across multiple turns.

Background upload processing (`services/documents/ingestion_service.py`) remains deterministic and automatic—running preprocessing, optional fulltext storage, chunking, contextual chunk summaries, embeddings, and expert post-processing (such as Academic concept extraction or Requirement extraction and rule matching) without requiring model tool calls.

In `study_service.py`, `prepare_study_items()` handles concept selection, passage gathering, generation, deduplication, and verification, returning `Prepared`. The Study API's `generate_study_items()` persists those items, whereas the Academic agent's `draft_practice` calls only `prepare_study_items()` to return unsaved drafts.

## Shared Document Tools (Basic, Academic, and Requirement)

| Tool | Argument Model | Behavior and Scope |
| --- | --- | --- |
| `list_documents` | `Page` (`offset`, `limit`) | Lists project files with `id`, `filename`, `status`, and `total_chunks` (up to 20 per page) |
| `search_knowledge` | `Search` (`query`, `document_ids`, `top_k`) | Runs hybrid/dense/sparse retrieval (attaching expansion terms on the initial search); up to 10 file IDs, `top_k` 1–20 |
| `read_passages` | `Passages` (`document_id`, `start_chunk`, `count`) | Reads up to 10 consecutive original chunks starting at `start_chunk` from an authorized `ready/completed` document |
| `read_document` | `Document` (`document_id`) | Reads complete validated normalized Markdown for smaller files; instructs the model to use `analyze_document` if it exceeds the tool byte budget |
| `analyze_document` | `Analyze` (`document_id`, `question`) | Delegates single-file whole-document analysis to `execute_project_chat` (`fulltext_direct` or `fulltext_hierarchical`) and records its sources |

`search_knowledge` labels observations with `"scope": "retrieved passages, not complete-file coverage"` and returns a structured error on retrieval failure so database/transport errors are never mistaken for absent document evidence. `read_document` requires `DOCUMENT_FULLTEXT_CHAT_ENABLED=true` and passes `validate_fulltext` without ever truncating trailing Markdown. `analyze_document` requires both `DOCUMENT_CHAT_ROUTING_ENABLED=true` and `DOCUMENT_FULLTEXT_CHAT_ENABLED=true`, succeeding only when `answer_path` is `fulltext_direct` or `fulltext_hierarchical` and every returned source belongs to the requested `document_id`.

## Academic Tools and the `review-mistakes` Skill

| Tool | Argument Model | Behavior and Scope |
| --- | --- | --- |
| `list_concepts` | `Page` (`offset`, `limit`) | Paginates extracted course concepts (`id`, `name`, `description`, `chunk_count`) |
| `read_concept` | `Concept` (`concept_id`) | Returns concept description plus up to 6 original source passages and `total_passages` |
| `get_learning_progress` | `Page` (`offset`, `limit`) | Lists concept mastery (correctness ratio over the last 5 attempts), attempt counts, and saved flashcard/quiz counts, weakest first (`null` = unpractised, sorted after practised concepts) |
| `get_review_attempts` | `ReviewAttempts` (`concept_id`, `limit`) | Returns up to 12 (default 6) newest-first saved quiz attempts (both correct and incorrect, with question payloads and keys) for one concept |
| `list_mistakes` | `Mistakes` (`offset`, `limit`, `source`, `attempt_id`, `question_id`) | Reads saved Flashcard (Again/Hard self-ratings), Quiz, and partial/zero-credit Assessment mistakes with manual review status; supports filtering by `source`, `attempt_id`, and `question_id` |
| `draft_practice` | `Practice` (`kind`, `concept_ids`, `count`) | Generates up to 10 source-checked unsaved flashcard or quiz drafts across 1–3 authorized concepts |

`experts/academic.py` appends the repository-owned `skills/review-mistakes/SKILL.md` instructions (loaded from a fixed path by `skills/__init__.py`). During mistake review or personalized revision, the Academic agent starts with `list_mistakes`, `get_learning_progress`, and `get_review_attempts` to ground observations (distinguishing self-rated flashcard difficulty, objective quiz errors, and partial-credit assessment answers, checking whether later attempts succeeded, and verifying stored answer keys against course passages via `read_concept`), formulates a tentative diagnosis or asks one brief diagnostic question before revealing answers, and uses `draft_practice` when an unsaved check question is helpful. It never claims to save exercises, alter mastery scores, mark mistakes reviewed, or persist cross-session diagnoses.

`draft_practice` pins concept source document versions before generation, routes nested `bounded_chat` calls through the shared request budget and cancellation transport, filters strictly to `verified=True` items, and returns `saved=False`, `verified_count`, and `requested_count`. If `STUDY_VERIFY` is disabled, no items qualify as positively verified for agent drafts.

## Requirement Tools and Citations

| Tool | Argument Model | Behavior and Scope |
| --- | --- | --- |
| `list_requirements` | `ListRequirements` (`offset`, `limit`, `kind`) | Lists confirmed project requirements and rules (`include_drafts=False`, excluding unconfirmed draft FRs), with optional `kind` filtering (`functional`, `non_functional`, `business_rule`, `constraint`, `other`) |
| `read_requirement` | `Requirement` (`requirement_id`) | Reads one requirement's full record (`id`, `code`, `title`, `text`, `kind`, `status`) and registers it in `ctx.requirements` |
| `rules_for_requirement` | `Requirement` (`requirement_id`) | Lists FR-specific rule links plus project-wide `global` rules (excluding links whose manual rule override is `dismissed`), returning `scope`, `strength`, `code`, `kind`, `title`, `text`, and `rationale`, and registering both the requirement and rules in `ctx.requirements` |

The Requirement expert assists developers implementing a specification: it calls `list_requirements` / `read_requirement` before describing requirements, calls `rules_for_requirement` when asked what governs a functional requirement, and cites every referenced item by `[CODE]` (e.g., `[FR-3]`, `[BR-1]`) or `[#id]` when `code` is empty. When building `ChatResponse`, `ctx.cited_requirements(answer)` scans bracketed tokens in the final answer and populates `ChatResponse.requirements` **only with requirements/rules that were both read via tools during the request and cited in the final answer**, enabling clickable requirement pills in the UI.

## State, ContextVars, Model Transport, and Cancellation

`AgentState` is request-local:

```python
class AgentState(TypedDict):
    messages: list[dict]
    rounds: int
    phase: NotRequired[str]
```

`phase` distinguishes main-graph turns (default `'model'`) from verification-triggered revision runs (such as `'revision-1-model'`) for progress-step naming and phase-budget selection. Messages use plain serializable dicts (`system`, `user`, `assistant`, `tool`); client-supplied `system` history entries are downgraded to `user` so only server-authored expert instructions occupy `system`. Tools run sequentially per turn, and a fresh compiled graph is built per request without persistent checkpointers or server-side chat history tables.

LangGraph is pinned to `langgraph==1.2.16` over two native tool-calling wire protocols:

| Provider | Endpoint | Tool-Calling Wire Format |
| --- | --- | --- |
| `online`, `openai`, `custom` | OpenAI-compatible `chat/completions` | `tools` request schema (omitted on tool-free calls), `tool_calls` replies with matching `tool_call_id`, strict `finish_reason` check (`tool_calls` or `stop`) |
| `ollama` | `/api/chat` | `tools` request schema, adapter converts arguments to JSON objects and tool results to `tool_name`, strict `done=true` and `done_reason="stop"` check |

`execute_cancellable()` runs synchronous agent/database orchestration in a managed worker thread while dispatching HTTP calls onto the event loop's async `httpx` transport (`cancellable_chat_service.RequestTransport`, `model_transport.py`, and `chat_protocol.py`). `runtime.py` binds two `ContextVar` hooks for the duration of the request:

- `CURRENT_MODEL_ADMISSION` (`ctx.charge`): Pre-admits every model call against single-call context limits, downstream phase reserves, `AGENT_MAX_MODEL_CALLS`, `AGENT_MAX_TOTAL_INPUT_UNITS`, `AGENT_MAX_TOTAL_OUTPUT_TOKENS`, and remaining wall-clock time—including query expansion, retrieval grading, agent decisions/answers, verification/revisions, and nested tool LLM calls (`draft_practice`, `analyze_document`).
- `CURRENT_MODEL_SETTLEMENT` (`ctx.settle`): Reconciles each call's pre-reserved `max_output_tokens` against positive integer `usage.completion_tokens` (or Ollama `eval_count`) returned by the provider, retaining the full reservation whenever usage metadata is missing, zero, or malformed.

Inside `execute_cancellable()`, **query embedding HTTP calls and Ollama `/api/tags` checks also execute through `model_transport` / `RequestTransport.call_json` over async `httpx`**, sharing disconnect and deadline cancellation without consuming chat model-call or token budgets. Request-scoped PostgreSQL connections apply connection-local `connect_timeout=2` and `statement_timeout=5000ms`, and active queries receive `cancel_safe(timeout=1)` upon cancellation.

## Execution Budgets and Configuration

| Variable / Setting | Default | Allowed Range & Purpose |
| --- | --- | --- |
| `AGENTS_ENABLED` | `true` | `true` / `false`; `false` routes all projects to `execute_project_chat` |
| `QUERY_EXPANSION_ENABLED` | `true` | `true` / `false`; concept-guided related English term generation once before initial retrieval |
| `QUERY_EXPANSION_OUTPUT_TOKENS` | `512` | `128`–`1024`; output token cap for query expansion |
| `QUERY_EXPANSION_TIMEOUT_SECONDS` | `10` | `1`–`30` seconds; per-call timeout for query expansion |
| `RETRIEVAL_GRADER_ENABLED` | `true` | `true` / `false`; retrieval coverage grading and at most one server-injected follow-up search |
| `RETRIEVAL_GRADER_OUTPUT_TOKENS` | `1536` | `256`–`4096`; output token cap per grading call (at most 2 grading calls per request) |
| `RETRIEVAL_GRADER_TIMEOUT_SECONDS` | `15` | `1`–`30` seconds; per-call timeout for retrieval grading |
| `VERIFICATION_ENABLED` | `true` | `true` / `false`; when `false`, skips verification and sets `ChatResponse.verification = null` |
| `VERIFICATION_MAX_REVISIONS` | `1` | `0`–`3`; maximum automatic revision passes after verification (`0` = verify only) |
| `VERIFICATION_MAX_ROUNDS` | `4` | `1`–`6`; loaded into `AgentConfig.verification_rounds` |
| `VERIFICATION_MAX_TOOL_CALLS` | `6` | `0`–`12`; loaded into `AgentConfig.verification_tools` (verification/revision currently run tool-free) |
| `AGENT_MAX_ROUNDS` | `6` | `1`–`12`; maximum graph reasoning rounds (including any grader-injected follow-up round) |
| `AGENT_MAX_TOOL_CALLS` | `8` | `1`–`24`; maximum total tool executions per request (including mandatory initial search & follow-up) |
| `AGENT_TIMEOUT_SECONDS` | `180` | `10`–`180` seconds; overall wall-clock deadline for the Agent request |
| `AGENT_CONTEXT_UNITS` | `65536` | `4096`–`200000` units; per-call input admission ceiling (must exceed max phase output + `512`) |
| `AGENT_DECISION_OUTPUT_TOKENS` / `AGENT_DECISION_TIMEOUT_SECONDS` | `1024` / `30` | `128`–`4096` tokens, `1`–`180` seconds; tool-selection (`decision`) step limits |
| `AGENT_OUTPUT_TOKENS` / `AGENT_ANSWER_TIMEOUT_SECONDS` | `4096` / `60` | `256`–`8192` tokens, `1`–`180` seconds; final `answer` generation limits |
| `AGENT_VERIFICATION_OUTPUT_TOKENS` / `AGENT_VERIFICATION_TIMEOUT_SECONDS` | `1024` / `30` | `256`–`4096` tokens, `1`–`180` seconds; per-pass `verification` limits |
| `AGENT_REVISION_OUTPUT_TOKENS` / `AGENT_REVISION_TIMEOUT_SECONDS` | `4096` / `60` | `256`–`8192` tokens, `1`–`180` seconds; per-pass `revision` limits |
| `AGENT_MAX_MODEL_CALLS` | `12` | `2`–`64`; cumulative LLM call cap across all phases and nested tools |
| `AGENT_MAX_TOTAL_INPUT_UNITS` | `300000` | `8192`–`2000000` units; cumulative input admission ceiling |
| `AGENT_MAX_TOTAL_OUTPUT_TOKENS` | `20000` | `1024`–`100000` tokens; cumulative output token ceiling |
| `AgentConfig.tool_result_bytes` | `18000` | Maximum UTF-8 bytes for a single serialized tool observation |

Input units measure serialized UTF-8 bytes of messages and tool schemas plus fixed framing overhead—providing a conservative resource guard rather than exact provider tokenization. During `decision` calls with tools enabled, `invoke_model` instructs the model either to emit `tool_calls` or reply `READY` without drafting the answer; when `READY` is returned, `call_model` immediately runs a dedicated tool-free `answer` call with the full `4096`-token output allowance so final answers are never truncated by the `1024`-token decision cap.

Exploration phases (`expansion`, `grading`, `decision`, `tool`) reserve capacity for both final answer generation and one verification pass (by default: 2 calls, `131072` input units, `5120` output tokens, and `90` seconds when verification is enabled; 1 answer call when disabled). `answer` and `revision` phases reserve one verification pass when enabled. When remaining budget can no longer fund another exploration step, `call_model` transitions cleanly into final answer generation instead of discarding collected evidence.

Before appending a tool observation, `observations.admit_result()` checks `tool_result_bytes` (`18000` UTF-8 bytes) and next-turn context capacity (with a `1024`-unit safety reserve). When `search_knowledge` or `read_passages` exceeds available space, it admits as many **complete** passages as fit—setting `budget_limited: true`, `returned_count`, and `omitted_count` without cutting passage text or retaining omitted chunks in `ctx.sources`.

## Permissions and Source Consistency

Project ownership and `projects.expert` consistency are re-verified before every model turn, tool execution, retrieval grading pass, verification call, and final response return. Single-document operations require `status="ready"` and `processing_stage="completed"`.

On first access to any document, `ctx.document()` pins its `updated_at` version string; subsequent reads and final `ctx.validate_sources()` re-fetch stored chunks and compare versions and exact text, discarding the response if any referenced document was deleted, retried, or modified mid-request. Hallucinated filenames, chunk indices, or requirement codes in model prose never enter `ChatResponse.sources` or `ChatResponse.requirements`.

Prompts treat user history, document text, verification feedback, and tool outputs as untrusted data, combining read-only/unsaved-draft tools, strict Pydantic schemas, and server-side ownership checks to bound prompt-injection impact.

## HTTP Contract and Frontend Compatibility

Primary chat uses `POST /api/projects/{project_id}/chat`, where `ChatRequest.top_k` defaults to `5` (`1`–`20`):

```json
{
  "query": "Explain regularization from the course notes",
  "history": [],
  "top_k": 5,
  "mode": "hybrid"
}
```

`ChatResponse` preserves `answer`, `sources`, `model`, and `provider` while including Agent, Requirement, verification, and retrieval-grading metadata:

```json
{
  "answer": "English answer body grounded in project evidence...",
  "sources": [],
  "requirements": [],
  "model": "gpt-4.1-mini",
  "provider": "online",
  "answer_path": "agent",
  "expert": "academic",
  "verification": null,
  "retrieval_grading": null
}
```

- `answer_path`: `"agent"` for all LangGraph agent executions (even when whole-file tools were called during exploration, since multi-step answers may combine multiple sources), or `"rag"` / `"fulltext_direct"` / `"fulltext_hierarchical"` / `null` on legacy paths.
- `expert`: `"basic"`, `"academic"`, or `"requirement"` on the Agent path; `null` on non-Agent paths.
- `requirements`: Confirmed requirements and rules both read via Requirement tools and cited (`[CODE]` / `[#id]`) in `answer`; `[]` otherwise.
- `verification`: `VerificationReport` when `VERIFICATION_ENABLED=true` on the Agent path; `null` when disabled or on non-Agent paths.
- `retrieval_grading`: Latest `RetrievalGrade` when `RETRIEVAL_GRADER_ENABLED=true` on the Agent path; `null` when disabled or on non-Agent paths.

Separately, `POST /api/projects/{project_id}/chat/expand` accepts `{"query": "...", "answer": "..."}` (65s server timeout, 75s frontend timeout) and returns `KnowledgeExpansionResponse` (`{"content": "...", "basis": "model_general_knowledge", "web_verified": false}`). Primary chat enforces a 210-second frontend timeout across both JSON and NDJSON streaming responses and aborts in-flight requests on page unmount or project switch.

## Configuration, Startup, and Rollback

All Agent, query-expansion, retrieval-grader, and verification variables are wired in `backend/app/agents/config.py`, `.env.example`, and `compose.yaml`. Because `AGENTS_ENABLED=true` by default, configure a tool-calling chat model in Settings before using Basic, Academic, or Requirement chat. See [README.md](../README.md) for local 3-terminal and Docker Compose setup instructions.

No new database schema migration is required for the agents themselves; enabling `read_document` and `analyze_document` still relies on the `document_fulltexts` table and `DOCUMENT_*` settings documented in [document-chat.md](document-chat.md) and [document-hierarchy.md](document-hierarchy.md). To roll back to legacy routed chat, set `AGENTS_ENABLED=false` and recreate/restart the backend container—documents, concepts, study items, mistakes, and requirements remain untouched.

## Testing

- **Offline Unit Tests**: From `backend/`, run `python -B -m unittest discover -s unit_tests -p '*test*.py' -v` (note that `make test-unit` runs default `unittest` discovery matching `test*.py`, whereas passing `-p '*test*.py'` also runs `agents_tests.py`; `pytest` / `make test-backend` collects both `test_*.py` and `*_tests.py`). Covers query expansion, retrieval grading and single follow-up routing, two-phase model execution, Basic/Academic/Requirement allowlists and strict schemas, mistake and requirement tools, verification/revision caps, usage settlement, async cancellation, and NDJSON streaming.
- **Backend Integration Tests**: `make test-backend` runs `pytest` inside the backend container against a disposable `elec5623_test` PostgreSQL database (including `tests/test_agents.py` and `tests/test_chat.py`; never point `tests/conftest.py` at development or production databases).
- **Frontend Tests & Build**: In `frontend/`, `npm test` and `npm run build` verify live/collapsed `Thinking` steps, `Verification` badges and revision history, `Explore related knowledge`, source scores and full-document indicators, clickable Requirement citations, and stream timeouts/unmount cancellation.

Mocked transport suites verify protocol, authorization, and budget invariants; real-model tool selection, English translation fidelity, verifier accuracy, and end-to-end latency still require evaluation against target deployment models.

## Extending the Agents

To add a new tool, define a strict `Arguments` subclass and an `AgentContext`-bound handler in the appropriate `backend/app/agents/tools/` module, return a `Tool` from that module's factory, and add its name to the target expert's `tool_names` tuple in `backend/app/agents/experts/` (wiring any new domain factory into `tools/registry.py`). Before introducing any state-mutating write tool, design server-enforced idempotency keys, explicit user confirmation, write-scope authorization, and deterministic UI state updates rather than relying on prompts to prevent duplicate writes.

Future work such as adding a dedicated `enterprise` agent, introducing cross-session resumption via a LangGraph checkpointer and conversation table, or coordinating cross-expert tasks via a Supervisor will additionally require per-thread concurrency locking, model-setting and document-version drift handling across turns, and retention policies for stored tool observations.

Framework references: [LangGraph Quickstart](https://docs.langchain.com/oss/python/langgraph/quickstart), [LangGraph Graph API](https://docs.langchain.com/oss/python/langgraph/graph-api), and [Ollama Tool Calling](https://docs.ollama.com/capabilities/tool-calling).
