# Concept-guided expansion and retrieval grading

The Agent path uses the selected chat model for expansion, retrieval grading, decisions,
answer generation and answer verification. Retrieval grading evaluates evidence before
answer generation; answer verification checks the resulting answer afterward.

## Flow

1. Read up to 20 authorized concept/document associations from ready, non-deleted documents.
   Supply at most 4,000 UTF-8 bytes of concept hints to the expansion model.
2. Generate up to five related English terms in one model call. For example, leadership
   plus a Company concept can suggest departments, job roles, job grades and reporting structure.
   These associations are search hypotheses, not document facts.
3. Run one hybrid retrieval, requesting five chunks. Dense search embeds the original
   question plus related terms. Sparse search reserves at most eight of its 24 word slots
   for additional terms. The complete original question remains the answer target.
4. Grade the admitted original passages against the original question. Expansion terms
   and concept hints are not supplied as evidence to the grader.
5. If coverage is partial/insufficient and the grader suggests a focused query, the server
   may issue one follow-up search (`retrieval_grader_followup`). It preserves the original
   question, the latest valid search's document-ID scope, authorization checks, tool limits
   and remaining budget, consuming one reasoning round (`AGENT_MAX_ROUNDS`, default `6`) in
   addition to one tool call (`AGENT_MAX_TOOL_CALLS`). The follow-up requests five chunks
   and does not repeat expansion.
6. Reassess changed evidence, with a maximum of two grading model calls per request.
   The Agent can still use its existing bounded tools. Generate the answer and run the
   existing answer verifier, with at most one answer revision by default.

Concept extraction is currently part of Academic document processing. Expansion uses
saved concepts when available; projects without concepts use question-only related-term
inference. This feature does not run concept extraction or regenerate document embeddings.
The concept hint list is bounded and does not guarantee complete project-topic coverage.

## Assessments and failure behavior

Passages are labeled `relevant`, `partial`, or `irrelevant`. Collective coverage is
`sufficient`, `partial`, `insufficient`, or `unavailable`. Reports include a short English
summary, missing aspects, an optional focused query and the number of graded passages.

Every model-supplied passage identifier must match an input passage exactly, with no
duplicates or omissions. The grader receives at most 20 whole passages and 24,000 UTF-8
bytes of serialized evidence; it never silently truncates a passage. An assessment of
only a subset cannot approve the entire retrieved set as sufficient.

Original passages remain available for provenance and independent answer verification.
Bounded assessment feedback tells the answer model to avoid irrelevant passages and
address missing evidence. Grading does not overwrite RRF retrieval scores or prove factual accuracy.

Unchanged evidence reuses its assessment, including unavailable assessments; ranking-score
changes alone do not trigger another call. New evidence after the two-call cap is explicitly
unavailable rather than inheriting a stale sufficient assessment. No passages means
insufficient evidence without an LLM call. Model errors, invalid output and budget exhaustion
produce an unavailable assessment and retain evidence. Cancellation and source/access changes
still terminate the request. Expansion failure uses the original question without retrying.

English output checks reject non-Latin prose and control characters while allowing English
typography. They are format checks, not a semantic language or correctness guarantee.

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `QUERY_EXPANSION_ENABLED` | `true` | Enable once-per-request expansion |
| `QUERY_EXPANSION_OUTPUT_TOKENS` | `512` | Expansion output cap |
| `QUERY_EXPANSION_TIMEOUT_SECONDS` | `10` | Expansion timeout |
| `RETRIEVAL_GRADER_ENABLED` | `true` | Enable grading and grader-directed follow-up |
| `RETRIEVAL_GRADER_OUTPUT_TOKENS` | `1536` | Output cap per grading call |
| `RETRIEVAL_GRADER_TIMEOUT_SECONDS` | `15` | Timeout per grading call |

The two-call grading cap and one grader-directed follow-up cap are enforced by the server.
Expansion and grading both use the cancellable transport, cumulative model-call/input/output
limits, usage settlement and answer/verification reservations. The overall defaults remain
12 model calls and 180 seconds. These optional stages can be skipped when budgets are low.
Embedding HTTP calls inside `execute_cancellable` share the cancellable `model_transport`
without consuming chat model-call budgets, while request-scoped database queries apply
connection-local timeouts and `cancel_safe` cancellation.

The new stages apply to the Agent entry point. Legacy RAG and the independent retrieval
API do not automatically invoke them. Set either feature flag to `false` independently.

## API and interface

`ChatResponse.retrieval_grading` contains the latest structured retrieval assessment,
separate from `verification`, which evaluates the answer. It is `null` both when grading
is disabled and whenever chat uses a non-Agent path (such as `enterprise` projects or
`AGENTS_ENABLED=false`).
Thinking shows “Preparing search terms” and “Assessing retrieved evidence” as distinct
English activities, including unavailable assessments and expansion fallback.

