# Minimal document chat: deployment and validation

This batch saves normalized Markdown and adds silent LLM routing and budgeted,
single-file answers. It adds no UI controls and no Chat request fields. The optional query-time
hierarchy is documented in [document-hierarchy.md](document-hierarchy.md). Neither
batch adds caching, automatic legacy backfill or new precomputed summaries. The existing short upload summary remains unchanged.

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
or measured latency. Routing separately uses 256 output tokens and 15 seconds.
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
parameters or stop metadata are not silently accepted. New-path generation is
serialized per backend process. A semaphore wait counts toward the call deadline;
response reads update the socket deadline. There are no automatic retries. A
normal fulltext request makes one routing call plus one answering call, with no
embedding call. A clarification or over-budget result makes no answer call.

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
old chunks; it also works before the new table exists. Document deletion cascades.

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
background task → configured preprocessor → exact normalized Markdown and metadata
saved (if enabled) → existing chunker → exact chunk-to-Markdown ranges saved →
existing short summary → existing embedding/chunk insert → ready/completed.

Offsets are half-open Python character offsets into the saved Markdown, not byte
indices or PDF/page coordinates. A range is only saved after exact substring
matching; invalid/unlocatable chunks fail processing instead of guessing positions.
`complete` means the converter reported completion and its text pipeline completed;
it does **not** assert lossless OCR, formatting, or semantic preservation. Docling
partial success persists `partial` plus notes. Unknown converters default to
`unknown`. Partial/unknown conversions cannot produce a complete-file answer.

Fulltext saving errors fail upload processing explicitly. A failed task can use
the existing retry operation; retry reprocesses its original as before, invalidates
the old fulltext and generates a fresh version. No extra large-summary call is
added. Disabling saving leaves the existing upload path operational.

## Chat trigger and failure behavior

Existing Chat request → auth/project checks → bounded silent intent LLM → parse
small intent/scope/ID result → authorized catalog membership and database ownership,
project and ready/completed checks → local scoped Top-K OR single-file fulltext.
All native dense/sparse candidate queries and fallback reads apply selected IDs
**before** ranking/LIMIT. IDs selected by a model never bypass server ownership.
Ambiguous scope or multiple-file global requests get a regular clarification reply.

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
no retrieval rank. Local RAG retains actual RRF scores. Chat fields and request
remain unchanged; the score response/type becomes nullable. The current UI keeps
expandable chunk evidence for fulltext responses and labels null scores as
`not retrieval-scored`; numeric retrieval scores use four decimal places. These are supplied original
passages, not a claim-by-claim fact-support verification. No synthetic zero scores,
positions or model-generated provenance are used.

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
`generate_scope_sql.py` generates `scope_check.sql` from the application function
using fixture-only parameters; regenerate it when retrieval SQL changes.

Validated this batch: 56 offline unittest cases, isolated PostgreSQL migration and
ranking checks, frontend type/build and frontend tests (see delivery for counts).
No real/paid model, real upload conversion, production schema migration, runtime
restart or end-to-end quality benchmark was run. The existing backend pytest
integration suite was not run: pytest is absent from the available image, and
its fixtures create databases and write storage. Actual model routing accuracy,
context/tokenizer compatibility, stop metadata, OCR completeness and ordinary-PC
latency still require separately authorized validation.

## Modified files

- `backend/app/core/document_chat.py`: feature switches, per-model limits and admission budget.
- `backend/app/services/llm/bounded_llm_service.py`: bounded HTTP transport, generation slot and stop checks.
- `backend/app/services/documents/document_chat_service.py`: silent routing, authorization, clarification and fulltext answers.
- `backend/app/services/documents/fulltext_service.py`: exact Markdown/hash/version storage and source validation.
- `backend/app/fulltext_schema.sql`: additive standalone migration.
- `backend/app/database.py`: opt-in startup migration, retry invalidation and pre-ranking file SQL filters.
- `backend/database/init.sql`: fresh database schema.
- `backend/app/routers/documents.py`: persistence in upload processing and document/project check for chunks.
- `backend/app/routers/chat.py`: compatible Chat dispatch to new service.
- `backend/app/services/preprocessing/base.py`: converter completeness metadata.
- `backend/app/services/preprocessing/docling.py`: partial-success metadata.
- `backend/app/services/preprocessing/original_markdown.py`: completed text conversion metadata.
- `backend/app/services/preprocessing/llm_markdown.py`: completed normalization metadata.
- `backend/app/services/rag/retrieval_service.py`: selected IDs passed to SQL.
- `backend/app/services/rag/rag_service.py`: selected IDs and optional bounded answer transport.
- `backend/app/schemas/chat.py`: nullable fulltext source score.
- `frontend/src/types/index.ts`: matching nullable source score; no UI/layout change.
- `backend/unit_tests/test_document_chat.py`: 56 offline mock/HTTP cases.
- `backend/unit_tests/generate_scope_sql.py`: actual scoped-query fixture generator.
- `backend/unit_tests/scope_check.sql`: generated isolated ranking fixture.
- `backend/unit_tests/run_postgres_check.sh`: isolated migration/ranking validation.
- `compose.yaml`: backend forwarding for six `DOCUMENT_*` variables.
- `.env` (Git-ignored): actual online model profile and enabled switches, preserving other values.
- `docs/document-chat.md`: configuration, PowerShell deployment, compatibility and validation report.

Checkpoint retries: offline suite passed after two fixes (Docker copy rather than
an inaccessible daemon bind path, then a missing SQL fixture column); SQL generation
passed after one import-path fix; actual scope check passed after one identity-fixture
fix. No assertion was weakened. Migration, syntax, frontend tests and builds passed.
