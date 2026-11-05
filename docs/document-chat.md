# Minimal document chat: deployment and validation

This batch saves normalized Markdown and adds silent LLM routing and budgeted,
single-file answers. It adds no UI controls and no Chat request fields. Because
`AGENTS_ENABLED=true` by default, `basic`, `academic`, and `requirement` projects
dispatch to LangGraph agents (`execute_agent_chat`, which reaches `execute_project_chat`
when invoking the `analyze_document` tool), whereas direct `execute_project_chat`
dispatch handles `enterprise` projects or explicit rollback (`AGENTS_ENABLED=false`).
The optional query-time hierarchy is documented in [document-hierarchy.md](document-hierarchy.md).
Neither batch adds response caching or automatic legacy fulltext backfill; upload ingestion
additionally runs per-chunk contextual summary generation (`generate_chunk_summaries` saved
to `document_chunks.summary`) and expert analysis (`analyse_document` / `after_analysis`).

## Configuration

All three switches default to `false`. Only the literal strings `true` and
`false` are accepted. Set these in the **backend process environment**, not the
frontend. The six `DOCUMENT_*` variables are now forwarded by the base Compose
`backend.environment` whitelist. Changing `.env` requires backend container
recreation to update the running process environment.

```dotenv
DOCUMENT_FULLTEXT_ENABLED=true
DOCUMENT_CHAT_ROUTING_ENABLED=true
DOCUMENT_FULLTEXT_CHAT_ENABLED=true
DOCUMENT_CHAT_MODEL_LIMITS='{"online/gpt-4.1-mini":{"context_tokens":32768,"max_output_tokens":2048,"timeout_seconds":60}}'
DOCUMENT_CHAT_ROUTER_OUTPUT_TOKENS=256
DOCUMENT_CHAT_ROUTER_TIMEOUT_SECONDS=15
```

Note: the built-in application and `compose.yaml` default for
`DOCUMENT_CHAT_ROUTER_TIMEOUT_SECONDS` is `10` seconds (`15` above is an example `.env` override).

The `.env` value is one line wrapped in single quotes; Compose removes those
quotes and passes the JSON string to the application. A shell assignment can
also use single quotes around the JSON. Keys are the exact lower-case
Settings provider plus `/` plus the exact Settings model name. For example:

```json
{
  "online/gpt-4.1-mini": {
    "context_tokens": 32768,
    "max_output_tokens": 2048,
    "timeout_seconds": 60
  }
}
```

The current Settings row was checked read-only: provider `online`, model
`gpt-4.1-mini`, endpoint host `api.openai.com`. No key was selected or printed.
The application key is exactly `online/gpt-4.1-mini`; `openai/gpt-4.1-mini`
would not match a Settings provider of `online`.

Official OpenAI documentation checked on 2026-10-06 specifies 1,047,576 context
and 32,768 maximum output tokens for this model:
https://developers.openai.com/api/docs/models/gpt-4.1-mini
The configured 32,768 application context, 2,048 output and 60-second timeout
are conservative application limits, not a claim about available account quota
or measured latency. Routing separately uses 256 output tokens and a 10-second default timeout (15 seconds in the example `.env` override above).
After output/safety reservation, 30,208 admission units remain for the complete
message set including its framing. No live endpoint/model request was sent. Models, endpoint and API key
come from existing per-user Settings; there is no second model/key configuration.
Context/output must be positive integers, context at most 1,000,000 and greater
than output plus 512; answer timeout must be positive and at most 180 seconds.
Router output is 32–1024, router timeout is positive and at most 60 seconds.

Budget admission uses **UTF-8 bytes plus 32 units per message and 32 framing
units**, reserving output and 512 safety units. This is conservative for typical
byte/subword tokenizers, but is not actual token usage and is not a universal
proof about custom tokenizers or server chat templates. It may reject text that
would fit with exact tokenization. No input text is cut to make it fit. The new
path retains all supplied history as data; the unchanged client still sends six
messages. Local RAG through the enabled router uses the same configured bounded
answer transport while retaining existing Top-K retrieval.

