# Requirement-to-Rule (FR ↔ BR/NFR/Constraint) Matching — Design & Implementation

| Item | Details |
|---|---|
| Status | Implemented |
| Date | 2026-11-06 |
| Scope | Requirement expert: confirmed Functional Requirement (FR) ↔ rule (BR / NFR / constraint) matching, conflict convergence, and FR-centric workflow |
| Modules | `backend/app/services/requirements/`, `backend/app/services/analysis_service.py`, `backend/app/routers/{requirements,frs,documents,chat}.py`, `backend/app/schemas/requirement.py`, `backend/app/agents/{experts,tools}/requirement.py`, `backend/app/database.py`, `backend/database/init.sql`, `frontend/src/components/requirements/` |

---

## 1. Background & Goals

### 1.1 Pre-Design Baseline Context

In the earlier baseline prior to this design, the system extracted requirements from URS/SRS documents and recorded only three flat pairwise relations: `duplicate`, `refinement`, and `contradiction` (early `requirement_link_service.py`). Requirements formed a flat list, and the `feature` string acted solely as an internal backend recall signal without driving frontend grouping, Map, or Quality views.

However, developers implementing a system actually need an answer to a different core question:

> **When implementing a specific Functional Requirement (FR), which Business Rules (BRs), Non-Functional Requirements (NFRs), and constraints must be obeyed?**

Flat "requirement ↔ requirement" duplicate/contradiction pairs could not answer that question because the system lacked explicit "FR → applicable rule" compliance links.

### 1.2 Goals

- Build a **stable, auditable** checklist of applicable rules for every **confirmed** FR (combining project-wide global rules with requirement-specific rules).
- Support incremental updates in **both directions**: **newly confirmed FRs attach to existing rules**, and **newly extracted rules attach to existing confirmed FRs**.
- Handle **project-wide (global) rules** that apply to every FR by **storing a single `scope='global'` edge rather than materialising `O(N)` per-FR edges**, while allowing per-FR overrides when needed.
- Keep computational complexity and token usage **linearly proportional only to the newly unchecked items**, largely independent of historical project size.

### 1.3 Scope Boundaries & Live Conflict Architecture

To prevent mixing "compliance relevance" with "conflict/disagreement resolution" semantics, the live implementation cleanly separates responsibilities across two complementary pipelines (see §8 and §16.5):

- **Matching pipeline (`requirement_rule_service.py`) handles FR ↔ rule relevance only**: it produces `scope='global'` or `scope='fr'` edges in `requirement_rules`. It **does not build a parent-child tree** (FRs and rules form a many-to-many graph because one NFR/BR typically constrains multiple FRs), and it **never compares** FR×FR or rule×rule pairs.
- **Relation & disagreement pipeline (`requirement_link_service.py`) handles conflicts across non-functional rules and between an FR and its attached rules**:
  - `analyse_links` compares active **non-functional rules across the project** (skipping `functional` items, pairing **cross-kind** across `non_functional`, `business_rule`, `constraint`, and `other` via embedding/lexical/feature buckets plus deterministic `forced_pairs`) to detect `duplicate`, `refinement`, `contradiction`, and `needs_reconcile`.
  - `routers/requirements.py::_rule_conflicts` surfaces rule↔rule disagreements (`contradiction` or `needs_reconcile=true`) inline when **both** rules are active on the inspected FR.
  - `sync_fr_rule_conflicts` runs a two-tier (deterministic metric/parameter + bounded LLM) check between confirmed FRs and their active attached rules, storing disagreements in `requirement_links(kind='fr_rule')`.

---

## 2. Why Matching Avoids Pairwise Everything-vs-Everything (Pre-Design Comparison)

The table below contrasts the pre-design pairwise baseline against the FR-anchored rule matching architecture:

| Dimension | Pre-Design Baseline (All-Pairs Relations) | This Design (FR → Rule Anchored Matching) |
|---|---|---|
| Matching comparison pairs | Rule×Rule + FR×Rule + FR×FR mixed together | **Confirmed FR × Rule (`non_functional` / `business_rule` / `constraint`) only** |
| Trigger scope | Every new item × broad historical pool | Unchecked items (`rule_checked_at IS NULL`) × **multi-channel bucketed candidates** |
| Complexity | Approaches `O(n²)` as the specification grows | **`O(new_items × k)`, with `k ≤ 30`** |
| Answers "what must I follow to implement this FR?" | No | Yes |

Core distinction: the matching workflow (`requirement_rule_service`) **only builds applicability edges between FRs and rules**, while cross-kind rule↔rule disagreements are handled separately by bounded recall in `requirement_link_service` (skipping unactionable FR↔FR comparisons altogether), eliminating quadratic blow-up.

---

## 3. Core Concepts

| Concept | Definition |
|---|---|
| **FR (Functional Requirement)** | A requirement with `requirements.kind = 'functional'`. Extracted from documents as a draft (`confirmed_at IS NULL`); **only confirmed FRs (`confirmed_at IS NOT NULL`) enter rule matching, conflict checks, and chat retrieval**, serving as the matching **anchor**. |
| **Rule** | Matchable rule kinds: `requirements.kind ∈ {'non_functional', 'business_rule', 'constraint'}` (note: `kind = 'other'` participates in `requirement_link_service` rule relation checks, though it is currently excluded from `RULE_KINDS` in `requirement_rule_service`). Rules are confirmed immediately on insert (`confirmed_at IS NOT NULL`). |
| **Edge** | A row in `requirement_rules` representing either an `FR → Rule` attachment (`scope='fr'`) or a project-wide rule (`scope='global'`), carrying `strength` (`must` / `should` / `related`), `rationale`, `origin` (`auto` / `user`), and `status` (`active` / `dismissed`). |
| **Global (Project-Wide) Rule** | A rule that applies equally to every FR in the project regardless of feature (e.g., "all timestamps are stored in UTC"). Stored **once** (`scope='global', fr_id=NULL`) rather than fanned out into `N` edges; per-FR exceptions are stored in `requirement_rule_overrides`. |
| **Anchor Principle** | Regardless of whether new items arrive on the FR side or the rule side, LLM relevance judgement **always anchors on a single confirmed FR as the subject** (see §6.3). |

---

## 4. Data Model

Database DDL is maintained in both `backend/database/init.sql` and `backend/app/database.py::initialize_database()` (which runs idempotent `CREATE TABLE IF NOT EXISTS` and `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` migrations at startup).

### 4.1 Lifecycle & Incremental Cursors on `requirements`

| Column | Type | Purpose |
|---|---|---|
| `confirmed_at` | `TIMESTAMPTZ` | `NULL` denotes an unconfirmed FR draft (visible only in `FrPanel`, gated out of matching and retrieval). Rules and clarification notes (`source='note'`) receive `CURRENT_TIMESTAMP` upon insertion. |
| `rule_checked_at` | `TIMESTAMPTZ` | Dedicated incremental cursor for FR↔rule matching, decoupled from `analysed_at` so link analysis and rule matching never overwrite each other's progress. |
| `analysed_at` | `TIMESTAMPTZ` | Incremental cursor for non-functional rule↔rule relation checking (`requirement_link_service.analyse_links`). |
| `completed_at` | `TIMESTAMPTZ` | Added via idempotent migration in `database.py::initialize_database()`; tracks whether a developer has marked an FR as **Completed** in `FrPanel`. |

### 4.2 `requirement_rules` (FR ↔ Rule Edge Table)

Kept separate from `requirement_links` because compliance attachment ("follow this rule when building this FR") has fundamentally different semantics from conflict/duplicate resolution (`superseded` takedowns):

