# Verification and Thinking

## Thinking

While an answer is being generated, the UI displays the latest 5 active steps along with concise summaries: query-expansion search terms, search query, number of returned passages, up to 3 source filenames, retrieval coverage assessment, verification classification with a brief reason, and revision round. Once the final answer appears, `Thinking` collapses by default and can be expanded to inspect all activity summaries. Full prompts, raw tool-argument JSON, full source text, and complete model replies are never displayed; summaries are derived strictly from allowlisted progress fields rather than internal model chain-of-thought. Full version-by-version inspection remains in `Verification` → `Revision history`.

## Related Knowledge Expansion

Below the answer, a collapsed-by-default **Explore related knowledge** panel calls `POST /api/projects/{project_id}/chat/expand` only when expanded for the first time. Using the original question and final answer as untrusted context, the model draws on general knowledge to add deeper explanations, concrete examples, comparisons, applications, and common misconceptions. Prompt rules enforce that the supplement relies on model general knowledge without claiming web search or fabricating external links or source citations, and `KnowledgeExpansionResponse` returns `basis: "model_general_knowledge"` and `web_verified: false` in the API metadata; `KnowledgeExpansion.tsx` renders only the collapsible `Explore related knowledge` panel without displaying those metadata badge strings in the UI.

Knowledge expansion is strictly separate from project-source-grounded answers and `verification`: it does not alter the original answer or its verification status, nor is it automatically appended to subsequent chat history. Once generated, the component caches and reuses the result (or allows retrying on failure). Requests enforce project access checks, input/output budgets, and timeouts (65s server / 75s frontend), and leaving the page aborts any in-flight request.

## Verification and Revision

After the primary agent generates an answer, the verifier inspects `query`, the current `answer`, and `related_sources`, making a single LLM call per verification pass to return `classification` and `reason` (compatible with the legacy `explanation` field alias).

The system prompt, user review prompt, and revision re-review prompt are written in detailed English, and `reason` must also be written in English (preserving exact filenames and necessary short source quotations in their original language). The user review prompt skeleton is shown below (see `backend/app/agents/verification.py` for the full prompt):

