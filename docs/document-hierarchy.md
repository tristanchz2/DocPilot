# Query-time document hierarchy

This optional batch extends only over-budget, single-file overview/analysis.
With `AGENTS_ENABLED=true` by default, `basic`, `academic`, and `requirement`
projects reach this service when their LangGraph agent invokes `analyze_document`
(producing `answer_path="agent"` on the outer `ChatResponse`), whereas direct
`execute_project_chat` dispatch handles `enterprise` projects or `AGENTS_ENABLED=false`
(setting `ChatResponse.answer_path="fulltext_hierarchical"`, rendered in
`SourcesAccordion.tsx` as `"Answered based on the full document."`).
Local questions retain scoped Top-K. Fulltext fitting the existing profile still
gets one direct answer (`answer_path="fulltext_direct"`). Over-budget enumeration
is rejected, never compressed. There are no dedicated hierarchy UI controls,
new Chat request fields, hierarchy result caches, automatic backfills or new
database tables (standard upload ingestion in `ingestion_service.py` generates
per-chunk contextual summaries and expert analysis independently of this feature).

## Exact configuration

The backend reads the following variables; Compose forwards all of them. The
feature is **off by default**. This batch did not edit `.env` or deploy services.

```dotenv
DOCUMENT_HIERARCHY_ENABLED=false
DOCUMENT_HIERARCHY_MAX_GROUPS=6
DOCUMENT_HIERARCHY_MAX_MERGE_LEVELS=2
DOCUMENT_HIERARCHY_MAX_CALLS=12
DOCUMENT_HIERARCHY_NOTE_OUTPUT_TOKENS=768
DOCUMENT_HIERARCHY_NOTE_MAX_BYTES=8192
DOCUMENT_HIERARCHY_MAX_TOTAL_INPUT_UNITS=120000
DOCUMENT_HIERARCHY_MAX_TOTAL_OUTPUT_TOKENS=12000
DOCUMENT_HIERARCHY_TOTAL_TIMEOUT_SECONDS=180
DOCUMENT_HIERARCHY_FINAL_RESERVE_SECONDS=45
DOCUMENT_HIERARCHY_MIN_REDUCTION_RATIO=0.20
```

Existing prerequisites remain `DOCUMENT_CHAT_ROUTING_ENABLED=true` and
`DOCUMENT_FULLTEXT_CHAT_ENABLED=true`; uploads need `DOCUMENT_FULLTEXT_ENABLED=true`
to save new normalized fulltexts. Per-user Settings supplies provider/model/base
URL/key. The model profile remains, for Settings online/gpt-4.1-mini:

```dotenv
DOCUMENT_CHAT_MODEL_LIMITS='{"online/gpt-4.1-mini":{"context_tokens":32768,"max_output_tokens":2048,"timeout_seconds":60}}'
DOCUMENT_CHAT_ROUTER_OUTPUT_TOKENS=256
DOCUMENT_CHAT_ROUTER_TIMEOUT_SECONDS=15
```

Note: `DOCUMENT_CHAT_ROUTER_TIMEOUT_SECONDS` defaults to `10` seconds in code and
`compose.yaml` (`15` above is an example override). These are examples for later
deployment, not `.env` changes performed here.
Final output and call timeout come from the existing profile; intermediate output
has its own ceiling. The total deadline accepts 10–180 seconds, final reserve
1–120 and strictly smaller than total. Reduction accepts 0.01–0.90. Group limits
accept 2–64, merge levels 0–8, calls 3–128, note output 64–4096, note bytes
256–65536, total input units 1024–2000000, and total output tokens 256–100000.
Limits apply jointly: MAX_GROUPS does not promise all documents of that many
groups are admitted. Invalid hierarchy settings fail explicitly on the hierarchy
path; they do not make local/direct paths require valid hierarchy settings.

Input admission remains UTF-8 bytes of actual message content plus framing,
**not measured model tokens**. Full input, question/history, instructions and
output/safety reserves are checked. Hierarchy raw passages/notes are included once,
without JSON-escaping the entire document or packing all source metadata into the
prompt. The direct path is unchanged. Accumulated input units and reserved maximum
output tokens are separate ceilings. Successful provider usage, when supplied,
is logged separately; missing usage is not assumed zero. No automatic retries
are performed. Network generation concurrency is fixed at one per backend event
loop/process; use one worker for a deployment-wide single-generation limit.

## Coverage, content and failure