Implementation entry points:

- `backend/app/services/rag/query_expansion_service.py`: concept hints and related-term generation.
- `backend/app/services/rag/retrieval_grader_service.py`: evidence assessment, validation and caching.
- `backend/app/agents/nodes.py`: bounded follow-up routing and assessment feedback.
- `backend/app/schemas/retrieval_grading.py`: reply and response contracts.

## Validation

Tests cover concept access isolation, unready documents, related-term prompts, English
output, exact passage IDs, coverage consistency, unavailable results, unchanged-evidence
caching, omitted evidence, budgets, cancellation, single-follow-up routing and HTTP streaming.
Provider responses are mocked. Real-model retrieval quality and latency still require
evaluation on representative questions and documents.

## Contextual document embedding consistency

### Current retrieval contract

The primary retrieval path is query embedding → bounded dense/sparse queries → RRF →
optional reranker → final top-k. `repositories/retrieval.py` owns SQL branch execution
and diagnostics; `database.hybrid_search_chunks` and the old `search_backend` imports
remain compatibility entry points.
There is no all-project chunk scan or substring fallback after a database error.
`RetrievalResponse.status` distinguishes `ok`, `empty`, `degraded`, and `failed`;
warnings, active branches, branch statuses and candidate counts describe execution.
A database failure is never converted into successful empty evidence. Agent tools
return a retrieval error without admitting evidence; legacy RAG stops before generation.

Reranking is wired into retrieval but defaults off. Its original query and evidence
text are preserved; RRF scores and rerank scores are separate. When enabled, retrieval
requests `min(100, max(20, 4 * top_k))` fused candidates before selecting final top-k.
Unavailable weights or invalid reranker output retain RRF order and report degradation.
Install the pinned runtime dependencies, then explicitly download model weights:

```sh
docker compose run --rm --no-deps backend python -m app.services.llm.reranker_backend
```

Set `RERANKER_ENABLED=true` and recreate the backend to enable it. Compose stores the
weights in the `reranker_models` volume. No weight downloads occur during chat.

`query_fusion_service.py` and `core/sparse_search.py` are experimental helpers, not
enabled pipeline stages. Pending integration expectations are preserved under
`backend/specifications`; they are not reported as passing current-version coverage.

### Test entry points

`make test-unit` runs `python -m unittest discover -s unit_tests -q` in `backend/`,
which discovers `test*.py` files (pass `-p '*test*.py'` under `unittest` to also include
`agents_tests.py`). `make test` (and `make test-backend`) runs `pytest` across both
`backend/tests` and `backend/unit_tests` (collecting both `test_*.py` and `*_tests.py`),
followed by frontend tests in `make test`. The Docker test command
requires recreating the backend after adding the unit-test bind mount. Provider calls
are mocked in the default suites. Real-model reranking and the two standalone pgvector
fixtures are opt-in and reported as skipped unless their environment variables are set.

The default API integration fixture creates/drops `elec5623_test`; use a disposable
PostgreSQL server for the complete suite. The standalone vector fixtures require databases
named `contextual_index_test` and `embedding_test` via `TEST_CONTEXTUAL_DATABASE_URL`
and `TEST_EMBEDDING_DATABASE_URL`, respectively. They must start empty.

### Input and rebuild behavior

Document persistence is split into `repositories/documents.py` (lifecycle and status),
`document_chunks.py` (source chunks), `embedding_index.py` (index provenance and atomic
replacement), and `retrieval.py` (search). Shared project locking and vector serialization
live in `repositories/common.py`. Repositories receive an explicit connection factory;
they do not import `database.py`, routers, or model services. Existing `database.py`
functions preserve their signatures and bind the current connection factory when called.
Document deletion receives Requirements/study cleanup hooks from that facade and runs
them on the same connection, so cleanup failures still roll back the whole deletion.
Schema initialization and other domains remain in `database.py` for later migrations.

Document uploads and retries schedule
`services/documents/ingestion_service.process_document_in_background`. The service
owns preprocessing → chunking → contextual summaries → embeddings → expert analysis
and stage-specific status transitions. Its background entry point marks unexpected
failures and runs project-level post-analysis. Startup recovery also lives in this
service. `routers/documents.py` retains request validation, access checks, original-file
upload/download, document creation/retry and task scheduling; it does not run the
processing stages itself. This extraction does not change chunking, summary budgets,
embedding inputs, storage format or HTTP responses.