```sql
CREATE TABLE IF NOT EXISTS requirement_rules (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    fr_id      BIGINT REFERENCES requirements(id) ON DELETE CASCADE,   -- NULL when scope='global'
    rule_id    BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    scope      VARCHAR(10) NOT NULL DEFAULT 'fr' CHECK (scope IN ('fr', 'global')),
    strength   VARCHAR(10) NOT NULL DEFAULT 'related'
                   CHECK (strength IN ('must', 'should', 'related')),
    rationale  TEXT NOT NULL DEFAULT '',
    origin     VARCHAR(10) NOT NULL DEFAULT 'auto' CHECK (origin IN ('auto', 'user')),
    status     VARCHAR(10) NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active', 'dismissed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (fr_id, rule_id)
);

CREATE INDEX IF NOT EXISTS requirement_rules_fr_idx
    ON requirement_rules (project_id, fr_id);
CREATE INDEX IF NOT EXISTS requirement_rules_rule_idx
    ON requirement_rules (project_id, rule_id);
-- At most one global record per rule within a project
CREATE UNIQUE INDEX IF NOT EXISTS requirement_rules_global_unique
    ON requirement_rules (project_id, rule_id) WHERE scope = 'global';
```

### 4.3 `requirement_rule_overrides` (Per-FR Global Rule Overrides)

Because a project-wide rule is stored as a single shared row (`fr_id IS NULL`) in `requirement_rules`, ignoring or restoring a global rule **for one specific FR** without affecting other FRs is persisted in `requirement_rule_overrides`:

```sql
CREATE TABLE IF NOT EXISTS requirement_rule_overrides (
    id         BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    fr_id      BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    rule_id    BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    status     VARCHAR(10) NOT NULL DEFAULT 'dismissed'
                   CHECK (status IN ('active', 'dismissed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (fr_id, rule_id)
);

CREATE INDEX IF NOT EXISTS requirement_rule_overrides_fr_idx
    ON requirement_rule_overrides (project_id, fr_id);
```

Dismissing a global rule for one FR upserts `status='dismissed'`; restoring it (`status='active'`) deletes the override row.

### 4.4 Conflict Extensions on `requirement_links`

To support rule↔rule reconciliation and FR↔rule disagreement checks, `requirement_links` includes:

| Column | Type & Constraint | Purpose |
|---|---|---|
| `kind` | `VARCHAR(20) NOT NULL DEFAULT 'rule' CHECK (kind IN ('rule', 'fr_rule'))` | `'rule'` for non-functional rule↔rule relations; `'fr_rule'` for disagreements between a confirmed FR (`source_id`) and one of its attached rules (`target_id`). |
| `origin` | `VARCHAR(20) NOT NULL DEFAULT 'model' CHECK (origin IN ('model', 'deterministic'))` | Distinguishes LLM findings (`'model'`) from deterministic metric/parameter checks (`'deterministic'`) so refreshing one pass never deletes findings from the other. |
| `needs_reconcile` | `BOOLEAN NOT NULL DEFAULT FALSE` | Flags pairs covering the same subject and scope that state different values, counts, parameter sets, or mutually exclusive behaviour (even if classified as `refinement`). |

---

## 5. Architecture & Data Flow

```
      Document Upload (requirements / supporting channel)
                             │
                             ▼
      Requirement Extraction (requirement_service.extract_requirements)
         ┌───────────────────┴────────────────────┐
         ▼                                        ▼
  New Draft FRs (functional)            New Rules (nfr/br/constraint/other)
  confirmed_at = NULL                   confirmed_at = CURRENT_TIMESTAMP
         │                                        │
   Human confirms in FrPanel                      │
   POST /frs/confirm                              │
         │                                        │
         └───────────────────┬────────────────────┘
                             ▼
         after_analysis (LangGraph: organise → link → match)
                             │
            ┌────────────────┴────────────────┐
            ▼                                 ▼
   [link node: analyse_links]        [match node: match_rules]
   Cross-kind non-functional rules   Processes rule_checked_at IS NULL
   + forced_pairs → requirement_links  for confirmed FRs & nfr/br/constraint
                                              │
                                              ▼
                                ① Batched Rule Triage (triage_node)
                                   Batches of TRIAGE_BATCH = 20 rules
                                   XML <rule> input → global | scoped
                                              │
                                              ▼
                                ② Pure-Python Blocking Recall (recall_node)
                                   Excludes globals; per-kind ANN rank decay +
                                   feature bucket + lexical Jaccard + code ref
                                              │
                                              ▼
                                ③ Concurrent FR-Anchored Judge (judge_node)
                                   1 call per FR (default concurrency = 6)
                                   replace_fr cleanup + immediate DB persist
                                              │
                                              ▼
                                ④ Finalise & Settle (persist_node)
                                   Upsert global edges + clear_global_rules
                                   + mark rules rule_checked_at
                                              │
                                              ▼
                                ⑤ FR↔Rule Conflict Sync (sync_fr_rule_conflicts)
                                   Deterministic metrics/params + bounded LLM
                                   → requirement_links(kind='fr_rule')
```

---

## 6. Matching Algorithm

Matching quality = **Recall (whether truly applicable rules enter the candidate pool)** × **Judge Precision (whether candidates are classified accurately)**. Implemented in `backend/app/services/requirements/requirement_rule_service.py`.

### 6.1 Step 1: Batched Rule Triage (`triage_node`)

**Goal**: Identify project-wide rules that constrain every FR identically, preventing `1 global rule × N FRs` edge blow-up and redundant per-FR judgements.

Pending rules (`kind ∈ {'non_functional', 'business_rule', 'constraint'}` with `rule_checked_at IS NULL`, or all rules when `force=True`) are grouped into batches of **`TRIAGE_BATCH = 20`** (`O(ceil(new_rules / 20))` LLM calls).

Input uses XML `<rule>` tags (`build_triage_prompt`):

```xml
<rule id="12" code="NFR-G-001" kind="non_functional">
All external endpoints must enforce TLS 1.2 or higher.
</rule>
<rule id="15" code="BR-I-001" kind="business_rule">
Buyer email uniqueness shall be enforced case-insensitively during registration.
</rule>
```

Output is a single JSON object (`TRIAGE_SYSTEM`):

```json
{
  "rules": [
    {"id": 12, "scope": "global", "why": "Applies equally to every external endpoint across the system."},
    {"id": 15, "scope": "scoped", "why": "Constrains buyer account registration."}
  ]
}
```

Classification rules:

- `global`: Constrains **every** FR in the exact same way, with no subset of features affected more than another (e.g., "all API responses are JSON", "all timestamps are stored in UTC", "every endpoint requires authentication") → written once in `persist_node` with `scope='global', strength='must'`, and **excluded from per-FR candidate pools** in `recall_node`.
- `scoped`: Refers to specific capabilities, screens, endpoints, data, or workflows. **Security, performance, availability, or compliance rules are NOT automatically global** — if the wording names anything concrete the system does, it is `scoped`.
- **Asymmetric fallback (`scoped` by default)**: Misclassifying a scoped rule as `global` removes it from every individual FR's candidate pool (losing FR-specific strength and rationale), whereas misclassifying a rule as `scoped` merely adds a few extra candidates for `judge_node` to filter. Therefore, the prompt defaults to `scoped`, and `parse_triage` / `triage_node` treat any omitted or non-`"global"` rule ID as `"scoped"`.
- **Drift cleanup on forced reruns**: Because triage re-runs when `force=True`, a rule previously classified as `global` may become `scoped`. `persist_node` calls `clear_global_rules()` for all rules triaged as `scoped` in the current pass, deleting stale automatic global edges (while preserving rows with `origin='user'` or `status='dismissed'`) so they no longer block per-FR recall.

### 6.2 Step 2: Multi-Channel Blocking Recall (`recall`)

For each pending item `source`, `recall()` retrieves candidates strictly from **complementary kinds** (confirmed FRs search `RULE_KINDS`; newly `scoped` rules search confirmed `functional` rows) — **never FR×FR or rule×rule**:

| Signal | Function & Logic | Cap | Blended Score Term |
|---|---|---|---|
| **Per-kind embedding neighbours** | Calls `embedding_neighbours(..., EMBEDDING_PER_KIND=10)` separately for each target `kind`; scores decay linearly by 0-based `rank ∈ [0, 9]` | `10` per `kind` | `+ 0.5 * ((10 - rank) / 10)` |
| **Lexical overlap (Jaccard)** | `_lexical()`: tokenises `words(text) ∪ words(title)` (stopwords removed, alphanumeric tokens of length > 1), taking top 10 by Jaccard similarity | `LEXICAL_LIMIT = 10` | `+ 0.3 * jaccard(text ∪ title)` |
| **Exact `feature` bucket** | `_feature()`: case-insensitive exact match `source["feature"].casefold() == row["feature"].casefold()` | `FEATURE_LIMIT = 40` | `+ 0.2 * feature_match` |
| **Explicit code reference** | `_code_reference()`: checks `source["code"].casefold() in row["text"].casefold()` (e.g., an FR's `code` like `FR-3` mentioned in a rule's `text`, or a rule's `code` mentioned in an FR's `text`) | Uncapped (all hits) | `+ 1.0 * code_ref` |

Scores accumulate across all four channels for each candidate:

```text
score = 0.5 * ((10 - rank) / 10) + 0.3 * jaccard(text ∪ title) + 0.2 * feature_match + 1.0 * code_ref
```

Ordering and per-kind slot reservation:

1. Candidates are pre-sorted by `(-score, rule_id)`.
2. **Reserved slots per kind (`PER_KIND_SLOTS = 6`)**: When recalling across multiple rule kinds (`len(wanted_kinds) > 1`), up to 6 top-scoring rules from each `kind` (`non_functional`, `business_rule`, `constraint`) are selected first before filling remaining slots by overall score up to **`MAX_CANDIDATES = 30`**.
3. **Why per-kind ANN + slot reservation matters**: A single unfiltered nearest-neighbour list gets crowded out by endpoint specs that restate the FR's wording. On the reference benchmark project, a single neighbour list yielded an average of only 7.2 candidates per FR and left 49% of FRs with zero NFR candidates; fetching 10 neighbours per kind and reserving 6 slots per kind raised candidate coverage across all three rule categories to up to 30 candidates per FR.

### 6.3 Step 3: Concurrent FR-Anchored Judgement (`judge_node`)

`judge_node` evaluates **one confirmed FR at a time**, passing the FR wrapped in `<functional_requirement>` alongside all of its candidate `<rule>` entries (`≤ 30`) in a single prompt (`build_judge_prompt`), executed concurrently via a `ThreadPoolExecutor` (`RULE_MATCH_CONCURRENCY`, default `6`, clamped to `1..16`):

```xml
<functional_requirement id="187" code="FR-IDENTITY-001" feature="Identity">
The system shall allow a new buyer to register an account using an email address and password.
</functional_requirement>

Rules:
<rule id="31" code="BR-I-001" kind="business_rule">Email uniqueness is enforced case-insensitively.</rule>
<rule id="44" code="NFR-C-004" kind="non_functional">Passwords must be hashed with Argon2id or bcrypt.</rule>
```

Model reply (`JUDGE_SYSTEM`):

```json
{
  "rules": [
    {"id": 31, "relevant": true, "strength": "must", "why": "Registration must reject duplicate emails regardless of letter case."},
    {"id": 44, "relevant": true, "strength": "must", "why": "Account registration stores a new buyer password."}
  ]
}
```

Key design properties:

1. **Anchor principle**: Even when incremental matching is triggered by a newly uploaded rule, `recall_node` attaches that rule as a candidate on the matching FRs so `judge_node` always asks from the developer's perspective: *"When implementing or verifying this FR, must this rule be followed?"*
2. **Mandatory one-sentence `why` (capped at 300 chars)**: Requiring an explicit justification suppresses spurious attachments and surfaces directly inside the `Reason` block on frontend rule cards.
3. **Three-tier strength**: `must` (mandatory), `should` (recommended), and `related` (context only); `parse_judge` discards entries where `relevant` is `false` or `strength` is invalid.
4. **Closed candidate ID set**: `parse_judge` ignores any ID outside `allowed` and deduplicates repeated IDs, preventing hallucinated links.
5. **Immediate per-FR persistence & fault isolation**: As soon as an FR finishes judgement, `judge_one` calls `upsert_requirement_rules(..., replace_fr=fr_id)` and `mark_rules_checked(project_id, [fr_id])`. The UI populates progressively during long runs, and a transient failure on one FR leaves already-judged FRs committed while keeping failed FRs queued (`rule_checked_at IS NULL`). Confirmed FRs with zero recalled candidates are marked checked immediately so subsequent runs do not re-process them endlessly.

### 6.4 Write Semantics, Preserving Human Decisions & Global Rule Visibility

Database writes enforce **"authoritative refresh of automatic output + strict preservation of human decisions"**:

1. **Authoritative per-FR cleanup (`replace_fr`)**: When `judge_node` persists verdicts for `fr_id`, `upsert_requirement_rules(project_id, edges, replace_fr=fr_id)` first deletes stale automatic edges from prior runs:
   ```sql
   DELETE FROM requirement_rules
   WHERE project_id = %s AND fr_id = %s AND scope = 'fr'
     AND origin = 'auto' AND status = 'active'
   ```
   It then executes `INSERT ... ON CONFLICT (fr_id, rule_id) DO UPDATE ... WHERE requirement_rules.origin <> 'user' AND requirement_rules.status <> 'dismissed'`. Forced rebuilds therefore reflect what the model currently stands behind rather than accumulating historical unions, while human edits (`origin='user'`) and dismissals (`status='dismissed'`) never resurrect.
2. **Final settlement in `persist_node`**: `persist_node` upserts both `globals` (`scope='global', strength='must'`) and `verdicts`, invokes `clear_global_rules` for rules triaged as `scoped`, and marks all processed rules as checked via `mark_rules_checked`.
3. **Three granularities of dismissal/deletion (fully supported in backend APIs)**:
   - **Per-FR specific edge**: `PATCH /requirements/rules/{edge_id}` updates `status` or `strength` on a `scope='fr'` edge (setting `origin='user'`) for that FR alone.
   - **Per-FR global rule override**: `PATCH /requirements/{requirement_id}/rules/overrides/{rule_id}` writes to `requirement_rule_overrides`, returning that global rule with `status="dismissed", overridden=true` in `GET /{requirement_id}/rules` for that FR without touching any other FR.
   - **Project-wide**: `PATCH /requirements/rules/{edge_id}` on a `scope='global'` edge toggles the shared project-wide rule across the whole project; `DELETE /requirements/rule-library/{rule_id}` deletes the rule row itself from `requirements` (cascading to `requirement_rules`, `requirement_rule_overrides`, and `requirement_links`, and recomputing any rules it had `superseded`).
4. **Grouped per-FR visibility without edge fan-out**: `list_fr_rules()` returns only `rr.fr_id = %s` edges, while `GET /requirements/{requirement_id}/rules` returns both `rules` (specific) and `global` (with per-FR overrides applied). In `FrPanel.tsx`, clicking a confirmed FR opens the **FR detail modal**, rendering `Project-wide` rules in a default-collapsed `<details>` block (`applies to every requirement`) above `<section>` groups per rule `kind`. Rule cards themselves are currently **read-only** (displaying strength, code, title, `project-wide` tag, full statement, and `Reason`), while `Ignore <rule>` action buttons appear on conflict warning cards at the top of the modal (see §10 and §16.6).

---

## 7. Incremental Processing in Both Directions

Both incremental directions execute through the exact same `match_rules` LangGraph workflow:

| Scenario | Pending Items (`pending`) | Complementary Pool (`rows`) | Outcome |
|---|---|---|---|
| Newly confirmed FR arrives | `kind = 'functional' AND confirmed_at IS NOT NULL AND rule_checked_at IS NULL` | Active non-global `non_functional` / `business_rule` / `constraint` rows | New FR links to existing project rules |
| Newly extracted rule arrives | `kind ∈ RULE_KINDS AND rule_checked_at IS NULL` | If triaged `scoped`, recalls active confirmed `functional` rows | New rule attaches to existing confirmed FRs |

**Incremental cursor**: Uses the dedicated **`rule_checked_at IS NULL`** column (not `analysed_at IS NULL`, which belongs to `requirement_link_service`), gated by `(r.kind <> 'functional' OR r.confirmed_at IS NOT NULL)`. Already-checked items are never re-scanned unless `force=True` is requested (which calls `reset_rule_matching` to set `rule_checked_at = NULL` project-wide).

---

## 8. Conflict & Disagreement Architecture (Implemented)

In practice, developers care about two classes of specification conflicts: **contradictions/mismatches between rules across documents**, and **disagreements between an FR and a rule attached to it**. The implemented architecture converges on three coordinated layers:

1. **Project-wide cross-kind rule relation analysis (`requirement_link_service.analyse_links`)**:
   - Skips `functional` items completely (`count_unanalysed_requirements` also excludes `functional` so confirmed FRs never sit in an unanalysed relation queue).
   - Pairs active non-functional items **cross-kind** across `non_functional`, `business_rule`, `constraint`, and `other` (for rules from `supporting` documents, candidate pairing compares them against rules outside their own `supporting` document).
   - **Recall floor**: Alongside up to `NEIGHBOURS = 6` neighbours per pending rule (embedding ANN + lexical `LEXICAL_NEIGHBOURS = 3` + case-insensitive `feature`), **`forced_pairs()`** deterministically pairs rules sharing a normalised endpoint (`{id}` and `:id` normalised to `{param}`), a named metric or unit family with differing normalised values (converting `ms`/`s`/`min`/`hr`, `KB`/`MB`/`GB`/`TB`, `%`, `rps`, with aliases like `latency` / `response time` / `respond` → `response`), or a normalised `feature` (lowercase, singularised), bounded by `MAX_FORCED_PER_RULE = 6` and `MAX_FORCED_PAIRS = 80`.
   - **Verdict schema**: Judged in batches of `PAIRS_PER_CALL = 20`, classifying `contradiction`, `duplicate`, `refinement`, or `consistent` plus `reconcile: bool` (stored as `needs_reconcile`), ensuring conflicting numbers or parameter counts for the same scope are surfaced even when phrased as a `refinement`.
2. **Surfacing rule↔rule disagreements per FR (`routers/requirements.py::_rule_conflicts`)**:
   - When loading `GET /requirements/{requirement_id}/rules`, `_rule_conflicts` filters `requirement_links` for unresolved (`resolution == ""`) rule pairs where **both** `source_id` and `target_id` belong to that FR's active rule set (specific active edges plus non-overridden active global edges) and `relation == "contradiction" or needs_reconcile`, returning them as `RuleConflict(kind="rules")`. Plain duplicates and non-reconcile refinements are suppressed inside the FR modal.
3. **Two-tier FR↔rule conflict sync (`requirement_link_service.sync_fr_rule_conflicts`)**:
   - Evaluates active `(confirmed FR, attached specific/global rule)` pairs (excluding global rules dismissed via `requirement_rule_overrides`) and stores disagreements in `requirement_links(kind='fr_rule')`:
     - **Deterministic pass (`origin='deterministic'`)**: `fr_rule_conflict()` compares shared named metric values (e.g., `30 ms` in the FR vs `50 ms` in its rule) and explicit parameter counts on a single shared endpoint (e.g., `5 parameters` vs `4 parameters`). Runs synchronously after rule matching, link analysis, FR title/text edits, or global rule override changes.
     - **Model pass (`origin='model'`)**: `fr_rule_candidates()` ranks attached rules by lexical overlap with the FR (preferring `scope='fr'`), interleaving up to **`MAX_FR_RULE_PER_FR = 2`** rules per FR up to a global cap of **`MAX_FR_RULE_PAIRS = 120`** pairs (skipping pairs already flagged deterministically), and reuses `SYSTEM_PROMPT` to catch semantic contradictions. Runs only for newly matched FRs, edited FRs (asynchronously in `BackgroundTasks`), or forced full re-comparisons (`POST /links/analyse` with `force=True`).
   - Storing `"deterministic"` and `"model"` origins separately ensures fast deterministic refreshes never wipe out LLM semantic findings (and vice versa), while preserving prior user resolutions (`resolution='dismissed'`).

---

## 9. API Design & Response Contract