> Original user question: …
>
> Here is my answer: …
>
> Here are my sources: [filename | Chunk #index] …
>
> Is this answer supported by these sources, in the context of the original question? Explain which parts are supported. For each material problem, identify the specific answer statement, what the relevant source actually says, why they differ, and how the original agent should correct the answer.

The system prompt defines evidence boundaries, factual support, concept attribution, relevance to the original question, accuracy of statements about sources, internal consistency, the four classifications and their precedence rules, actionable `reason` formatting, and the JSON output contract. The revision re-review prompt checks item by item whether prior issues were actually fixed in the updated answer body rather than trusting the `changes` list alone. The workflow supports up to 3 revisions at most.

Beyond single-sentence definitions, verification checks concept attribution, relevance to the original question, and whether the answer accurately describes what the `sources` contain. `reason` may use numbered points, is stored verbatim in the report `summary`, and is passed unchanged to the primary agent's `reason` feedback field rather than passing only a bare classification label. Provider-specific JSON mode is not enabled for this call.

- `supported`: Stop and return the current answer.
- `partially_supported`: Return the specific unsupported or overstated claims to the primary agent for revision, then re-verify.
- `insufficient`: Stop without revising, retaining the `insufficient` verdict and the current answer.
- `contradicted`: Return the source-conflicting claims to the primary agent for correction, then re-verify.

By default, `VERIFICATION_MAX_REVISIONS=1` (configurable from `0` to `3`, where `0` performs verification without revision). Each revision pass executes "primary agent revision → re-verification" and stops immediately once any pass reaches `supported`. Setting the cap to `3` allows at most 4 verification passes, still bounded by the overall request budget.

Setting `VERIFICATION_ENABLED=false` skips verification completely: the primary agent's answer is returned directly, `verification` is `null` in `ChatResponse`, and the frontend hides the `Verification` panel. Use this flag for on/off ablation evaluations so both settings traverse the exact same agent path.

Verification and revision share the agent's overall deadline (`AGENT_TIMEOUT_SECONDS`). Exhausting the time or model budget during verification never discards an already generated answer: a budget failure during initial verification displays `Review unavailable` (`termination_reason="model_budget"`), whereas exhaustion before or during revision retains the last reviewed answer and its classification (`termination_reason="revision_budget"`). Only revoked access and client cancellation terminate the entire request.

Revision preserves the primary agent's conversation context, relies exclusively on already collected sources, and exposes no additional tools. Each revision prompt carries the prior classification, specific `reason` feedback, and `related_sources`; the agent is instructed not to evade verification merely by deleting major parts of the answer to the original question. Actual calls remain governed by cumulative model-call, input/output, and time budgets.

A revision reply must return `{"answer": "corrected answer body", "changes": ["concrete change and location for each issue"]}`. Merely promising edits, prepending a preamble, appending a disclaimer, or leaving flagged errors intact is disallowed. The backend extracts only `answer` as the displayed response body and records `changes` in the round history as unverified author claims to be checked by the next review.

Revisions without non-empty `changes` entries are rejected. If the revised answer body is identical to the previous answer after normalizing whitespace, revision stops with `termination_reason="revision_not_applied"`, retaining the previous classification and unresolved issues. Every re-verification pass receives the previous answer, prior `reason`, and claimed `changes`, and must verify that each applicable fix appears in the answer text itself; returning `supported` on a revision review requires explicitly setting `feedback_resolved: true` (as a strict JSON boolean). Claiming to have edited the text is never accepted as proof on its own—semantic verification is still performed by the verification model rather than guaranteed mechanically by code.

## Final Verification Display

`Verification` displays the final effective classification in its summary header; expanding it reveals the detailed `summary` reason, completed revision count, and any termination notice when a limit was reached. `partially_supported` explains which statements lack support or overstate the sources, `contradicted` identifies conflicts with explicit source text, and `insufficient` states what evidence is missing. Reaching the revision cap never rewrites `partially_supported` or `contradicted` into `insufficient`.

When multiple rounds occur, users can expand `Revision history` (collapsed by default) to inspect each answer version alongside its verifier `reason` and revision notes. The NDJSON `revision-{n}` event payload as well as `Verification` / `Revision history` (`VerificationAccordion.tsx`) distinguish unchanged text (`revision_not_applied`) from revised text, whereas `Thinking` (`AgentSteps.tsx`) displays a fixed revision message (`"Revising the answer using verification feedback; it will be checked again."`). Returning new text does not by itself prove that semantic errors were resolved. Regression tests verify standard JSON HTTP responses, NDJSON streaming responses, and rendering of the final revised answer (rather than the initial draft) in the frontend Answer view.

If a revision attempt fails (`revision_unavailable` or `revision_budget`), the last reviewed answer and its classification are retained with an explanation that further revision could not be completed. If verification fails after a new revised answer has already been produced, the report displays `Review unavailable` rather than applying an earlier draft's classification to the unverified new text. Access/permission changes and request cancellation still fail closed and terminate the request.

When the verification model returns a valid classification with an empty explanation, the server keeps the classification (`termination_reason="missing_feedback"`), substitutes an explicit notice stating that no evidence explanation was provided, and skips revision rather than fabricating specific issues. Semantic judgment still depends on model capability; passing protocol tests does not guarantee a live model will never miss an unsupported claim.

## RAG Defaults

Initial project retrieval requests 5 chunks by default, while subsequent agent `search_knowledge` calls can adjust `top_k` (`1`–`20`). When fewer matching chunks exist or evidence admission budgets apply, only complete admitted passages are returned without duplicating sources to pad the count.

## Technical Verification Failures

When verification encounters a technical or protocol failure, the current answer is retained with `classification: null`, `status: "unavailable"`, and UI label `Review unavailable`—never misclassified as `insufficient` or `supported`. Technical failures do not trigger automatic verification retries, re-retrieval, or answer regeneration; permission errors and request cancellation still propagate upward.

`termination_reason` distinguishes `provider_http_error`, `provider_error` (including error objects embedded inside HTTP 200 payloads), `provider_timeout`, `provider_connection_error`, `response_truncated`, `response_refused`, `empty_response`, `invalid_response_structure`, `invalid_model_response` (malformed JSON or invalid classification schema), and `model_budget`. Failed `Thinking` verification events carry the corresponding `error_code`, and `AgentSteps.tsx` renders a fixed allowlisted English explanation.

Online completion diagnostics inspect `choices[0].message` (or Ollama `message`) and log only whitelisted metadata—finish reason, choice count, content type, character length, and whether `tool_calls` were present—never logging answer prose, model reasoning, API keys, or raw provider error bodies. Tool-free stages omit empty `tools` arrays on the wire while keeping strict response structure and stop-reason validation, ensuring truncated or abnormally terminated outputs are never accepted as valid reviews.

The final `Checking source access and versions` step (`validate-sources`) checks only project access, document readiness/versions, and stored chunk integrity; it does not evaluate semantic answer correctness. Historical logs prior to structured response diagnostics did not record raw completion shapes, so `content_chars=0` in older logs alone does not prove an empty model reply; the metadata diagnostics apply to current requests.

## Testing

- `backend/unit_tests/test_verification.py`: covers four-way classification routing, the 0–3 revision cap, preservation of primary agent context, specific unresolved-issue reporting, `feedback_resolved` enforcement, and budget/technical verification failures.
- `frontend/tests/verification.test.tsx`: covers final classification badges, warning notices, revision history, and revision-cap explanations while keeping `Thinking` collapse behavior intact.