Router requests set their own output/timeout independently of final-answer
settings. Ollama receives `num_ctx` and `num_predict`; OpenAI-compatible providers
receive `max_tokens`. Both require an explicit normal stop (`done=true` and
`done_reason=stop`, or `finish_reason=stop`). Missing/length/filter stop metadata
is an error, not a successful complete answer. Provider adapters needing different
parameters or stop metadata are not silently accepted. Inside `execute_cancellable()`
(`cancellable_chat_service.py`), chat and model requests run over an async `httpx`
transport (`model_transport.py` + `chat_protocol.py`, with `bounded_llm_service.py`
acting as the dispatcher and synchronous fallback when no async `RequestTransport`
is active). Generation is serialized per backend event loop/process. A semaphore wait
counts toward the call deadline; response reads update the socket deadline. There are
no automatic retries. A normal single-file fulltext request makes one routing call
plus one answering call, with no embedding call. Over-budget fulltext requests
(when hierarchy is disabled or ineligible) return an explanation without an answer
call; `clarify` or `unclear` routes fall back to `execute_rag_chat` rather than
stopping without generation.

If routing is disabled, the existing RAG works without these profiles. If routing
is enabled but its current model profile is missing/invalid, RAG remains available
with an explicit configuration-error notice that the response is only Top-K and
not a complete-file answer. Exact mentioned authorized filenames are still
filtered in that fallback. Other route/transport failures are explicit HTTP errors.
Turning off fulltext answers does not disable routed local questions.

## Migration and deployment (not performed by this batch)

`backend/app/fulltext_schema.sql` is additive and idempotent. It creates
`document_fulltexts` keyed by document ID, with exact Markdown, SHA-256 of UTF-8,
server-generated version, completeness, converter name, notes and source ranges.
Fresh databases also get it from `backend/database/init.sql`. Existing databases
can apply the standalone SQL before enabling features:

```bash
# Adapt the non-secret database/user names to your deployment.
docker compose exec -T db psql -U elec5623 -d elec5623 -v ON_ERROR_STOP=1 < backend/app/fulltext_schema.sql
```

The application also applies the idempotent SQL on startup when either saving or
fulltext answering is enabled. With switches disabled it does not add this table
to an existing database. The new table does not modify existing documents/chunks.
No legacy rows are backfilled. Retry deletes an existing fulltext row along with
old chunks; it also works before the new table exists. Application document deletion
soft-deletes `project_documents` (`status='deleted'`, `deleted_at` set) and deletes
`document_chunks`, which causes `validate_fulltext` to block any retained fulltext row
(while hard SQL row deletion on `project_documents` cascades via `ON DELETE CASCADE`).

The base `compose.yaml` now forwards all six variables while retaining existing
Docker, storage, networking and Docling configuration. No additional override is
needed solely for these variables. `.env` remains ignored by Git and only the
six document variables were changed; other configuration bytes were preserved.

## Windows PowerShell deployment

Run from the repository root. These commands are provided for deployment and
were **not** executed against the existing database/backend in this configuration
batch. They work without Bash input redirection or embedded Python snippets.
The resolved Compose object is assigned to a variable; do not print it because
it contains other secret environment values.

```powershell
$ErrorActionPreference = "Stop"

docker compose config --quiet
if ($LASTEXITCODE -ne 0) { throw "Compose configuration is invalid" }

$documentComposeJson = (docker compose config --format json) -join "`n"
if ($LASTEXITCODE -ne 0) { throw "Cannot resolve Compose configuration" }
$documentCompose = $documentComposeJson | ConvertFrom-Json
$documentDbUser = $documentCompose.services.db.environment.POSTGRES_USER
$documentDbName = $documentCompose.services.db.environment.POSTGRES_DB
Remove-Variable documentComposeJson, documentCompose

docker compose up -d --wait db
if ($LASTEXITCODE -ne 0) { throw "Database is not ready" }

