# Requirement Expert: FR-Centric Rule Checklists — Diagnosis, Redesign Proposal & As-Built Alignment

| Item | Details |
|---|---|
| Status | **Mixed (Implemented Core + Unimplemented Proposals)**:<br>• **Implemented**: P0 per-FR global-rule visibility & `global_rule_count`, Requirement Agent global-rule merging (`rules_for_requirement`), and §13 backend conflict convergence (`needs_reconcile`, deterministic `forced_pairs`, two-tier `sync_fr_rule_conflicts`), per-FR global-rule overrides (`requirement_rule_overrides`), and project-wide rule deletion (`DELETE /rule-library/{rule_id}`); UI evolved in Nov 2026 to modal-based read-only rule cards (`FrPanel` completion tracking + 5-filter dropdown) and the `Action required` / `Solved` resolution modal (`RequirementPanel`).<br>• **Proposed / Unimplemented**: P1 replacing the default chat-side right panel with `FrPanel`, API `counts` / `groups` / `rule_total` fields & `GET /rules/overview`, `kind='other'` inclusion in `RULE_KINDS`, UI override for triage `scope`, recall code-stem/prefix matching, and gold-set benchmark evaluation. |
| Date | 2026-10-20 (Initial Diagnosis & Proposal) / 2026-11-06 (Codebase Alignment) |
| Scope | `backend/app/services/requirements/{requirement_rule_service,requirement_link_service}.py`, `backend/app/database.py`, `backend/app/routers/{frs,requirements}.py`, `backend/app/schemas/requirement.py`, `backend/app/agents/{tools,experts}/requirement.py`, `frontend/src/components/requirements/{FrPanel,RequirementPanel}.tsx` |
| Goal | Give every confirmed FR a complete "rules to follow during implementation" checklist — project-wide conventions + NFRs + BRs + API/constraints — with inline conflict warnings |

---

## 1. 2026-10-20 Pre-Redesign Diagnosis Baseline: Summary

> **Historical Baseline Note (§§1–3)**: Sections 1 through 3 record the **2026-10-20 Pre-Redesign Diagnosis Baseline** explaining why this redesign was initiated. Each finding is annotated with its current status as of 2026-11-06 (**`[Resolved]`** or **`[Still Present]`**).

In the 2026-10-20 baseline, **the data layer had already implemented FR → rule matching, but the product surface failed to present it as a complete checklist per FR**. Three layers of misalignment existed at the time:

1. **`[Still Present — Separate View Retained, Shortcut Added]` Entry-point misalignment**: The default right-hand panel in the chat view (`RequirementPanel`) listed requirements/rules grouped by document and focused on relation decisions, while FR → rule checklists lived in the separate `frs` sidebar view (`FrPanel`). (*Current status: the chat view's right-hand panel is still `RequirementPanel`, though its header now provides a `"Start implementing →"` button to jump straight to `FrPanel`.*)
2. **`[Resolved]` Content misalignment**: Project-wide rules (`scope='global'`) were deliberately omitted from individual FR checklists and tucked into a collapsed `<details>` block at the top of `FrPanel`, hiding cross-cutting API conventions, security, availability, and observability rules from per-FR views. (*Current status: `FrPanel`'s FR detail modal now renders `entry.global` inside a dedicated `Project-wide` `<details>` group.*)
3. **`[Partially Mitigated — Global Rules Merged in UI; Recall Enhancements Pending]` Completeness misalignment**: Judgement ran one LLM call per FR and kept only specific edges judged relevant. Nearly a quarter of FRs had 0–1 specific rules; combined with point 2, opening an FR often showed an empty or near-empty checklist. (*Current status: surfacing `Project-wide` rules ensures every confirmed FR displays its full project baseline, though the recall enhancements in §7 remain unimplemented.*)

Two concrete defects identified in the baseline:

- **`[Resolved]`** The chat agent's `rules_for_requirement` tool originally called `list_fr_rules()` only (which excludes `global` edges), making project-wide rules invisible to the LLM despite both the expert instruction and tool docstring promising them (now fixed in `backend/app/agents/tools/requirement.py` by merging non-overridden global rules and registering citations).
- **`[Still Present]`** `kind='other'` is excluded from `RULE_KINDS = ("non_functional", "business_rule", "constraint")`, so `other` items never participate in FR ↔ rule matching (they only participate in `requirement_link_service` rule relation checks).

> Earlier versions of `docs/requirement-rule-matching.md` (§6.4 / §16.6) stated that global rules were not rendered inside each FR. This redesign reversed that presentation choice: **global rules are still stored as a single `scope='global'` edge (never materialised into `N` edges), but are merged into every FR's checklist at read/display time** (see updated `docs/requirement-rule-matching.md` §6.4 and §16.6).

---

## 2. 2026-10-20 Pre-Redesign Diagnosis Baseline: Empirical Evidence (Reference Project 3)

> **Baseline Snapshot**: Distribution measured on local reference Project 3 on 2026-10-20.

```text
FRs: 100 (all confirmed)   Rules: 85   FR → Rule specific edges: 299
Global rules: 7
Distribution of requirement-specific rules per FR:
  0 rules:   3
  1 rule:   23
  2 rules:  19
  3 rules:  22
  4 rules:  12
  5 rules:  12
  6–10:      9
```

Over a quarter of FRs had only 0–1 specific rules, while 7 high-value `global` rules applied to every FR:

| Code | Title | Summary |
|---|---|---|
| NFR-G-001 | Transport security | All external endpoints must enforce TLS 1.2+ |
| NFR-G-002 | Availability target | Production monthly availability ≥ 99.9% |
| NFR-G-003 | Secrets management | Production secrets must reside in a secret manager |
| NFR-G-005 | Time representation | Store all timestamps in UTC |
| NFR-G-006 | Service observability | Emit correlation IDs and structured logs across all services |
| CON-G-002 | API contract standard | Use a unified JSON error envelope for non-2xx public API responses |
| *(no code)* | Common API conventions | Authentication, role, and resource-level authorisation conventions |

**Current status `[Resolved]`**: Previously hidden inside the top-level `<details>` summary, all active non-overridden project-wide rules now appear under `Project-wide` inside every confirmed FR's detail modal in `FrPanel`.

---

## 3. 2026-10-20 Pre-Redesign Diagnosis Baseline: Root Causes in Code

### 3.1 `[Still Present]` Default Chat-Side Panel Is Not FR-Centric

- `ProjectPage.tsx`: Renders `FrPanel` only when `activeView === "frs"`; the `chat` view's right-hand pane still renders `RequirementPanel`.
- `RequirementPanel.tsx`: Reads `GET /requirements` and `GET /requirements/links` without calling `/requirements/{id}/rules`; NFRs, BRs, and constraints appear as document-grouped entries, with `"Start implementing →"` navigating to `FrPanel`.

### 3.2 `[Resolved]` Project-Wide Rules Were Excluded from Per-FR Checklists

- `backend/app/database.py::list_fr_rules()` queries `AND rr.fr_id = %s` (intentionally omitting `global` edges so specific counts and reverse lookups stay clean), while `list_global_rules()` reads `scope='global'` separately and `GET /requirements/{requirement_id}/rules` returns both `rules` and `global` in a single response.
- **Resolution**: `FrPanel.tsx` now renders `entry.global` (`Project-wide`) alongside `entry.rules` inside the FR detail modal, and `database.py::FR_SELECT` now computes `global_rule_count` (excluding global rules dismissed for that FR via `requirement_rule_overrides`).

### 3.3 `[Resolved]` Chat Agent Could Not See Global Rules

- Previously, `rules_for_requirement` in `backend/app/agents/tools/requirement.py` called `db.list_fr_rules(...)` alone, contradicting `experts/requirement.py` ("rules with scope 'global' apply to the whole project").
- **Resolution**: `rules_for_requirement` now merges `db.list_fr_rules(...)` with non-overridden `db.list_global_rules(...)` and registers every returned rule in `ctx.remember_requirements` so citations like `[NFR-G-001]` resolve cleanly.

### 3.4 `[Still Present]` `kind='other'` Black Hole in Matching

- `requirement_service.py` permits `kind='other'`, whereas `RULE_KINDS = ("non_functional", "business_rule", "constraint")` in `requirement_rule_service.py` and `database.py` excludes `'other'`. Any requirement classified as `'other'` still skips FR ↔ rule matching (even though `FrPanel.tsx` already defines `other: "Other rules"` in `RULE_KIND_ORDER`).

### 3.5 `[Resolved]` Rule Rows Displayed Too Little Information

- Previously, `FrPanel.tsx::renderRule()` rendered only `rule.code + rule.title`, omitting `rule.text` and hiding `rationale` inside a hover `title` attribute.
- **Resolution**: `renderRule()` now renders clean cards displaying `strength` (`must` / `should` / `related`), `code`, `title`, a `project-wide` tag (when `scope === "global"`), full `rule.text`, and a labelled `Reason` box for `link.rationale` (source filename and `origin` are omitted to keep cards uncluttered).

### 3.6 `[Still Present — Impact Mitigated, No UI Toggle]` Triage Scope Cannot Be Edited in UI

- `requirement_rule_service.py` triages rules into `global` vs `scoped` in batches. While `global` rules are now badged `project-wide` inside every FR modal and can be ignored per-FR via conflict cards / override endpoints, the UI still provides no manual toggle to reclassify a `global` rule back to `scoped`.

---

## 4. Target Design vs As-Built Implementation

> **As-Built Note**: The core data model semantics (single global edge in storage, read-time merging per FR, per-FR global overrides) were fully implemented, while the table schema, API payload shape, and Nov 2026 UI took a cleaner, more streamlined shape than originally sketched below.

### 4.1 User-Facing Checklist Shape

Original inline-expansion mockup from the 2026-10-20 proposal:

```text
┌ FR-IDENTITY-001  Register account                      confirmed ┐
│ The system shall let a buyer register an account ...              │
│                                                                   │
│ Must follow during implementation:                                │
│ ▸ Project-wide (7)  applies to every requirement                  │
│    must  NFR-G-001  Transport security — TLS 1.2+ on endpoints …  │
│ ▸ Non-functional requirements (4)                                 │
│    must  NFR-C-004  PII and password handling …                   │
│ ▸ Business rules (1)                                              │
│    must  BR-I-001   Email uniqueness is case-insensitive …        │
│ ▸ Constraints & API contracts (1)                                 │
│    must  API-IDENTITY-001  POST /auth/register …                  │
└───────────────────────────────────────────────────────────────────┘
```

**As-Built UI (Nov 2026)**:
- **FR detail modal instead of inline row expansion**: Clicking an FR row in `FrPanel.tsx` opens a dedicated **FR detail modal**; outer list rows remain compact, showing a completion checkbox (`completed`), code, title, an `"N rules"` badge (`fr.rule_count` for confirmed FRs with `> 0` specific rules), and a `confirmed` / `not confirmed` pill.
- **Modal sections**: Disagreement warnings (`renderConflicts`) appear at the top when present, followed by a **default-collapsed** `Project-wide` `<details>` block (`applies to every requirement`), a horizontal divider, and `<section>` groups per specific rule kind (`Non-functional requirements`, `Business rules`, `Constraints & API contracts`, `Other rules`).
- **Read-only rule cards**: Rule cards (`renderRule`) display `strength`, `code`, `title`, `project-wide` pill, `text`, and `Reason` without per-card ignore/restore/delete buttons; `Not a conflict` and `Ignore <rule>` action buttons appear on conflict warning cards (`renderConflicts`), while all backend override/dismiss/delete endpoints remain available.

### 4.2 Set Semantics (Implemented via Dedicated Override Table)

For a confirmed FR `f`:

```text
EffectiveGlobal(project, f) = { g ∈ requirement_rules(scope='global', status='active')
                                | override(f, g.rule_id) != 'dismissed' }
Specific(f)                 = requirement_rules(fr_id=f, scope='fr', status='active')
```

- **Global rules are never fanned out into `N` edges**; merging happens at read time.
- **As-built schema difference**: Whereas the initial proposal considered storing per-FR global exceptions as dismissed rows inside `requirement_rules(scope='fr')`, **the actual implementation introduced a dedicated `requirement_rule_overrides(project_id, fr_id, rule_id, status)` table**, keeping `requirement_rules` and `upsert_requirement_rules(..., replace_fr=fr_id)` completely free of synthetic exception edges.

### 4.3 API Payload Comparison (Proposed vs As-Built)

The original proposal sketched server-computed `counts` and `groups` fields on `GET /api/projects/{pid}/requirements/{fr_id}/rules` and `rule_total` on `GET /frs`.

**As-Built API Contract**:
- **`RequirementRulesResponse` did NOT add `counts` or `groups`** (grouping and active-count calculation happen client-side in `FrPanel.tsx`). Instead, it retained `fr`, `global` (Pydantic field `global_rules` with alias `"global"`, marking overridden rows with `status="dismissed", overridden=true`), `rules`, `pending`, `running`, `error`, and **added `conflicts: list[RuleConflict]`** for inline rule↔rule and FR↔rule disagreements.
- **`FrResponse` (`GET /api/projects/{pid}/frs`) added `global_rule_count: int = 0`** (alongside `completed: bool`, `completed_at: Optional[datetime]`, `non_functional_count`, `business_rule_count`, and `constraint_count`), **without adding `rule_total`**.

---

## 5. Backend Checklist (Proposal vs As-Built)

### 5.1 `backend/app/database.py`

| Original Proposal | Status | As-Built Implementation |
|---|---|---|
| Add `global_rule_count` subquery to `FR_SELECT`, keep `rule_count` | **Implemented** | Counts active `scope='global'` edges not marked `dismissed` for that FR in `requirement_rule_overrides`; also includes `completed_at` / `completed` and per-kind counts. |
| Keep `list_fr_rules` scoped to `rr.fr_id = %s` | **Implemented** | Unchanged; returns specific edges only. |
| Add `list_fr_rule_set` / `count_fr_rule_set` | **Superseded** | Implemented cleanly via `requirement_rule_overrides` (`list_rule_overrides`, `set_requirement_rule_override`) instead; `list_fr_rule_set` and `count_fr_rule_set` were not added. |
| Include `other` in `RULE_KINDS` | **Unimplemented** | `RULE_KINDS` remains `("non_functional", "business_rule", "constraint")`. |

### 5.2 `backend/app/services/requirements/requirement_rule_service.py`

| Original Proposal | Status | As-Built Implementation |
|---|---|---|
| Include `other` in `RULE_KINDS` or normalise at extraction | **Unimplemented** | Matching still targets the 3 core rule kinds (`normalise_kind` maps known aliases only). |
| Keep `global` excluded in `recall_node`, merge at display layer | **Implemented** | Global rules skip per-FR recall and merge at read/display time. |
| Make `triage` scope visible & user-overridable in UI | **Partially Implemented** | Batched `TRIAGE_BATCH = 20`; `project-wide` tag and per-FR override exist, but no UI control flips `global` ↔ `scoped`. |
| Keep `judge_node` focused on specific edges | **Implemented** | Concurrent FR-anchored judgement with `replace_fr` cleanup. |

### 5.3 `backend/app/routers/requirements.py`

| Original Proposal | Status | As-Built Implementation |
|---|---|---|
| Enrich `get_requirement_rules` | **Implemented (Adjusted)** | Applies `list_rule_overrides` (`overridden=True`) and adds `conflicts=_rule_conflicts(...)`; omits `counts` and `groups`. |
| Retain `get_global_rules` (`GET /rules/global`) | **Implemented** | Feeds `FrPanel`'s top-level project-wide summary `<details>`. |
| Per-FR global rule override endpoint | **Implemented (Dedicated Route)** | Implemented as `PATCH /api/projects/{project_id}/requirements/{requirement_id}/rules/overrides/{rule_id}` (rather than adding `fr_id` to `resolve_rule`), plus `DELETE /rule-library/{rule_id}` for project-wide rule deletion. |
| Add `GET /rules/overview` (P1) | **Unimplemented** | Not added. |

### 5.4 `backend/app/routers/frs.py` & `schemas/requirement.py`

| Original Proposal | Status | As-Built Implementation |
|---|---|---|
| Add `global_rule_count` to `FrResponse` | **Implemented** | Added `global_rule_count: int = 0` (plus `completed` / `completed_at`); `rule_total`, `RuleCounts`, and `RuleGroup` were not added. |
| Add `PATCH /frs/{id}/rules/{rule_id}` | **Superseded by §5.3** | Handled by `/requirements/{requirement_id}/rules/overrides/{rule_id}`; `PATCH /frs/{fr_id}` handles field edits, `completed` toggling, and triggering `sync_fr_rule_conflicts`. |

### 5.5 `backend/app/agents/tools/requirement.py` & `experts/requirement.py`

**As-Built Shape (Unified Array)**:
- Instead of adding a separate `"project_wide"` top-level key or an `implementation_brief` tool as originally sketched, `rules_for_requirement` merges `db.list_fr_rules(...)` and non-overridden `db.list_global_rules(...)` into a **single `"rules"` array** where each item carries `"scope": "fr" | "global"`:
  ```json
  {
    "requirement": { "id": 187, "code": "FR-IDENTITY-001", "kind": "functional" },
    "rules": [
      {
        "scope": "fr",
        "strength": "must",
        "rule_id": 31,
        "code": "BR-I-001",
        "kind": "business_rule",
        "title": "...",
        "text": "...",
        "rationale": "..."
      },
      {
        "scope": "global",
        "strength": "must",
        "rule_id": 88,
        "code": "NFR-G-001",
        "kind": "non_functional",
        "title": "...",
        "text": "...",
        "rationale": "..."
      }
    ]
  }
  ```
- `ctx.remember_requirements` registers both the FR and all returned specific and global rules; `REQUIREMENT` in `backend/app/agents/experts/requirement.py` instructs the model to call `rules_for_requirement` first, notes that `scope "global"` applies to the whole project, and requires `[CODE]` / `[#id]` citations.

---

## 6. Frontend Checklist (Proposal vs Nov 2026 UI)

### 6.1 `frontend/src/components/requirements/FrPanel.tsx` (Implemented & Evolved to Modal UI)

1. **FR detail modal**: Clicking an FR row opens a modal dialog (dismissible via `Escape` or backdrop click).
2. **Completion tracking & 5-option filter dropdown**: Outer rows and modal header include `completed` (`completed_at`) toggles, paired with a 5-option filter dropdown (**`All`**, **`Completed`**, **`Incomplete`**, **`Draft`**, **`Confirmed`**).
3. **Grouped project-wide & specific rules**: Inside the modal, `Project-wide` rules render in a default-collapsed `<details>` block (`applies to every requirement`), followed by `<section>` groups ordered by `kind`; a top-of-panel `<details>` summary also lists project-wide rules.
4. **Outer rule badge**: Confirmed outer FR rows with `rule_count > 0` display `"N rules"` (with tooltip `"N requirement-specific rules"`).
5. **Read-only rule cards & conflict-card actions**: `renderRule()` renders clean read-only cards (`strength`, `code`, `title`, `project-wide` tag, `text`, `Reason`), while `renderConflicts()` renders conflict cards at the top of the modal with `Not a conflict` and `Ignore <rule>` (routing global rules to the per-FR override endpoint).

### 6.2 `frontend/src/components/requirements/RequirementPanel.tsx` (P1 Default Chat-Side Panel Replacement: **Unimplemented / Future Work**)

> **Status: Unimplemented / Future Work**

Option B in the original proposal suggested replacing `RequirementPanel` in the chat view's right-hand pane with an FR-centric list + secondary Rules library.

**Current implementation retains separate panels while streamlining `RequirementPanel`**:
- The chat view's right-hand pane remains `RequirementPanel`, featuring a **`"Start implementing →"`** header button that switches to `FrPanel`.
- Legacy Review, Quality, Features, and Map tabs are gone. `RequirementPanel` provides text search, file/`Your notes`/`Taken down` groups, a **Rule Details modal** on row click (with inline `Wording Quality Notes`), and an **`"Action required"`** button opening the two-tab (`Action required` / `Solved`) conflict & refinement resolution modal.

### 6.3 `frontend/src/types/index.ts` & Override Semantics

- `Fr` includes `global_rule_count`, `completed`, and `completed_at` (`rule_total` was not added); `FrRules` includes `conflicts: FrRuleConflict[]`, and `FrRuleLink` includes `overridden?: boolean`.
- Human decision scopes on backend endpoints:

| Endpoint | Scope of Effect | Storage |
|---|---|---|
| `PATCH /api/projects/{id}/requirements/rules/{edge_id}` | Whole project (when `scope='global'`) or single FR edge (`scope='fr'`) | Updates `requirement_rules` (`origin='user'`) |
| `PATCH /api/projects/{id}/requirements/{fr_id}/rules/overrides/{rule_id}` | Only that single FR | Upserts/deletes row in `requirement_rule_overrides` |
| `DELETE /api/projects/{id}/requirements/rule-library/{rule_id}` | Entire project | Deletes rule from `requirements` (cascades to edges, overrides, links) |

---

## 7. Matching Recall Enhancements & Benchmarking (Unimplemented / Future Work)

> **Status: Except for item 5 (display-layer global merging) and `normalise_feature` inside `requirement_link_service.py`, the items in this section remain Unimplemented / Future Work for `requirement_rule_service.py`.**

1. **`[Unimplemented]` Recall logging & telemetry**: `MAX_CANDIDATES = 30`, `PER_KIND_SLOTS = 6`, and `EMBEDDING_PER_KIND = 10` are active, without persisted recall distribution metrics.
2. **`[Unimplemented]` Code-stem / prefix matching in `recall()`**: `requirement_rule_service._code_reference` checks whether a full `code` string appears literally inside the other item's `text`; deterministic stem matching across codes like `API-CART-001` ↔ `FR-CART-001` (`IDENTITY` / `CART` / `PAYMENT`) has not been added.
3. **`[Unimplemented in rule matching / Implemented in link analysis]` Feature normalisation**: `requirement_rule_service._feature()` still performs exact `casefold()` matching; note, however, that **`normalise_feature()` (lowercasing, stripping punctuation, singularising plurals) WAS implemented in `requirement_link_service.py`** for deterministic rule↔rule `forced_pairs`.
4. **`[Unimplemented]` Including `kind='other'` in `RULE_KINDS`** (see §3.4 and §5.2).
5. **`[Implemented]` Mitigating triage false-global cost**: Merging `Project-wide` rules into every FR detail modal ensures rules triaged as `global` remain visible during per-FR implementation rather than disappearing.
6. **`[Unimplemented]` Gold-set benchmark**: A hand-labelled `(FR, rule, relevant)` evaluation harness for `recall@30` and judge precision has not yet been added.

---

## 8. Compatibility & Migrations

- **Idempotent schema migrations (Completed)**: `backend/database/init.sql` and `backend/app/database.py::initialize_database()` idempotently create `requirement_rule_overrides`, add `kind`, `origin`, and `needs_reconcile` to `requirement_links`, and migrate `requirements.completed_at`.
- **Documentation alignment (Completed)**: `docs/requirement-rule-matching.md` (§6.4, §16.6) has been updated to reflect read-time global rule merging and `requirement_rule_overrides`.

---

## 9. Automated Test Alignment (As Implemented)

| Test Suite | Count | Verified Behaviour |
|---|---|---|
| `backend/tests/test_requirement_rules.py` | **21 tests** | `test_global_rule_is_not_materialised_per_requirement` (no per-FR fan-out while `global` is returned), `test_project_wide_rules_are_read_once_not_per_requirement` (`rule_count` counts specific edges while `global_rule_count` tracks globals), `test_a_global_rule_can_be_ignored_for_one_fr_only` (per-FR override), `test_a_rule_can_be_deleted_from_the_whole_project`, deterministic & LLM FR↔rule conflicts, rule↔rule conflict warnings per FR, batched triage, per-kind slot reservation, and forced rerun cleanup. |
| `backend/tests/test_agents.py` | Dedicated agent test | `test_requirement_agent_lists_rules_for_a_functional_requirement` verifies `rules_for_requirement` returns both `scope='fr'` and `scope='global'` rules in `"rules"` and cites them. |
| `backend/tests/test_frs.py` | **8 tests** | Draft extraction gate, draft edit/delete, matching only after confirmation, attaching new rules to confirmed FRs, preserving confirmed FRs on re-analysis, template import removal, and `test_toggle_fr_completed`. |
| `frontend/tests/frs.test.tsx` | **14 tests** | Opening the FR detail modal on row click, outer completion checkbox & 5-option filter dropdown, `Project-wide` section inside every FR modal, clean read-only rule cards with `Reason` blocks (no per-card delete/ignore buttons), and rule↔rule plus FR↔rule conflict cards (`Ignore <rule>`). |
| `frontend/tests/requirements.test.tsx` | **12 tests** | File-grouped list & search, Rule Details modal, `Action required` modal surfacing both `contradiction` and `refinement` with takedown/ignore/reopen flows, inline wording hints, and note rollback on contradiction. |

---

## 10. Phased Roadmap & Current Status

| Phase | Scope | Current Status | Notes |
|---|---|---|---|
| **P0** | Render `Project-wide` inside each FR; show full rule text & `Reason`; add `global_rule_count`; merge global rules in `rules_for_requirement` | **Implemented** | Live in production and evolved to the FR detail modal |
| **P1** | Make FR-centric panel the default chat-side view; add `GET /rules/overview` and server-side `counts`/`groups` | **Unimplemented (Proposed)** | `RequirementPanel` remains chat-side default with `"Start implementing →"` shortcut |
| **P2** | Human control & completeness: per-FR global overrides, conflict convergence, project-wide rule deletion; `other` kind matching, triage UI toggle, code-stem recall | **Partially Implemented** | Overrides, conflict convergence, and rule deletion **Implemented**; `other` kind, triage UI toggle, and code-stem recall **Unimplemented** |
| **P3** | Gold set, `recall@30` / `precision` benchmark harness, and recall telemetry | **Unimplemented (Future Work)** | Pending benchmark dataset |

---

## 11. Risks & Trade-Offs

| Risk | Description | Mitigation & Status |
|---|---|---|
| "Fake rule count" illusion | Mixing 7 global rules into `rule_count` makes every FR look heavily matched | Outer `"N rules"` badge counts specific `rule_count` only; modal keeps `Project-wide` in a separate default-collapsed `<details>` labelled `applies to every requirement` |
| Long checklists per FR | 7 global rules + specific rules per FR | `Project-wide` collapses by default inside a dedicated scrollable modal |
| Triage false globals | Scoped rule misclassified as `global` | Still visible inside every FR modal under `Project-wide`; if it conflicts with an FR, `Ignore <rule>` overrides it for that FR alone |
| Reverse lookup semantics | `GET /requirements/rules?rule_id=` | Global rules return a single `fr=null, scope='global'` link while specific rules list linked FRs |

---

## 12. Minimum Viable Change Retrospective

The single highest-leverage fix identified in the 2026-10-20 diagnosis — **rendering the `entry.global` list already returned by `GET /requirements/{fr_id}/rules` alongside `rule.text` and `rationale` when inspecting an FR in `FrPanel.tsx`** — was implemented and eliminated the "empty FR checklist" gap without requiring per-FR edge fan-out.

---

## 13. Implementation Record: Relation Convergence & Nov 2026 UI Evolution

Because a developer's workflow centres on "which rules must I obey for this FR, and where do rules disagree?" rather than adjudicating harmless duplicate phrasing, relation checking converged on rule↔rule and FR↔rule disagreements:

### 13.1 Pass 1: Relation Convergence (Implemented)

| Change | Location | Details |
|---|---|---|
| Stop FR ↔ FR pairing | `requirement_link_service.candidate_pairs` / `analyse_links` | `functional` rows are skipped completely; relations are evaluated cross-kind across `non_functional`, `business_rule`, `constraint`, and `other`. |
| Exclude FRs from unanalysed link counts | `database.count_unanalysed_requirements` | Excludes `functional` from `analysed_at IS NULL` counts so confirmed FRs never appear stuck awaiting link analysis. |
| Add `needs_reconcile` | `requirement_links` column, `PairVerdict.reconcile`, `SYSTEM_PROMPT` | Flags pairs covering the same subject and scope with differing numbers, counts, parameter sets, or mutually exclusive behaviour (e.g., `30 ms` vs `50 ms`, `5` vs `4` parameters), even when labelled `refinement`. |
| Inline conflict warnings in `FrPanel` | `GET /requirements/{id}/rules` (`_rule_conflicts`); `FrPanel.renderConflicts` | Surfaces only unresolved `contradiction` or `needs_reconcile=true` disagreements affecting that FR (plain `duplicate` and plain `refinement` stay hidden); provides `Not a conflict` and `Ignore <rule>`. |
| `Action required` / `Solved` modal in `RequirementPanel` | `RequirementPanel.tsx` (`actionable()`) | In the Nov 2026 UI update, the former Conflicts tab became the two-tab **`Action required` / `Solved` modal**, surfacing unresolved `kind='rule'` links where `relation === "contradiction" \|\| relation === "refinement" \|\| Boolean(needs_reconcile)` (hiding plain `duplicate`, while surfacing contradictions, refinements, and reconcile items) with 3 actions: **`Take down Rule 1`** (`keep_target`), **`Take down Rule 2`** (`keep_source`), and **`Ignore`** (`dismissed`). |

### 13.2 Pass 2: Deterministic Recall Floor, FR↔Rule Disagreements & Rule Controls (Backend Implemented + UI Notes)

| Change | Location | Details |
|---|---|---|
| Deterministic rule↔rule recall floor | `requirement_link_service.forced_pairs` | Pairs rules sharing normalised endpoints (`{id}` / `:id` → `{param}`), differing values for the same metric/unit family, or normalised `feature` names (case/plurality-insensitive), bypassing the `NEIGHBOURS = 6` cap under hard limits `MAX_FORCED_PER_RULE = 6` and `MAX_FORCED_PAIRS = 80`. |
| Two-tier FR ↔ rule conflict check | `sync_fr_rule_conflicts`, `requirement_links(kind='fr_rule', origin='deterministic'\|'model')` | **Deterministic tier** checks all active attached pairs for differing named metric values (`response` / `latency` / `respond` aliased) and single-endpoint parameter counts; **model tier** checks up to 2 lexically closest attached rules per FR (`MAX_FR_RULE_PER_FR = 2`, `MAX_FR_RULE_PAIRS = 120`) on newly matched FRs, edited FRs, or forced full re-checks (`"Compare everything again"`). Stored separately by `origin` so refreshes never overwrite each other, and surfaced exclusively inside `FrPanel` (`"Requirement and rules disagree"`). |
| Project-wide rule deletion API | `DELETE /api/projects/{id}/requirements/rule-library/{rule_id}` | Deletes the rule from `requirements`, cascading across `requirement_rules`, `requirement_rule_overrides`, and `requirement_links`. *(UI note: in the Nov 2026 UI cleanup, `FrPanel` rule cards became read-only without per-card trash buttons, while the backend endpoint and `FrPanel.removeRule` helper remain intact.)* |
| Per-FR global rule override API | `requirement_rule_overrides`, `PATCH /api/projects/{id}/requirements/{fr_id}/rules/overrides/{rule_id}` | Ignores or restores a global rule for a single FR; `GET /requirements/{fr_id}/rules` returns `status="dismissed", overridden=true`. *(UI note: while rule cards themselves are read-only, clicking `Ignore <rule>` on a global rule inside `FrPanel`'s conflict warning card invokes this per-FR override endpoint.)* |

> **Known boundary**: The LLM semantic pass for FR↔rule conflicts inspects at most the 2 lexically closest attached rules per FR (capped at 120 pairs project-wide) rather than running an all-pairs LLM pass across every attached rule; the deterministic pass, by contrast, checks 100% of active attached FR↔rule pairs for named metric values and explicit endpoint parameter counts.
