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
   may issue one follow-up search. It preserves the original question, the latest valid
   search's document-ID scope, authorization checks, tool limits and remaining budget.
   The follow-up requests five chunks and does not repeat expansion.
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
Existing embedding and database requests retain their own transport behavior.

The new stages apply to the Agent entry point. Legacy RAG and the independent retrieval
API do not automatically invoke them. Set either feature flag to `false` independently.

## API and interface

`ChatResponse.retrieval_grading` contains the latest structured retrieval assessment,
separate from `verification`, which evaluates the answer. It is nullable when grading is disabled.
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