Upload and reindex both use `app/core/embedding_input.py` to construct the same input:
`【Context】{chunk summary}`, then `context_header`, then the original chunk body,
separated by two newlines. Each component is trimmed; missing summary/header components
are omitted. The stored body, summary, header, chunk IDs and source offsets remain unchanged.
Reindex reuses stored summaries; it does not regenerate summaries or rerun document analysis.

New contextual summaries have a per-chunk budget of `floor(estimated_body_tokens / 10)`.
Both body and summary counts use the existing language-aware chunker estimate, not the
provider's exact tokenizer. The prompt includes each budget, and generated output is
trimmed locally to enforce it. Short summaries are not padded; zero-budget chunks get
no summary and do not require a model call. The budget covers summary text only, excluding
the context label and structural header. Document/chunk previews remain capped at
28,000/1,200 characters. Existing saved summaries are not rewritten by this policy or
by reindexing; re-ingestion generates summaries under the new limit.

New vectors record the provider/model/endpoint fingerprint, dimension, input strategy
`chunk-context-header-body-v1`, and SHA-256 of the assembled input. Startup adds these
columns idempotently. Existing vectors retain unknown provenance until rebuilt.

- `GET /api/projects/{project_id}/documents/{document_id}/embedding-index` reports
  index coverage and whether stored input fingerprints and model settings match.
- `POST /api/projects/{project_id}/documents/{document_id}/embedding-index/rebuild`
  synchronously rebuilds a ready, completed document using current embedding settings.
  All vectors must be valid and have the same dimension. The transaction checks the
  document version and saved chunk body/summary/header before replacing any vectors.
  Failed generation or a write failure preserves the previous index; concurrent changes
  return 409 and unavailable embeddings return 503.

These routes use the existing user/project access checks. The document chunk viewer shows
index coverage and a Rebuild index button. Rebuilding is explicit, not automatic, and uses
the configured embedding provider. Empty documents cannot be rebuilt. Metadata checks
report consistency. Retrieval passes the current model/input strategy and actual query
dimension to storage. Dense search excludes unknown or mismatched profiles and guards
the distance calculation against mixed dimensions. Sparse search remains available for
legacy chunks. Both branches exclude deleted or unfinished documents, and disabled
branches cannot contribute candidates. These checks cannot verify that a remote model
has not changed behind the same endpoint/model name. Older chunks without summaries are rebuilt with their saved
header/body only; acquiring contextual summaries requires a separate ingestion pass.


### Shared model transport

`services/llm/model_transport.py` owns bounded JSON GET/POST requests for bounded chat,
ordinary `chat_complete`, chunk summaries, document/query embeddings, legacy RAG
generation and settings connection diagnostics. Ollama model-list checks use GET
without a request body and share request-scoped cancellation. Both sync
and async paths cap replies at 2 MiB and classify HTTP, timeout, connection and invalid
JSON/envelope failures using `ModelServiceError.code` (plus HTTP `status_code`).
Provider error bodies are not copied into these exception messages. Domain services
still own prompts, request options and output parsing; `chat_protocol.py` holds the
strict request/completion rules shared by sync and async bounded chat.

`cancellable_chat_service.RequestTransport` registers and joins raw JSON requests as
well as bounded chat calls. Embedding, retrieval, indexing and summary wrappers
propagate `ModelRequestCancelled` rather than treating cancellation as missing data.
Raw requests share cancellation, but do not participate in bounded chat's model
admission/settlement accounting. Ordinary background ingestion uses synchronous HTTP.
Summary JSON-mode fallback is limited to HTTP 400/422 and uses the original 30-second
deadline; authentication, rate-limit and server failures are not retried that way.

Settings diagnostics preserve model lists, latency, dimension checks and vector samples.
Empty/malformed chat replies and invalid vectors cannot be reported as verified.
Failures expose `error_code` and `http_status` without copying provider error bodies.
Ollama embedding diagnostics retry the newer `/api/embed` endpoint only when the old
endpoint returns HTTP 404/405; rate limits, authentication and server failures stop.
Legacy RAG keeps its existing prompt, history window and provider request options,
while empty or malformed answers fail explicitly. Model configuration checks, contextual
summary generation and RAG orchestration no longer branch on `PYTEST_CURRENT_TEST`
or private test flags. Tests inject provider responses at the transport boundary;
summary prompt construction/parsing/budgets and RAG prompt construction still execute.
The API client fixture supplies document-model I/O, while endpoint tests use their
local HTTP server. Logging may still detect pytest to reduce test output; it does not
change business results.
Docling preprocessing remains a separate HTTP service outside the model transport.
This extraction does not change chunking, embedding input construction, persisted
vectors or automatically rebuild any index.