docker compose cp .\backend\app\fulltext_schema.sql db:/tmp/document-fulltext-schema.sql
if ($LASTEXITCODE -ne 0) { throw "Cannot copy migration SQL" }

docker compose exec -T db psql -U $documentDbUser -d $documentDbName -v ON_ERROR_STOP=1 -f /tmp/document-fulltext-schema.sql
if ($LASTEXITCODE -ne 0) { throw "Fulltext migration failed; backend was not recreated" }

docker compose exec -T db psql -U $documentDbUser -d $documentDbName -v ON_ERROR_STOP=1 -c "SELECT 'public.document_fulltexts'::regclass;"
if ($LASTEXITCODE -ne 0) { throw "Migration verification failed" }

docker compose up -d --no-deps --build --force-recreate --wait backend
if ($LASTEXITCODE -ne 0) { throw "Backend deployment failed" }

docker compose exec -T backend printenv DOCUMENT_FULLTEXT_ENABLED DOCUMENT_CHAT_ROUTING_ENABLED DOCUMENT_FULLTEXT_CHAT_ENABLED DOCUMENT_CHAT_MODEL_LIMITS DOCUMENT_CHAT_ROUTER_OUTPUT_TOKENS DOCUMENT_CHAT_ROUTER_TIMEOUT_SECONDS
if ($LASTEXITCODE -ne 0) { throw "Cannot inspect document configuration" }