Rule matching and rule management endpoints live in `backend/app/routers/requirements.py` under `/api/projects/{project_id}/requirements`:

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/projects/{project_id}/requirements/rules/analyse` | Trigger background rule matching (incremental, or full rebuild with `{"force": true}`); returns `RuleMatchStatus` (`{pending, running, error}`) |
| `GET` | `/api/projects/{project_id}/requirements/{requirement_id}/rules` | Fetch a single FR's specific `rules`, `global` rules (with per-FR overrides applied), `conflicts`, and match status |
| `GET` | `/api/projects/{project_id}/requirements/rules/global` | Read project-wide `global` rules once for the project alongside `{pending, running, error}` |
| `GET` | `/api/projects/{project_id}/requirements/rules?rule_id=` | Reverse lookup: list all FRs (or global scope edge) linked to a given rule (`RuleFrsResponse`) |
| `PATCH` | `/api/projects/{project_id}/requirements/rules/{edge_id}` | Update `status` (`active` \| `dismissed`) or `strength` (`must` \| `should` \| `related`) on an edge; marks `origin='user'` |
| `PATCH` | `/api/projects/{project_id}/requirements/{requirement_id}/rules/overrides/{rule_id}` | Ignore (`status='dismissed'`) or restore (`status='active'`) a project-wide `global` rule for this FR alone, then refresh deterministic `sync_fr_rule_conflicts` |
| `DELETE` | `/api/projects/{project_id}/requirements/rule-library/{rule_id}` | Delete a non-functional rule from the entire project, cascading across `requirement_rules`, `requirement_rule_overrides`, and `requirement_links` |

Sample `GET /api/projects/{project_id}/requirements/{requirement_id}/rules` payload (`RequirementRulesResponse`):

```json
{
  "fr": {
    "id": 12,
    "code": "FR-1",
    "title": "Refund request submission",
    "text": "The system shall allow a customer to submit a refund request within 30 ms...",
    "kind": "functional"
  },
  "global": [
    {
      "edge_id": 5,
      "scope": "global",
      "strength": "must",
      "rationale": "Applies equally to every external endpoint.",
      "origin": "auto",
      "status": "active",
      "overridden": false,
      "rule": {
        "id": 88,
        "code": "NFR-G-001",
        "title": "Transport security",
        "text": "All external endpoints must use TLS 1.2 or higher.",
        "kind": "non_functional"
      }
    }
  ],
  "rules": [
    {
      "edge_id": 19,
      "scope": "fr",
      "strength": "must",
      "rationale": "The 14-day refund window constrains when a refund request is accepted.",
      "origin": "auto",
      "status": "active",
      "overridden": false,
      "rule": {
        "id": 31,
        "code": "BR-1",
        "title": "Refund eligibility window",
        "text": "Refund requests are only accepted within 14 days of purchase.",
        "kind": "business_rule"
      }
    }
  ],
  "conflicts": [
    {
      "link_id": 7,
      "kind": "fr_rule",
      "relation": "contradiction",
      "explanation": "The requirement and its rule give different response values...",
      "needs_reconcile": true,
      "source": {
        "id": 12,
        "code": "FR-1",
        "title": "Refund request submission",
        "text": "...",
        "kind": "functional"
      },
      "target": {
        "id": 45,
        "code": "NFR-2",
        "title": "Refund API latency",
        "text": "...",
        "kind": "non_functional"
      }
    }
  ],
  "pending": 0,
  "running": false,
  "error": ""
}
```

---

## 10. Frontend Presentation (As Implemented)

Two components under `frontend/src/components/requirements/` drive the user experience:

- **`RequirementPanel.tsx` (Chat-view right-hand Requirements & Rules panel)**:
  - **Header navigation & search subheader**: Features a `"Start implementing →"` button in the panel header that switches to `FrPanel`, a **text search input** filtering across `code`, `title`, `text`, and `priority` (no `kind` dropdown filter), and an **`"Action required"`** button with an open-item badge.
  - **File-grouped rows & Rule Details modal**: Groups items by source document, `Your notes`, and `Taken down` (superseded rules). Clicking any row opens a **Rule Details modal** displaying the full `Requirement Statement`, category, priority, source document, taken-down notice (when superseded), inline `Wording Quality Notes` (`vague`, `unmeasured`, `no_obligation`, `weak`, `compound`, `passive`), and a `Delete Note` button for notes (source-chunk viewers and similar-requirement chips are not shown in the UI).
  - **`Action required` / `Solved` modal**: Clicking `"Action required"` opens a two-tab dialog. `Action required` lists unresolved rule↔rule links (`kind='rule'`) where `relation === "contradiction" || relation === "refinement" || Boolean(needs_reconcile)` (`actionable()`), presenting `Rule 1` and `Rule 2` side by side with three resolution actions: **`Take down Rule 1`** (`keep_target`), **`Take down Rule 2`** (`keep_source`), and **`Ignore`** (`dismissed`), followed by an optional decision note form. `Solved` lists resolved items with `Add/Edit note` and **`Reopen`**.
- **`FrPanel.tsx` (Dedicated `frs` view: FR confirmation, completion tracking & implementation checklist modal)**:
  - **Completion tracking & 5-option filter dropdown**: A dropdown menu filters FRs by **`All`**, **`Completed`**, **`Incomplete`**, **`Draft`**, and **`Confirmed`** with live counts. Each outer FR card row renders a completion checkbox (`completed` / `completed_at`), code, title, an **`"N rules"`** summary pill (`fr.rule_count` when confirmed and `> 0`), and a `confirmed` / `not confirmed` badge. A collapsible `<details>` block above the list displays project-wide rules once for reference.
  - **FR detail modal**: Clicking any FR row opens a modal dialog (rather than expanding inline) with `Complete` / `Completed` toggle, `Edit` (`code`, `text`, `priority`), `Delete` (with confirmation), and `Confirm` (for drafts).
  - **Conflict cards & grouped read-only rule cards**: Inside the modal for a confirmed FR:
    1. Any disagreements in `entry.conflicts` appear at the top (`"Requirement and rules disagree"` or `"Rules that disagree"`), offering **`Not a conflict`** (`PATCH /requirements/links/{link_id}` with `dismissed`) and **`Ignore <rule>`** (automatically routing global rules to the per-FR override endpoint `PATCH /requirements/{fr_id}/rules/overrides/{rule_id}`).
    2. **`Project-wide` rules** render inside a **default-collapsed `<details>`** block (`applies to every requirement`).
    3. **Requirement-specific rules** render below a divider as `<section>` groups ordered by `Non-functional requirements`, `Business rules`, `Constraints & API contracts`, and `Other rules`.
    4. **Read-only rule cards (`renderRule`)**: Each card displays `strength`, `code`, `title`, a `project-wide` pill (for global rules), full rule `text`, and a `Reason` box, without per-card ignore/restore/delete buttons (while backend override/dismiss/delete APIs remain available).
- **Removed legacy surfaces**: Requirement Map / Matrix, Review tab, Features tab, standalone Quality tab/scores, `no_feature` lint, and CSV/Markdown template import have all been removed. `feature` remains strictly an internal backend matching/pairing signal and is omitted from UI views, API responses, and CSV/JSON exports.

---

## 11. Performance Design

### 11.1 Complexity

| Stage | Complexity | Notes |
|---|---|---|
| Batched rule triage (`triage`) | `O(ceil(new_rules / 20))` calls | `TRIAGE_BATCH = 20` rules packed per XML prompt |
| Blocking recall (`recall`) | `O(new_items × k)` | Pure Python + per-kind bounded queries; `k ≤ 30` with 6 slots reserved per kind |
| FR-anchored judge (`judge`) | `O(affected_confirmed_FRs)` calls | 1 FR + `≤ 30` candidate rules per call; default concurrency = 6 |
| Persistence (`upsert` / `persist`) | `O(affected_edges)` | Project-scoped advisory lock + `replace_fr` cleanup + `ON CONFLICT DO UPDATE` |

Because matching **never enumerates FR×FR or rule×rule**, there is no `O(n²)` full-table scan.

### 11.2 Indexing & Codebase Status

1. **Dynamic-dimension `vector` column & ANN status**: `requirements.embedding` and `document_chunks.embedding` are declared as un-dimensioned `vector` columns so users can switch embedding providers/models with different dimensions (e.g., 768-d local Ollama vs 1536/3072-d cloud embeddings) in Settings. Because `pgvector` HNSW indexes require a fixed `vector(n)` dimension, HNSW index creation is currently omitted; `embedding_neighbours` executes exact cosine-distance ordering scoped to `project_id`, `status = 'active'`, and `kind`. Fixing a single deployment dimension (`vector(n)`) enables drop-in HNSW indexing when needed.
2. **Elimination of `get_review`**: The legacy `/requirements/review` endpoint (which previously suffered from `O(rows × links)` scanning) and version-diffing pipeline have been removed completely; lightweight regex wording lint (`lint_requirement`) runs in-memory during `GET /requirements`.

### 11.3 Token & Latency Reference

| Operation | Estimate / Measured Benchmark | Notes |
|---|---|---|
| Batched rule triage | ~150–250 tokens / rule (batches of 20) | 20× fewer requests than single-rule triage |
| FR-anchored judge | ~1,500–2,500 tokens / FR (1 FR + ≤30 candidates) | Bound primarily by provider RPM limits at 6× concurrency |
| Full rebuild (100 FRs + 85 rules) | ~9 min total (5 triage calls ~72 s + 100 judge calls ~476 s at concurrency 6) | Widening candidates from 7 to 30 raised rule coverage from 78% to 97% |
| Incremental single-FR run | ~20–30 s per newly confirmed/edited FR | Recomputes only items with `rule_checked_at IS NULL` |

### 11.4 Scale Thresholds

| Project Size | Behaviour & Guidance |
|---|---|
| ≤ a few hundred items | Incremental runs feel lightweight; full rebuilds complete asynchronously in minutes |
| Thousands of items | Incremental runs stay fast; full `force` rebuilds benefit from fixed `vector(n)` HNSW indexing and higher provider rate limits |
| ≥ tens of thousands | Requires fixed-dimension HNSW indexing + sharded background job queueing for `force` rebuilds |

---

## 12. Evaluation & Tuning

Because "whether a rule constrains an FR" involves domain judgement, **recall** and **judge precision** should be measured separately:

1. **Gold set**: Hand-label `(FR, rule, relevant, strength)` ground-truth pairs on representative specifications.
2. **Candidate `recall@30`**: Measure what fraction of ground-truth relevant rules enter `recall()`'s top-30 pool; low recall points to missing domain vocabulary overlap, unnormalised `feature` synonyms, or code-stem prefixes.
3. **Judge `precision`**: Measure accuracy among recalled candidates; over-attachment points to tightening `JUDGE_SYSTEM` criteria or strengthening `why` verification.
4. **Human feedback signal**: Track `status='dismissed'` edges and `requirement_rule_overrides` rates to guide prompt refinement.

---

## 13. Risks & Limitations

| Risk | Description | Current Mitigation |
|---|---|---|
| **Recall ceiling** | Cross-cutting rules with low lexical and embedding similarity may miss top-30 recall | Per-kind ANN queries + 6 reserved slots per kind + explicit code-reference boost |
| **Over-attachment** | LLM may attach broad rules sharing a `feature` | Mandatory one-sentence `why` + `must/should/related` tiers + `Ignore <rule>` on conflict cards & persistent `dismissed` state |
| **Global triage false positives** | A rule misclassified as `global` skips per-FR judgement | Asymmetric `scoped` default + missing IDs default to `scoped` + `Project-wide` section rendered inside every FR modal + per-FR override API |
| **`kind='other'` outside matching pool** | `RULE_KINDS` includes only `non_functional`, `business_rule`, `constraint` | `normalise_kind` maps common aliases (`FR`, `NFR`, `BR`, `C`, etc.) before fallback to `other`; see `docs/requirement-fr-centric-redesign.md` for future options |
| **Bounded LLM FR↔rule conflict check** | Checking every `(FR, global_rule)` pair via LLM would be quadratic | Deterministic pass checks 100% of attached pairs for named metrics and endpoint parameter counts; LLM pass checks up to 2 closest attached rules per FR (capped at 120 pairs) |

---

## 14. Implementation Milestones & Acceptance Criteria

| Milestone | Scope | Status |
|---|---|---|
| P0 | `requirement_rules` DDL, `rule_checked_at` idempotent migration, and core CRUD | Completed |
| P1 | LangGraph batched `triage` + per-kind slot-reserved `recall` + concurrent FR-anchored `judge` / `persist` | Completed |
| P2 | Rule endpoints, per-FR global overrides (`requirement_rule_overrides`), rule-library deletion, Requirement Agent integration | Completed |
| P3 | FR-centric redesign: draft confirmation gate, `/frs` router, dual upload channels, conflict convergence (`needs_reconcile`, `forced_pairs`, `sync_fr_rule_conflicts`) | Completed |
| P4 | Modal UI evolution: `FrPanel` completion tracking + 5-filter dropdown + modal read-only rule cards; `RequirementPanel` Rule Details modal + `Action required` / `Solved` modal | Completed |
| P5 | Automated gold-set `recall@30` / precision benchmark suite and ongoing tuning | Future / Ongoing |

**Verified invariants**:

- Global rules create at most one `scope='global'` row per `(project_id, rule_id)`, never expanding into `N` edges, while supporting per-FR overrides.
- Human decisions (`origin='user'` and `status='dismissed'`) survive `force=True` reruns, while `replace_fr` purges stale automatic edges the model no longer endorses.
- Unconfirmed draft FRs are strictly excluded from matching, conflict checks, exports, and chat retrieval.

---

## 15. Implementation Details (LangGraph, APIs, Agent & Tests)

### 15.1 Data Model Summary

- `backend/database/init.sql` and `backend/app/database.py::initialize_database()` maintain `requirements` (with `confirmed_at`, `analysed_at`, `rule_checked_at`, plus `completed_at` migrated in `initialize_database()`), `requirement_rules`, `requirement_rule_overrides`, and `requirement_links` (`kind`, `origin`, `needs_reconcile`).

### 15.2 LangGraph Workflows

1. **Rule-matching graph (`backend/app/services/requirements/requirement_rule_service.py`)**:
   - Topology: `START → triage → recall → judge → persist → END`
   - `triage_node`: Sends batches of `TRIAGE_BATCH = 20` `<rule id="..." code="..." kind="...">` blocks; missing or ambiguous IDs default to `scoped`.
   - `recall_node`: Excludes existing `global_rule_ids` and newly triaged `globals`, running `recall()` in both directions (new confirmed FRs → `RULE_KINDS`; new `scoped` rules → confirmed `functional` rows) to build `candidates: dict[fr_id, list[rule_id]]`.
   - `judge_node`: Dispatches `build_judge_prompt` (`<functional_requirement ...>` + `<rule ...>` list) across a `ThreadPoolExecutor(max_workers=JUDGE_CONCURRENCY)` (default 6, max 16). Each completed FR immediately calls `upsert_requirement_rules(project_id, edges, replace_fr=fr_id)` and `mark_rules_checked(project_id, [fr_id])`.
   - `persist_node`: Upserts `globals` and `verdicts`, calls `clear_global_rules(project_id, scoped)` to drop stale automatic global edges when a rule moves from `global` to `scoped`, and calls `mark_rules_checked` for all processed rules.
2. **Post-analysis orchestration graph (`backend/app/services/analysis_service.py`)**:
   - `after_analysis` runs `START → organise → link → match → END` (shared across Academic and Requirement projects; inapplicable nodes act as no-ops).
   - After `match_rules` produces edges, `run_rule_matching` runs deterministic `sync_fr_rule_conflicts(project_id)` across the whole project and LLM `sync_fr_rule_conflicts(..., only_fr_ids=matched, use_llm=True)` for the FRs whose edges were just judged.

### 15.3 Rule & Link Endpoints

See §9 for the 7 rule endpoints, complemented by `GET /api/projects/{project_id}/requirements/links` (`include_fr_rule=False`, feeding `RequirementPanel`), `POST /links/analyse` (which also triggers full-project LLM `sync_fr_rule_conflicts` when `force=True`), and `PATCH /links/{link_id}` (shared by `RequirementPanel` takedown/ignore actions and `FrPanel` `Not a conflict`).

### 15.4 Requirement Chat Expert (`Requirement Agent`)

- Registered in `backend/app/agents/experts/requirement.py` (`REQUIREMENT`) with document tools plus three requirement tools (`backend/app/agents/tools/requirement.py`):
  - `list_requirements`: Calls `db.list_project_requirements(..., include_drafts=False)` (defaulting to `include_supporting=True`), returning only confirmed FRs and active/extracted rules, with optional `kind` filtering.
  - `read_requirement`: Reads one requirement by ID and records it in `ctx.remember_requirements`.
  - `rules_for_requirement`: Combines `db.list_fr_rules` (specific active rules) and `db.list_global_rules` (filtering out rules marked `dismissed` in `requirement_rule_overrides` for that FR) into a unified `"rules"` list where each entry carries `"scope": "fr" | "global"`, `"strength"`, `"rule_id"`, `"code"`, `"kind"`, `"title"`, `"text"`, and `"rationale"`, registering both the FR and all returned rules in `ctx.remember_requirements` so `ChatResponse.requirements` returns structured citations.
- `POST /api/projects/{project_id}/chat` executes the `requirement` expert through LangGraph (matching `basic` and `academic`); `POST /api/projects/{project_id}/requirements/ask` remains available for backward compatibility.

### 15.5 Performance & Inline Wording Lint

- Standalone `/requirements/review` and quality-score endpoints have been deleted; `GET /api/projects/{project_id}/requirements` and `POST /notes` compute `wording` issues inline via `requirement_wording_service.lint_requirement(row)`.
- Vector similarity queries run scoped per project and `kind` on dynamic-dimension `vector` columns (see §11.2).

### 15.6 Automated Test Coverage

- `backend/tests/test_requirement_rules.py` (**21 tests**): Covers linking new FRs to existing rules, non-materialisation of global rules per FR, reading project-wide rules once, dropping stale global edges when a rule becomes scoped while preserving human decisions, reverse lookups, preserving human `dismissed`/strength edits across forced reruns, re-enabling dismissed rules, deterministic numeric FR↔rule conflict warnings, LLM semantic FR↔rule conflict warnings, ignoring a global rule for one FR via override, deleting a rule from the whole project, warning when two rules on the same FR disagree, ignoring duplicates and plain refinements in FR warnings, batched triage (`TRIAGE_BATCH`), reserving recall slots per rule kind, defaulting missing/odd triage verdicts to `scoped`, and dropping stale automatic edges on forced reruns.
- `backend/tests/test_frs.py` (**8 tests**): Covers extracting draft FRs alongside immediately active rules, editing and deleting drafts, gating unconfirmed drafts from matching, attaching new rules to confirmed FRs, preserving confirmed FRs on document re-analysis, removal of template import endpoints, rejecting non-Requirement projects, and toggling FR `completed` state.
- `backend/tests/test_agents.py`: `test_requirement_agent_lists_rules_for_a_functional_requirement` verifies `rules_for_requirement` merges FR-specific and global rules and cites them.
- `frontend/tests/frs.test.tsx` (**14 tests**): Covers draft/confirmed counts, outer-row completion checkbox toggling, opening the FR detail modal on row click, 5-option filter dropdown (`Completed` / `Incomplete` / etc.), editing, delete confirmation, `Confirm all`, read-only rule cards with `Reason` blocks, `Project-wide` rules inside every FR modal, rule↔rule conflict cards, and FR↔rule conflict cards.
- `frontend/tests/requirements.test.tsx` (**12 tests**) and `frontend/tests/requirement-chat.test.tsx` (**2 tests**): Cover file-grouped search, Rule Details modal, `Action required` / `Solved` modal (contradictions, refinements, takedowns, reopening), inline wording hints, clarification note rollback on contradiction, and `/chat` requirement citations.

---

## 16. FR-Centric Requirements Workflow

Core principle: FRs must be accurate, human-controlled, and traceable to a single source. Functional requirements are extracted from uploaded requirement documents as **drafts** (`confirmed_at IS NULL`); only human-confirmed FRs participate in rule matching, conflict sync, and chat retrieval. Rules (BR / NFR / constraint / other) extracted from documents take effect immediately. For historical diagnostic context and proposal-vs-built comparisons, see `docs/requirement-fr-centric-redesign.md`.

### 16.1 Data Model & Clarification Notes

- `requirements.source` allows `'document' | 'note' | 'manual' | 'import'` (retaining enum compatibility; document extraction writes `'document'`, clarification notes write `'note'`).
- `requirements.confirmed_at TIMESTAMPTZ`:
  - Document extraction (`analyse_document` → `replace_document_requirements`): `functional` rows insert with `confirmed_at = NULL` (drafts); `non_functional`, `business_rule`, `constraint`, and `other` rows insert with `CURRENT_TIMESTAMP` (immediately active).
  - Clarification notes (`POST /api/projects/{project_id}/requirements/notes`): insert with `source = 'note'` and `confirmed_at = CURRENT_TIMESTAMP`. Note that `RequirementNoteRequest` and `RequirementPanel`'s note composer (`BLANK_NOTE`) currently default `kind` to `'functional'` (with a selector to choose any kind) and immediately run `analyse_links(..., only_ids=[row["id"]])`.
- `requirements.completed_at TIMESTAMPTZ`: tracks implementation completion per FR via `PATCH /frs/{fr_id}` (`{"completed": true | false}`).

### 16.2 Confirmation Gate

- Matching candidate pools (`list_requirement_rows_for_rules`), unmatched counts (`count_unmatched_requirements`), FR↔rule pairs (`list_fr_rule_pairs`), legacy `/ask`, and the Requirement Agent's `list_requirements` enforce:
  `(r.kind <> 'functional' OR r.confirmed_at IS NOT NULL)`.
- `GET /requirements` and `GET /requirements/export` call `list_project_requirements`, which defaults to `include_drafts=False, include_supporting=True`: draft FRs appear exclusively in `FrPanel`, while rules extracted from `supporting` documents **are included** by default in `GET /requirements`, exports, and agent listing (callers can pass `include_supporting=False` to exclude supporting-document rows).
- **Re-analysing a document preserves confirmed FRs**: `replace_document_requirements` keeps active confirmed `functional` rows for that document and skips re-inserting extracted FRs whose case-insensitive `code` or normalised `text` matches an already confirmed FR.

### 16.3 Document Extraction & Kind Normalisation

- `requirement_service.SYSTEM_PROMPT` extracts requirements across chunk batches into `functional`, `non_functional`, `business_rule`, `constraint`, and `other`.
- `normalise_kind` maps common shorthand aliases (`fr`, `func`, `feature` → `functional`; `nfr`, `quality` → `non_functional`; `br`, `rule` → `business_rule`; `c`, `constraints` → `constraint`) before falling back to `other`.
- Channel-specific prompt clauses are appended based on the document's upload channel (see §16.8).

### 16.4 Dedicated FR Router (No Template Import)

Implemented in `backend/app/routers/frs.py` under `/api/projects/{project_id}/frs`:

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/projects/{project_id}/frs` | List active FRs (drafts first) with `rule_count`, `global_rule_count`, per-kind counts, `completed` / `completed_at`, `counts` (`total`, `draft`, `confirmed`), and `{pending, running, error}` |
| `PATCH` | `/api/projects/{project_id}/frs/{fr_id}` | Edit `code`, `title`, `text`, `priority`, or toggle `completed`. **Edits to `title` or `text`** reset both `analysed_at` and `rule_checked_at` to `NULL`, run deterministic `sync_fr_rule_conflicts` synchronously for `[fr_id]`, and queue LLM `sync_fr_rule_conflicts(..., use_llm=True)` in `BackgroundTasks`; toggling `completed` alone leaves analysis/matching timestamps untouched |
| `DELETE` | `/api/projects/{project_id}/frs/{fr_id}` | Delete the FR and recompute link supersession state |
| `POST` | `/api/projects/{project_id}/frs/confirm` | Confirm specified draft IDs (or all drafts when omitted), resetting `analysed_at` and `rule_checked_at` and queueing `after_analysis` |