Source ranges are server-owned half-open Python character offsets into the exact
stored Markdown. The basic ranges partition `[0, len(markdown))` without gaps,
including whitespace and the tail. Groups prefer paragraph/heading/fence boundaries,
fall back to lines for tables/code, then Unicode character boundaries for oversized
single blocks. No fixed headings, appendix names or document templates are used.
Blocks can cross groups; this version does not repeat table headers or heading
context. That is a quality limitation to benchmark, not a reason to omit rows.

Each leaf receives the original question and returns plain query-focused notes.
The `extract`, `merge`, and `final` prompts all mandate **English-only** output
(translating non-English source text into English while preserving exact filenames,
citation identifiers, and code unchanged), and preserve numbers, units, conditions,
exceptions, negation and conflicts.
All leaves remain represented, including ones whose notes report no relevant
content. Missing notes never establish absence in the original. Server nodes
maintain ordered ranges and children. No model-generated IDs, offsets or precise
short-quotation contract is required.

Before extraction, the planner uses the intermediate byte ceiling to estimate
worst-case merge groups, calls and cumulative input/output. Router usage is charged
against the same job. Non-final processing must leave the final time reserve;
preflight also reserves at least one second per planned non-final call as a launch
allowance. This is not an empirical latency prediction. Actual calls must satisfy
the shared absolute deadline. The final call cannot exceed its configured per-call
timeout or remaining job time.

Actual notes can fit sooner than the worst-case plan: then final answering starts
immediately. Adjacent notes are merged only while final input does not fit.
Singleton groups pass through without a model call. If the resulting notes still
do not fit, total note bytes must shrink by the configured fraction. Otherwise the
job stops; no truncation, node deletion or unbounded compression retry occurs.

Readback has no extra verification model call. Only single-line literal phrases
of **3 to 120 characters** enclosed in straight double quotes (`"..."`) or curly
double quotes (`“...”`) in the user's question select exact first-occurrence
windows in the Markdown (up to three phrases, each with 256 neighboring characters;
matching the first occurrence per unique phrase).
Whole selected windows are appended only if the final context and shared budget
permit them. No match means no readback. They are supplemental; this does not
constitute claim-by-claim verification or recover every possible omission.

Permission/version/hash/completeness/chunk-source consistency are checked before
processing, before each stage's model call, before readback and after answering.
Any leaf/merge failure, abnormal completion, truncation, empty/oversized note,
insufficient budget or insufficient compression stops the whole answer. Partial
success is not presented as complete. No Top-K fallback answers a single-file
hierarchical failure (whereas multi-file or unscoped overviews route to
`execute_rag_chat` with an explicit partial-coverage banner).
Returned sources remain real stored chunks, actual chunk indices and score null;
source location validity does not establish semantic support.

## Cancellation and waiting

Routed Chat uses an async httpx transport with per-call timeout covering semaphore
wait, response headers and streamed reads; redirects are refused and response size
is limited. Request disconnect or total deadline cancels and joins model tasks,
closes the client/response and joins the orchestration worker. Cancellation does
not prove the remote provider immediately stops computing.

The synchronous business/DB orchestration runs in a joined worker. Within this
request scope PostgreSQL connections use connect_timeout=2 and a per-connection
statement_timeout=5000ms; in-flight registered connections receive cancel_safe
(timeout=1) on cancellation. These are connection-local settings, not persistent
DB configuration. Pathological OS/DNS/DB cleanup can extend shutdown slightly;
no model task is deliberately abandoned. Startup, auth, and legacy routing-disabled non-Agent operations retain their
existing database behavior, whereas `execute_cancellable` connection-local DB
timeouts (`connect_timeout=2`, `statement_timeout=5000ms`, and `cancel_safe`)
also cover Agent chat and `/api/projects/{project_id}/chat/expand`.

The frontend has a Chat-only 210-second timeout covering `fetch` as well as both
JSON reading and NDJSON streaming (`application/x-ndjson`). Separately, on-demand
related-knowledge expansion (`/chat/expand`) uses a 65-second server timeout and
a 75-second frontend timeout. Page unmount/project change aborts active requests
and suppresses late state updates. Server chat deadlines cannot
be configured above 180 seconds. Confirm deployment proxy timeouts are at least
210 seconds or lower server limits before enabling long requests.

## Deployment: Windows PowerShell

No deployment was performed. After reviewing configuration, set the variables in
the deployment environment (`$env:DOCUMENT_HIERARCHY_ENABLED = "true"` can enable
it without changing `.env`). Preserve existing Compose override arguments.