docker compose ps backend db
```

Retain the deployment's existing Compose override files if it uses an explicit
`-f` set. The default `docker compose` command includes normal default overrides.
Backend `--no-deps` assumes the existing Redis/storage dependencies remain ready.
Recreation updates environment variables; restarting the existing container does
not. Allow current upload background tasks to finish before backend recreation.
The startup hook also applies this idempotent migration when either fulltext
saving or answering is enabled, so existing databases are not dependent on the
first-start `init.sql`. The explicit migration above makes upgrade failure visible
before backend recreation. It creates a table and does not backfill any document.
No frontend rebuild, new dependencies or model invocation is needed to verify
these deployment settings. The health check does not call models.

Configuration-batch verification: actual Compose resolution passed, only the
six-variable whitelist was displayed, `model_limits` parsed the rendered JSON
under `online/gpt-4.1-mini`, all three feature switches parsed, and the exact
input admission boundary passed. No production migration/recreation was run.

Rollback: set routing and fulltext-answer switches to `false`, then reload those
environment settings through the normal deployment procedure. Original RAG remains
available. The fulltext table can remain in place. Saving can remain enabled or
be disabled separately; no destructive rollback is needed.

## Normal upload trigger

Existing upload button/request → authenticated project ownership check → original
file stored through existing S3/local backend → processing document row → in-process
background task (`services/documents/ingestion_service.py`) → configured preprocessor →
exact normalized Markdown and metadata saved (if enabled) → existing chunker → exact
chunk-to-Markdown ranges saved → per-chunk contextual summary generation
(`generate_chunk_summaries` saved to `document_chunks.summary`) → embedding/chunk
insert → expert analysis (`analyse_document` / `after_analysis`) → `ready/completed`.

Offsets are half-open Python character offsets into the saved Markdown, not byte
indices or PDF/page coordinates. `locate_chunks` and `validate_fulltext` verify
exact `markdown[start:end]` matching while supporting monotonic overlapping chunks
and verified prepended Markdown table headers; invalid or unlocatable chunks fail
processing instead of guessing positions.
`complete` means the converter reported completion and its text pipeline completed;
it does **not** assert lossless OCR, formatting, or semantic preservation. Docling
partial success persists `partial` plus notes. Unknown converters default to
`unknown`. Partial/unknown conversions cannot produce a complete-file answer.

Fulltext saving errors fail upload processing explicitly. A failed task can use
the existing retry operation; retry reprocesses its original as before, invalidates
the old fulltext and generates a fresh version. Disabling fulltext saving leaves the
standard upload pipeline operational.

## Chat trigger and failure behavior

With `AGENTS_ENABLED=true` (default), `basic`, `academic`, and `requirement` projects
dispatch to LangGraph agents (`execute_agent_chat`), reaching `execute_project_chat`
when the agent invokes `analyze_document`. Direct `execute_project_chat` dispatch
handles `enterprise` projects or `AGENTS_ENABLED=false`:

Existing Chat request → auth/project checks → bounded silent intent LLM → parse
small intent/scope/ID result → authorized catalog membership and database ownership,
project and `ready/completed` checks → routed local RAG (`execute_rag_chat`) OR
single-file fulltext (`fulltext_direct` / `fulltext_hierarchical`).
When filenames are literally mentioned in `query`, strict pre-ranking `document_ids`
SQL filtering applies **before** ranking/LIMIT; when document IDs are inferred only
from conversation history (`scope='files'` without literal filename mention), retrieval
uses `preferred_document_ids` dual-retrieval interleaving. Retrieval fallback scans
were removed—IDs selected by a model never bypass server ownership.
`clarify` or `unclear` routes execute `execute_rag_chat`. Multi-file or unscoped
non-local routes (`overview`, `analysis`, `enumeration` where `scope != 'files'` or
`len(ids) != 1`) execute `execute_rag_chat` and prepend the partial-coverage banner
(`"This answer is built from the best-matching passages rather than a whole file. Name one file for a complete read."`).

Fulltext path loads only the stored version. It validates complete conversion,
SHA-256, chunk count and exact source ranges; all normalized Markdown is sent in
one answer request only if the full prompt fits. Oversized text asks for local or narrower scope when the optional hierarchy is
disabled; enabled overview/analysis can use the bounded query-time hierarchy. Old files without a row get a normal explanation; Chat never
reruns preprocessing. Version/permission/status/hash/range checks are repeated
before returning the answer, so deletion or retry during generation discards it.

An exhaustive request is distinguished from overview/analysis. Its prompt must
not substitute a summary, and output truncation is rejected. Semantic omissions
remain a model-quality risk; a normal stop is not proof of exhaustive coverage.

Returned sources are actual stored chunks validated against the supplied Markdown.
They retain real chunk indices, with `score: null` because fulltext inclusion has
no retrieval rank. Local RAG retains actual RRF scores. `ChatRequest` remains
compatible (`top_k` defaults to `5`), while `ChatResponse` includes nullable
`answer_path` (`"rag"`, `"fulltext_direct"`, `"fulltext_hierarchical"`, or `"agent"`),
plus `requirements`, `expert`, `verification`, and `retrieval_grading`. When
`answer_path` is `"fulltext_direct"` or `"fulltext_hierarchical"`,
`SourcesAccordion.tsx` displays `"Answered based on the full document."` alongside
expandable chunk evidence, labeling null scores as `not retrieval-scored` and
formatting numeric retrieval scores to four decimal places. Fulltext direct,
hierarchical, RAG, and Agent prompts all mandate **English-only** output (translating
non-English source text while preserving exact filenames, citation identifiers, and
code). Supplied chunks in `sources` represent original passages, not claim-by-claim
fact-support verification (which is handled separately on the Agent path by `verification`).
No synthetic zero scores, positions or model-generated provenance are used.

## Offline verification

The added suite is `backend/unit_tests/test_document_chat.py` (standard-library
unittest, no pytest or database fixtures). It forbids accidental network and
psycopg connections and uses explicit model/HTTP/storage/database mocks. Run with
existing backend dependencies:

```bash
cd backend
python -B -m unittest discover -s unit_tests -v
```

Alternatively, copy the backend into a temporary container built from the existing
backend image and run that command with `--network none`; do not run the original
`tests/conftest.py` against development resources. The separate
`unit_tests/run_postgres_check.sh` is **only for an ephemeral pgvector/PostgreSQL
container** with no network or persistent volumes. It verifies fresh schema,
legacy migration twice, no backfill, version storage, deletion cascade and actual
scoped dense Top-K SQL where the out-of-scope document is more similar.
`generate_scope_sql.py` and `scope_check.sql` were generated from the original
`database.py` query builder prior to the `repositories/retrieval.py` split; keep
that split in mind if regenerating SQL fixtures.

Historical batch validation: 56 offline unittest cases, isolated PostgreSQL migration and
ranking checks, frontend type/build and frontend tests (see delivery for counts).
Current CI/dev wiring provides `make test-backend` to run `pytest` across both
`tests/` and `unit_tests/` in the backend container against a disposable
`elec5623_test` database (never point `tests/conftest.py` at development or
production databases). Actual model routing accuracy,
context/tokenizer compatibility, stop metadata, OCR completeness and ordinary-PC
latency still require separately authorized validation.

## Key modules and files

- `backend/app/core/document_chat.py`: feature switches, per-model limits and admission budget.
- `backend/app/services/llm/cancellable_chat_service.py`, `model_transport.py`, `chat_protocol.py`, `bounded_llm_service.py`: async `httpx` cancellable request transport, sync fallback/dispatcher, generation slot and stop checks.
- `backend/app/services/documents/document_chat_service.py`: silent routing, authorization, partial-coverage banners and fulltext answers.
- `backend/app/services/documents/fulltext_service.py`: exact Markdown/hash/version storage, monotonic overlap/table-header chunk range location and source validation.
- `backend/app/services/documents/ingestion_service.py`: background upload/retry pipeline (preprocessing, fulltext save, chunking, contextual chunk summaries, embeddings and expert analysis).
- `backend/app/fulltext_schema.sql`: additive standalone migration.
- `backend/app/database.py`, `backend/app/repositories/documents.py`, `backend/app/repositories/retrieval.py`: opt-in startup migration, document lifecycle/soft-delete, retry invalidation and pre-ranking `document_ids` SQL filters.
- `backend/database/init.sql`: fresh database schema.
- `backend/app/routers/documents.py`: upload/retry endpoints delegating processing to `ingestion_service.py` and document/project checks for chunks.
- `backend/app/routers/chat.py`: Agent (`basic`/`academic`/`requirement`) vs `execute_project_chat` (`enterprise` or `AGENTS_ENABLED=false`) dispatch.
- `backend/app/services/preprocessing/base.py`, `docling.py`, `original_markdown.py`, `llm_markdown.py`: converter completeness metadata.
- `backend/app/services/rag/retrieval_service.py`: `document_ids` SQL filtering and `preferred_document_ids` dual-retrieval interleaving.
- `backend/app/services/rag/rag_service.py`: English-only RAG prompt, selected/preferred IDs and optional bounded answer transport.
- `backend/app/schemas/chat.py`: nullable source score plus `answer_path`, `requirements`, `expert`, `verification` and `retrieval_grading`.
- `frontend/src/types/index.ts` and `frontend/src/pages/ProjectPage/SourcesAccordion.tsx`: matching types and `"Answered based on the full document."` fulltext indicator.
- `backend/unit_tests/test_document_chat.py`: offline mock/HTTP cases (runs with `AGENTS_ENABLED=false` to exercise direct `execute_project_chat`).
- `backend/unit_tests/generate_scope_sql.py`, `scope_check.sql`, `run_postgres_check.sh`: isolated migration/ranking validation fixtures (note: `generate_scope_sql.py` / `scope_check.sql` predate the `repositories/retrieval.py` split).
- `compose.yaml`: backend forwarding for six `DOCUMENT_*` variables.
- `.env` (Git-ignored): actual online model profile and enabled switches, preserving other values.
- `docs/document-chat.md`: configuration, PowerShell deployment, compatibility and validation report.

Checkpoint retries: offline suite passed after two fixes (Docker copy rather than
an inaccessible daemon bind path, then a missing SQL fixture column); SQL generation
passed after one import-path fix; actual scope check passed after one identity-fixture
fix. No assertion was weakened. Migration, syntax, frontend tests and builds passed.