CSV/Markdown template import (`fr_import_service.py` and template download routes) has been removed; uploading documents is the sole document ingestion path for FRs.

### 16.5 Scope of Relation & Conflict Checking

- **Cross-kind rule pairing**: `requirement_link_service.analyse_links` pairs across all non-functional kinds (`non_functional`, `business_rule`, `constraint`, `other`) and never pairs FR ↔ FR.
- **Deterministic `forced_pairs` recall floor**: Guarantees comparison of rules sharing normalised endpoints, differing values for the same metric/unit family, or normalised `feature` names (`MAX_FORCED_PER_RULE = 6`, `MAX_FORCED_PAIRS = 80`).
- **Relation surfacing in `FrPanel` vs `RequirementPanel`**:
  - Inside `FrPanel` (`_rule_conflicts`), only `contradiction` or `needs_reconcile=true` links appear; plain `duplicate` and plain `refinement` links stay hidden.
  - Inside `RequirementPanel`'s `"Action required"` modal (`actionable()`), `contradiction`, `refinement`, and `needs_reconcile=true` links are surfaced (hiding only plain `duplicate`), allowing users to retire a broader rule in favour of a refinement (`Take down Rule 1 / 2`) or `Ignore` the warning.
- **Two-tier `sync_fr_rule_conflicts`**: Stores deterministic and bounded LLM (`MAX_FR_RULE_PER_FR = 2`, `MAX_FR_RULE_PAIRS = 120`) FR↔rule disagreements in `requirement_links(kind='fr_rule', origin='deterministic' | 'model')`, surfaced exclusively inside `FrPanel` modals.