```powershell
$ErrorActionPreference = "Stop"
docker compose config --quiet
if ($LASTEXITCODE -ne 0) { throw "Invalid Compose configuration" }

docker compose up -d --no-deps --build --force-recreate --wait backend frontend
if ($LASTEXITCODE -ne 0) { throw "Deployment failed" }

docker compose exec -T backend printenv DOCUMENT_HIERARCHY_ENABLED DOCUMENT_HIERARCHY_MAX_GROUPS DOCUMENT_HIERARCHY_MAX_CALLS DOCUMENT_HIERARCHY_MAX_TOTAL_INPUT_UNITS DOCUMENT_HIERARCHY_MAX_TOTAL_OUTPUT_TOKENS DOCUMENT_HIERARCHY_TOTAL_TIMEOUT_SECONDS
if ($LASTEXITCODE -ne 0) { throw "Cannot inspect hierarchy settings" }
docker compose ps backend frontend
```

Backend rebuild installs httpx==0.28.1; frontend recreation includes hidden timeout
code. Existing Redis/storage/DB dependencies must already be ready. Drain existing
upload tasks before recreating the backend. This batch has no schema migration.
If the previous fulltext migration has not yet been applied, use the standalone
migration procedure in document-chat.md; startup also applies it idempotently when
saving/fulltext answering is enabled. Do not depend solely on first-start init.sql.
No existing file is backfilled. Standard upload ingestion (`ingestion_service.py`) remains unchanged.

Rollback: disable DOCUMENT_HIERARCHY_ENABLED and recreate backend. Over-budget
questions again ask to narrow scope; local/direct paths and saved fulltexts remain.

## Offline validation and dry-run

```bash
cd backend
python -B -m unittest discover -s unit_tests -v
python -B -m unit_tests.hierarchy_dry_run
```

Run in an isolated environment with network disabled and the existing dependencies;
never substitute the database-writing integration fixtures for these mock tests.
Dry-run uses generated generic paragraphs only, does not read user documents and
calls no model. It shows source groups, maximum merge widths, calls including a
router, conservative input units and reserved output tokens. The synthetic router
allowance is 1000 input units plus 256 output tokens; actual requests use actual
router messages. Plans bound resource consumption, not semantic fact retention.

The frozen regression suite covers original local/direct behavior, authorization,
version changes, fulltext storage and unchanged request fields. Added cases cover
irregular structures, no headings, tables/code, large blocks, Unicode/whitespace,
tail exceptions, cross-group qualifications, partial failure, progress, caps,
readback selection, real httpx mock streams, disconnect/deadline cleanup, DB cancel,
frontend timeout and unmount. Real routing quality, factual preservation, citation
support, paid token cost, proxy behavior and ordinary-PC latency remain unverified.

### Recorded results for this batch

- 74 backend unittest cases passed in a network-disabled temporary container,
  including real httpx MockTransport boundaries and shared concurrency assertion.
- The full frontend suite passed 85 cases; the subsequently added page-unmount
  test passed separately. Production type-check/build passed.
- All 11 hierarchy variables passed actual Compose rendering and application
  parsing; the resolved feature switch was false. `git diff --check` passed.
- The unmount checkpoint needed two repair retries: locate the existing textarea
  by its placeholder, then supply jsdom's missing scrollIntoView browser mock.
  The cancellation assertion stayed unchanged. The Compose parser checkpoint
  needed one repair retry to set PYTHONPATH for its temporary script. Other
  checkpoints passed without assertion changes.

Representative synthetic plans, context 32768/final output 2048/note output 768,
worst-case note bytes 8192 (router allowance separately 1000 input units/256 output):

| Original characters | Input cap | Leaf groups | Merge group widths | Calls including router | Hierarchy input units upper bound | Hierarchy output tokens reserved | Admitted |
|---:|---:|---:|---|---:|---:|---:|---|
| 40000 | 120000 | 2 | none | 4 | 58629 | 3584 | yes |
| 95000 | 120000 | 4 | 3 + 1 | 7 | 140448 | 5888 | no |
| 95000 | 180000 | 4 | 3 + 1 | 7 | 140448 | 5888 | yes |

The 3 + 1 merge makes one merge call; the singleton passes through. Actual short
notes can eliminate that merge and reduce calls. The third example uses only a
dry-run in-memory override, not a deployed environment change. No time or dollar
cost is measured by these plans. No real model, migration, deployment, legacy
backfill, Git commit or push was performed in this batch.