### 16.6 Frontend Interaction Summary (`FrPanel.tsx` & `RequirementPanel.tsx`)

- `/projects/:id/frs` is accessible from the sidebar on Requirement projects and via `"Start implementing →"` in `RequirementPanel`.
- `FrPanel.tsx` renders compact outer rows (completion checkbox, code, title, `"N rules"` badge, confirmation pill) filtered by a 5-option dropdown (`All`, `Completed`, `Incomplete`, `Draft`, `Confirmed`), and opens an **FR detail modal** on click containing conflict warning cards (`Not a conflict` / `Ignore <rule>`), a default-collapsed `Project-wide` `<details>` section, and `<section>` blocks of read-only rule cards with `Reason` callouts.

### 16.7 Removal of Versioning & Review Surface

- Legacy versioning (`requirement_history_service.py`, `/changes*`, `/versions*`, `base`/`update` roles, `requirement_versions` queries) and standalone `GET /requirements/review`, Review tab, `/requirements/questions`, and Features tab have been deleted.
- Rules take effect on extraction and FRs take effect on confirmation; superseded rules are managed through `Take down Rule 1 / 2` (`keep_target` / `keep_source`) in `Action required` and grouped under `Taken down`.

### 16.8 Dual Upload Channels (`requirements` vs `supporting`)

Because misclassification costs are asymmetric (a rule misclassified as an FR becomes a harmless deletable draft, whereas an FR misclassified as a rule bypasses confirmation and enters the rule pool immediately), uploads are split into two explicit channels:

- **`requirements` channel** (SRS / URS): May contain FRs. `REQUIREMENTS_CLAUSE` instructs the model to extract each numbered functional requirement section (`FR-1`, `REQ-01`, etc.) as one `functional` entry preserving its identifier in `code` (without turning loose prose into FRs), alongside NFRs, BRs, and constraints. Missing numbers are immediately visible as sequence gaps during human confirmation in `FrPanel`.
- **`supporting` channel** (policies, interface specs, API contracts): Must not define FRs. `SUPPORTING_CLAUSE` forbids emitting FRs in the prompt, and `parse_reply(..., category="supporting")` **hard-filters out any `kind == "functional"` items** in Python so supporting documents only ever feed rules into the project.
- **Persistence & immutability**: Stored in `project_documents.category` (`CHECK (category IN ('requirements', 'supporting'))`), set via the `category` form field on `POST /api/projects/{project_id}/documents` (422 on unknown values; non-Requirement projects ignore the field and store `'requirements'`). Channel selection is immutable after upload — to move a file between channels, delete it (checking cascade options as needed) and re-upload under the target channel. The Files UI renders separate dropzones and upload buttons (`Add requirement files` / `Add supporting files`) for Requirement projects.

### 16.9 Soft Document Deletion & Provenance

- **Provenance via soft delete**: Deleting a document sets `project_documents.deleted_at`, deletes stored files and `document_chunks`, and keeps the `project_documents` row intact so surviving FRs and rules always remember which file they came from (labelled `file removed` in the UI).
- **User-controlled cascade flags**: `DELETE /api/projects/{project_id}/documents/{doc_id}?delete_rules=&delete_frs=` exposes two opt-in checkboxes (unchecked by default in the confirmation dialog):
  - Default (neither set): Soft-deletes the file while keeping all extracted FRs and rules.
  - `delete_rules=true`: Deletes non-functional items (`kind <> 'functional'`) from that document, cascading to `requirement_rules`, `requirement_rule_overrides`, and `requirement_links`.
  - `delete_frs=true`: Deletes functional requirements (both drafts and confirmed FRs) from that document.
- **Hiding empty removed documents**: `list_requirement_documents` omits soft-deleted documents whose remaining committed requirement count is `0`, preventing empty file groups in `RequirementPanel`.

---

## Appendix A: Core DDL Summary

Full schema definitions live in `backend/database/init.sql` and idempotent migrations in `backend/app/database.py::initialize_database()`:

```sql
-- 1. requirements table (relevant columns)
CREATE TABLE IF NOT EXISTS requirements (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id      BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    document_id     BIGINT REFERENCES project_documents(id) ON DELETE CASCADE,
    source          VARCHAR(20) NOT NULL DEFAULT 'document'
                        CHECK (source IN ('document', 'note', 'manual', 'import')),
    status          VARCHAR(20) NOT NULL DEFAULT 'active'
                        CHECK (status IN ('active', 'superseded')),
    superseded_by   BIGINT REFERENCES requirements(id) ON DELETE SET NULL,
    code            VARCHAR(40) NOT NULL DEFAULT '',
    title           VARCHAR(120) NOT NULL,
    text            TEXT NOT NULL,
    kind            VARCHAR(20) NOT NULL
                        CHECK (kind IN ('functional', 'non_functional', 'business_rule', 'constraint', 'other')),
    priority        VARCHAR(20) NOT NULL DEFAULT '',
    feature         VARCHAR(80) NOT NULL DEFAULT '',
    position        INT NOT NULL DEFAULT 0,
    embedding       vector,
    analysed_at     TIMESTAMPTZ,
    confirmed_at    TIMESTAMPTZ,
    rule_checked_at TIMESTAMPTZ,
    completed_at    TIMESTAMPTZ, -- added via idempotent migration in database.py::initialize_database()
    created_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP
);

-- 2. requirement_links (with rule↔rule and FR↔rule conflict extensions)
CREATE TABLE IF NOT EXISTS requirement_links (
    id              BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    project_id      BIGINT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
    source_id       BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    target_id       BIGINT NOT NULL REFERENCES requirements(id) ON DELETE CASCADE,
    relation        VARCHAR(20) NOT NULL CHECK (relation IN ('duplicate', 'refinement', 'contradiction')),
    kind            VARCHAR(20) NOT NULL DEFAULT 'rule' CHECK (kind IN ('rule', 'fr_rule')),
    origin          VARCHAR(20) NOT NULL DEFAULT 'model' CHECK (origin IN ('model', 'deterministic')),
    explanation     TEXT NOT NULL DEFAULT '',
    needs_reconcile BOOLEAN NOT NULL DEFAULT FALSE,
    resolution      VARCHAR(20) NOT NULL DEFAULT '',
    resolution_note TEXT NOT NULL DEFAULT '',
    resolved_at     TIMESTAMPTZ,
    created_at      TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (source_id, target_id)
);

-- 3. For requirement_rules and requirement_rule_overrides, see §4.2 and §4.3.
```

---

## Appendix B: Live Prompt Skeletons (`requirement_rule_service.py`)

**Batched Rule Triage (`TRIAGE_SYSTEM` + `build_triage_prompt`)**

```text
System:
You decide, for each rule below, whether it applies to every functional requirement or only to some of them. Reply with one JSON object only:
{"rules": [{"id": 12, "scope": "global", "why": "..."}]}

global: the rule constrains every functional requirement in exactly the same way, and no subset of features is affected more than another. Examples: "all API responses are JSON", "all timestamps are stored in UTC", "every endpoint requires authentication".

scoped: the rule is about specific capabilities, screens, endpoints, data or workflows. Being a security, performance, availability or compliance rule does NOT make it global — if the text names something concrete the system does, it is scoped.

Default to scoped. A global rule is never attached to any individual functional requirement, so answer global only when nothing narrower is being described.
why: one short sentence; for a scoped rule, name the capability it constrains.
Include every rule id exactly once. Use only the text given.

User (up to TRIAGE_BATCH = 20 rules per call):
<rule id="12" code="NFR-G-001" kind="non_functional">
...
</rule>
```

**FR-Anchored Judgement (`JUDGE_SYSTEM` + `build_judge_prompt`)**

```text
System:
You decide which of the listed rules a developer must follow when implementing the given functional requirement. Reply with one JSON object only:
{"rules": [{"id": 12, "relevant": true, "strength": "must", "why": "..."}]}

Rules:
- relevant: true only if the rule constrains how this functional requirement is built or verified.
- strength: "must" (mandatory), "should" (recommended), "related" (context only).
- why: one short sentence explaining the link.
- Choose only from the ids given. Never invent a rule. Judge from the point of view of implementing the functional requirement.

User:
<functional_requirement id="187" code="FR-IDENTITY-001" feature="Identity">
...
</functional_requirement>

Rules:
<rule id="31" code="BR-I-001" kind="business_rule">...</rule>
```
