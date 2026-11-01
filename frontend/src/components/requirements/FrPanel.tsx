import React from "react";
import type { Fr, FrList, FrRuleConflict, FrRuleLink, FrRules, RuleRef } from "../../types";
import { apiRequest } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { CheckSvg, ChevronSvg, CloseSvg, EditSvg, FilterSvg, TrashSvg } from "../common/Icons";
import { useAskDialog } from "../../hooks/useAskDialog";

const EMPTY_LIST: FrList = { frs: [], counts: { total: 0, draft: 0, confirmed: 0 }, pending: 0, running: false, error: "" };
const EMPTY_DRAFT = { code: "", text: "", priority: "" };
const STRENGTH_LABELS: Record<string, string> = { must: "must", should: "should", related: "related" };
const RULE_KIND_ORDER = ["non_functional", "business_rule", "constraint", "other"] as const;
const RULE_KIND_LABELS: Record<string, string> = {
  non_functional: "Non-functional requirements",
  business_rule: "Business rules",
  constraint: "Constraints & API contracts",
  other: "Other rules",
};

type FrFilter = "all" | "completed" | "incomplete" | "draft" | "confirmed";

const FILTER_LABELS: Record<FrFilter, string> = {
  all: "All",
  completed: "Completed",
  incomplete: "Incomplete",
  draft: "Draft",
  confirmed: "Confirmed",
};

const FILTER_OPTIONS: { key: FrFilter; label: string }[] = [
  { key: "all", label: "All" },
  { key: "completed", label: "Completed" },
  { key: "incomplete", label: "Incomplete" },
  { key: "draft", label: "Draft" },
  { key: "confirmed", label: "Confirmed" },
];

function plural(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

function activeCount(links: FrRuleLink[]): number {
  return links.filter((link) => link.status !== "dismissed").length;
}

function isCompleted(fr: Fr): boolean {
  return Boolean(fr.completed || fr.completed_at);
}

export function FrPanel({ projectId, title }: { projectId: number; title: string }) {
  const { confirm, dialog } = useAskDialog();
  const [list, setList] = React.useState<FrList>(EMPTY_LIST);
  const [loading, setLoading] = React.useState(true);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [filter, setFilter] = React.useState<FrFilter>("all");
  const [filterOpen, setFilterOpen] = React.useState(false);
  const filterRef = React.useRef<HTMLDivElement>(null);
  const [editing, setEditing] = React.useState<number | null>(null);
  const [editDraft, setEditDraft] = React.useState(EMPTY_DRAFT);
  const [openId, setOpenId] = React.useState<number | null>(null);
  const [rules, setRules] = React.useState<Record<number, FrRules>>({});
  const [ruleErrors, setRuleErrors] = React.useState<Record<number, boolean>>({});
  const [globals, setGlobals] = React.useState<FrRuleLink[]>([]);
  const rows = React.useRef(new Map<number, HTMLLIElement>());

  const loadGlobals = React.useCallback(async () => {
    if (projectId === 0) return;
    try {
      const payload = await apiRequest<FrRules>(`/api/projects/${projectId}/requirements/rules/global`);
      setGlobals(payload.global);
    } catch {
      // project-wide rules are best effort; matching may still be running
    }
  }, [projectId]);

  const load = React.useCallback(async () => {
    if (projectId === 0) {
      setLoading(false);
      return;
    }
    try {
      const payload = await apiRequest<FrList>(`/api/projects/${projectId}/frs`);
      setList(payload);
      setError("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load functional requirements.");
    } finally {
      setLoading(false);
    }
  }, [projectId]);

  React.useEffect(() => {
    load();
    loadGlobals();
  }, [load, loadGlobals]);

  // Rule matching runs in the background after confirmation, so poll while work is queued.
  React.useEffect(() => {
    if (projectId === 0 || (list.pending === 0 && !list.running)) return;
    const timer = setInterval(() => {
      load();
      loadGlobals();
    }, 2000);
    return () => clearInterval(timer);
  }, [list.pending, list.running, projectId, load, loadGlobals]);

  // Close filter dropdown on outside click
  React.useEffect(() => {
    if (!filterOpen) return;
    const handleOutsideClick = (event: MouseEvent) => {
      if (filterRef.current && !filterRef.current.contains(event.target as Node)) {
        setFilterOpen(false);
      }
    };
    document.addEventListener("mousedown", handleOutsideClick);
    return () => document.removeEventListener("mousedown", handleOutsideClick);
  }, [filterOpen]);

  // Close modal dialog on Escape key
  React.useEffect(() => {
    if (openId === null) return;
    const handleKeyDown = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpenId(null);
        setEditing(null);
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [openId]);

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError("");
    try {
      await action();
      await load();
      if (openId !== null) await loadRules(openId);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to complete the request.");
    } finally {
      setBusy(false);
    }
  }

  function saveEdit(frId: number) {
    run(async () => {
      await apiRequest(`/api/projects/${projectId}/frs/${frId}`, {
        method: "PATCH",
        body: JSON.stringify({ ...editDraft, text: editDraft.text.trim() }),
      });
      setEditing(null);
    });
  }

  function confirmFrs(ids?: number[]) {
    run(async () => {
      await apiRequest(`/api/projects/${projectId}/frs/confirm`, {
        method: "POST",
        body: JSON.stringify({ ids: ids ?? null }),
      });
    });
  }

  function removeFr(frId: number) {
    run(async () => {
      await apiRequest(`/api/projects/${projectId}/frs/${frId}`, { method: "DELETE" });
    });
  }

  async function handleDeleteFr(fr: Fr) {
    const confirmed = await confirm({
      kicker: "FUNCTIONAL REQUIREMENT",
      title: `Delete ${fr.code ? `${fr.code}: ` : ""}${fr.title}?`,
      message: "This will remove this functional requirement from the project. This action cannot be undone.",
      confirmLabel: "Delete requirement",
      danger: true,
    });
    if (!confirmed) return;
    removeFr(fr.id);
    setOpenId(null);
    setEditing(null);
  }

  async function loadRules(frId: number) {
    try {
      const payload = await apiRequest<FrRules>(`/api/projects/${projectId}/requirements/${frId}/rules`);
      setRules((current) => ({ ...current, [frId]: payload }));
      setRuleErrors((current) => ({ ...current, [frId]: false }));
    } catch {
      // the rule panel is best effort; matching may still be running
      setRuleErrors((current) => ({ ...current, [frId]: true }));
    }
  }

  function toggleComplete(fr: Fr) {
    const nextCompleted = !isCompleted(fr);
    setList((current) => ({
      ...current,
      frs: current.frs.map((item) =>
        item.id === fr.id
          ? {
              ...item,
              completed: nextCompleted,
              completed_at: nextCompleted ? new Date().toISOString() : null,
            }
          : item
      ),
    }));
    run(async () => {
      await apiRequest(`/api/projects/${projectId}/frs/${fr.id}`, {
        method: "PATCH",
        body: JSON.stringify({ completed: nextCompleted }),
      });
    });
  }

  function setRuleStatus(link: FrRuleLink, status: "active" | "dismissed", frId?: number) {
    const perFr = link.scope === "global" && frId !== undefined && (link.status === "active" || Boolean(link.overridden));
    run(async () => {
      const path = perFr
        ? `/api/projects/${projectId}/requirements/${frId}/rules/overrides/${link.rule.id}`
        : `/api/projects/${projectId}/requirements/rules/${link.edge_id}`;
      await apiRequest(path, {
        method: "PATCH",
        body: JSON.stringify({ status }),
      });
      // A project-wide rule is a single shared edge unless it is overridden for this FR.
      // Re-read instead of patching one list locally.
      await loadGlobals();
    });
  }

  async function removeRule(rule: RuleRef) {
    const confirmed = await confirm({
      kicker: "RULE",
      title: `Delete ${ruleName(rule)}?`,
      message: "This removes the rule from every requirement in the project. It cannot be undone.",
      confirmLabel: "Delete rule",
      danger: true,
    });
    if (!confirmed) return;
    run(async () => {
      await apiRequest(`/api/projects/${projectId}/requirements/rule-library/${rule.id}`, { method: "DELETE" });
      await loadGlobals();
    });
  }

  function dismissConflict(linkId: number) {
    run(async () => {
      await apiRequest(`/api/projects/${projectId}/requirements/links/${linkId}`, {
        method: "PATCH",
        body: JSON.stringify({ resolution: "dismissed", note: "" }),
      });
    });
  }

  function edgeFor(entry: FrRules, ruleId: number): FrRuleLink | undefined {
    return [...entry.rules, ...entry.global].find((link) => link.rule.id === ruleId && link.status === "active");
  }

  function ruleName(rule: RuleRef): string {
    return rule.code || rule.title;
  }

  const completedCount = list.frs.filter(isCompleted).length;
  const incompleteCount = list.frs.filter((fr) => !isCompleted(fr)).length;
  const filterCounts: Record<FrFilter, number> = {
    all: list.counts.total,
    completed: completedCount,
    incomplete: incompleteCount,
    draft: list.counts.draft,
    confirmed: list.counts.confirmed,
  };

  const visible = list.frs.filter((fr) => {
    if (filter === "completed") return isCompleted(fr);
    if (filter === "incomplete") return !isCompleted(fr);
    if (filter === "draft") return !fr.confirmed_at;
    if (filter === "confirmed") return Boolean(fr.confirmed_at);
    return true;
  });

  const openFr = openId !== null ? list.frs.find((f) => f.id === openId) : null;

  function renderRule(link: FrRuleLink) {
    return (
      <li key={link.edge_id} className="fr-rule-card">
        <div className="fr-rule-head">
          <span className="fr-rule-strength">{STRENGTH_LABELS[link.strength] ?? link.strength}</span>
          {link.rule.code && <code className="req-code">{link.rule.code}</code>}
          <span className="fr-rule-title">{link.rule.title}</span>
          {link.scope === "global" && (
            <span className="fr-rule-scope">project-wide</span>
          )}
        </div>
        {link.rule.text && <p className="fr-rule-text">{link.rule.text}</p>}
        {link.rationale && (
          <div className="fr-rule-reason-box">
            <span className="fr-rule-reason-label">Reason:</span>
            <span className="fr-rule-reason-text">{link.rationale}</span>
          </div>
        )}
      </li>
    );
  }

  function renderConflicts(entry: FrRules, fr: Fr) {
    const conflicts = entry.conflicts ?? [];
    if (!conflicts.length) return null;
    const withRule = conflicts.some((conflict) => conflict.kind === "fr_rule");
    const ignoreTitle = (edge: FrRuleLink) =>
      edge.scope === "global" ? "Ignore this rule for this requirement only" : "Ignore this rule for this requirement";
    return (
      <section className="fr-conflicts" aria-label="Requirement and rules that disagree">
        <h4 className="fr-conflicts-head">
          <span>{withRule ? "Requirement and rules disagree" : "Rules that disagree"}</span>
          <b>{conflicts.length}</b>
        </h4>
        {conflicts.map((conflict: FrRuleConflict) => {
          const sourceEdge = edgeFor(entry, conflict.source.id);
          const targetEdge = edgeFor(entry, conflict.target.id);
          return (
            <article className="fr-conflict" key={conflict.link_id}>
              <div className="fr-conflict-pair">
                <span className="fr-conflict-rule">
                  <code className="req-code">{conflict.source.code || (conflict.kind === "fr_rule" ? "this requirement" : "rule")}</code>
                  {conflict.source.title}
                </span>
                <span className="fr-conflict-vs">vs</span>
                <span className="fr-conflict-rule">
                  <code className="req-code">{conflict.target.code || "rule"}</code>
                  {conflict.target.title}
                </span>
              </div>
              {conflict.explanation && <p className="fr-conflict-why">{conflict.explanation}</p>}
              <div className="fr-conflict-actions">
                <button type="button" onClick={() => dismissConflict(conflict.link_id)} disabled={busy}>
                  Not a conflict
                </button>
                {sourceEdge && (
                  <button
                    type="button"
                    onClick={() => setRuleStatus(sourceEdge, "dismissed", fr.id)}
                    disabled={busy}
                    title={ignoreTitle(sourceEdge)}
                  >
                    Ignore {ruleName(conflict.source)}
                  </button>
                )}
                {targetEdge && (
                  <button
                    type="button"
                    onClick={() => setRuleStatus(targetEdge, "dismissed", fr.id)}
                    disabled={busy}
                    title={ignoreTitle(targetEdge)}
                  >
                    Ignore {ruleName(conflict.target)}
                  </button>
                )}
              </div>
            </article>
          );
        })}
      </section>
    );
  }

  function renderRuleGroups(entry: FrRules) {
    const hasGlobal = entry.global.length > 0;
    const nonGlobalGroups = RULE_KIND_ORDER.map((kind) => ({
      key: kind,
      label: RULE_KIND_LABELS[kind] ?? kind,
      rules: entry.rules.filter((link) => link.rule.kind === kind),
    })).filter((group) => group.rules.length > 0);

    if (!hasGlobal && !nonGlobalGroups.length) {
      return <p className="study-summary">No rules matched yet.</p>;
    }
    return (
      <div className="fr-rule-groups-container">
        {hasGlobal && (
          <section className="fr-rule-group fr-rule-group-collapsible" key="project-wise">
            <details className="fr-global-details">
              <summary className="fr-rule-group-head fr-global-summary">
                <span className="fr-global-summary-left">
                  <span>Project-wide</span>
                  <b>{activeCount(entry.global)}</b>
                  <ChevronSvg direction="down" className="fr-collapse-chevron" />
                </span>
                <small>applies to every requirement</small>
              </summary>
              <ul className="fr-rule-list">{entry.global.map((link) => renderRule(link))}</ul>
            </details>
          </section>
        )}

        {hasGlobal && nonGlobalGroups.length > 0 && <hr className="fr-rules-divider" />}

        {nonGlobalGroups.map((group) => (
          <section className="fr-rule-group" key={group.key}>
            <h4 className="fr-rule-group-head">
              <span>{group.label}</span>
              <b>{activeCount(group.rules)}</b>
            </h4>
            <ul className="fr-rule-list">{group.rules.map((link) => renderRule(link))}</ul>
          </section>
        ))}
      </div>
    );
  }

  function ruleSummary(fr: Fr) {
    const specific = fr.rule_count ?? 0;
    if (!fr.confirmed_at || specific === 0) return null;
    return (
      <span
        className="fr-rule-summary"
        title={plural(specific, "requirement-specific rule")}
      >
        <i className="fr-rule-total">{plural(specific, "rule")}</i>
      </span>
    );
  }

  return (
    <section className="project-panel studio-panel req-panel" aria-label="Functional requirements">
      <PanelHeader title="Functional requirements">
        <div className="req-head">
          <span className="req-group-hint">{title}</span>
        </div>
      </PanelHeader>
      <div className="req-body">
        <div className="fr-filter-bar">
          <div className="fr-filter-dropdown" ref={filterRef}>
            <button
              type="button"
              className="fr-filter-trigger"
              aria-haspopup="menu"
              aria-expanded={filterOpen}
              onClick={() => setFilterOpen((open) => !open)}
              title="Filter functional requirements"
            >
              <FilterSvg className="fr-filter-icon" />
              <span>
                {FILTER_LABELS[filter]} ({filterCounts[filter]})
              </span>
              <ChevronSvg direction={filterOpen ? "up" : "down"} className="fr-filter-chevron" />
            </button>
            {filterOpen && (
              <div className="fr-filter-menu" role="menu">
                {FILTER_OPTIONS.map((opt) => (
                  <button
                    key={opt.key}
                    type="button"
                    role="menuitem"
                    className={`fr-filter-item ${filter === opt.key ? "selected" : ""}`}
                    onClick={() => {
                      setFilter(opt.key);
                      setFilterOpen(false);
                    }}
                  >
                    <span className="fr-filter-item-name">{opt.label}</span>{" "}
                    <span className="fr-filter-item-count">({filterCounts[opt.key]})</span>
                  </button>
                ))}
              </div>
            )}
          </div>
        </div>

        {list.error && <div className="study-error" role="alert">{list.error}</div>}
        {error && <div className="study-error" role="alert">{error}</div>}
        {list.pending > 0 && (
          <div className="req-progress" role="status">
            <span className="req-progress-dot" aria-hidden="true" />
            Matching {plural(list.pending, "requirement")} against the rules…
          </div>
        )}

        {list.counts.draft > 0 && (
          <div className="req-notice" role="status">
            {plural(list.counts.draft, "draft")} waiting for confirmation. Only confirmed requirements are matched and cited.
            <button type="button" onClick={() => confirmFrs()} disabled={busy}>
              Confirm all
            </button>
          </div>
        )}

        <p className="study-summary">
          Functional requirements come from your uploaded documents. Each one arrives here as a draft — confirm it to
          match it against the rules in your documents.
        </p>

        {globals.length > 0 && (
          <details className="req-globals">
            <summary>
              {plural(globals.length, "project-wide rule")} — shown under every requirement and managed here for the
              whole project
            </summary>
            <ul className="fr-rule-list" aria-label="Project-wide rules">
              {globals.map((link) => renderRule(link))}
            </ul>
          </details>
        )}

        {loading ? (
          <p className="study-summary">Loading functional requirements…</p>
        ) : visible.length === 0 ? (
          <p className="study-summary">
            {list.counts.total === 0
              ? "No functional requirements yet. Upload a document — the functional requirements in it arrive here as drafts to confirm."
              : "Nothing matches this filter."}
          </p>
        ) : (
          <ul className="req-list">
            {visible.map((fr) => {
              const completed = isCompleted(fr);
              return (
                <li
                  key={fr.id}
                  ref={(element) => {
                    if (element) rows.current.set(fr.id, element);
                    else rows.current.delete(fr.id);
                  }}
                  className={`req-item fr-item-card ${completed ? "completed-item" : ""} ${fr.confirmed_at ? "" : "draft"}`}
                >
                  <div
                    className="req-row fr-card-row"
                    role="button"
                    tabIndex={0}
                    onClick={() => {
                      setOpenId(fr.id);
                      if (fr.confirmed_at) loadRules(fr.id);
                    }}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") {
                        event.preventDefault();
                        setOpenId(fr.id);
                        if (fr.confirmed_at) loadRules(fr.id);
                      }
                    }}
                  >
                    <button
                      type="button"
                      role="checkbox"
                      aria-checked={completed}
                      className={`fr-complete-check ${completed ? "checked" : ""}`}
                      title={completed ? "Mark as incomplete" : "Mark as completed"}
                      aria-label={completed ? `Mark ${fr.title} as incomplete` : `Mark ${fr.title} as completed`}
                      onClick={(event) => {
                        event.stopPropagation();
                        toggleComplete(fr);
                      }}
                    >
                      {completed && <CheckSvg className="fr-check-icon" />}
                    </button>
                    {fr.code ? <code className="req-code">{fr.code}</code> : <code className="req-code note">draft</code>}
                    <span className={`req-title ${completed ? "completed-title" : ""}`}>{fr.title}</span>
                    {ruleSummary(fr)}
                    <span className={`req-kind ${fr.confirmed_at ? "confirmed" : "not-confirmed"}`}>
                      {fr.confirmed_at ? "confirmed" : "not confirmed"}
                    </span>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {openFr && (
        <div
          className="fr-modal-backdrop"
          onClick={() => {
            setOpenId(null);
            setEditing(null);
          }}
          role="presentation"
        >
          <div
            className="fr-modal"
            role="dialog"
            aria-modal="true"
            aria-labelledby="fr-modal-title"
            onClick={(event) => event.stopPropagation()}
          >
            <div className="fr-modal-header">
              <div className="fr-modal-top-row">
                <div className="fr-modal-tags">
                  {openFr.code ? <code className="req-code">{openFr.code}</code> : <code className="req-code note">draft</code>}
                  <span className={`req-kind ${openFr.confirmed_at ? "confirmed" : "not-confirmed"}`}>
                    {openFr.confirmed_at ? "confirmed" : "not confirmed"}
                  </span>
                  <span className={`fr-complete-pill ${isCompleted(openFr) ? "completed" : "pending"}`}>
                    {isCompleted(openFr) ? "Completed" : "Incomplete"}
                  </span>
                </div>
                <div className="fr-modal-header-actions">
                  <button
                    type="button"
                    className={`fr-modal-complete-btn ${isCompleted(openFr) ? "completed" : ""}`}
                    onClick={() => toggleComplete(openFr)}
                    disabled={busy}
                  >
                    <CheckSvg className="req-chip-icon" />
                    {isCompleted(openFr) ? "Completed" : "Complete"}
                  </button>
                  <button
                    type="button"
                    className="fr-modal-close"
                    aria-label="Close dialog"
                    onClick={() => {
                      setOpenId(null);
                      setEditing(null);
                    }}
                  >
                    <CloseSvg />
                  </button>
                </div>
              </div>
              <h3 id="fr-modal-title" className="fr-modal-title">{openFr.title}</h3>
            </div>

            <div className="fr-modal-body">
              {editing === openFr.id ? (
                <form
                  className="req-compose"
                  onSubmit={(event) => {
                    event.preventDefault();
                    saveEdit(openFr.id);
                  }}
                >
                  <textarea
                    value={editDraft.text}
                    onChange={(event) => setEditDraft((current) => ({ ...current, text: event.target.value }))}
                    rows={3}
                    maxLength={1200}
                    aria-label="Requirement"
                    autoFocus
                  />
                  <div className="req-compose-row">
                    <input
                      value={editDraft.code}
                      onChange={(event) => setEditDraft((current) => ({ ...current, code: event.target.value }))}
                      maxLength={40}
                      placeholder="Code"
                      aria-label="Code"
                    />
                    <input
                      value={editDraft.priority}
                      onChange={(event) => setEditDraft((current) => ({ ...current, priority: event.target.value }))}
                      maxLength={20}
                      placeholder="Priority"
                      aria-label="Priority"
                    />
                  </div>
                  <div className="req-compose-actions">
                    <button type="button" className="req-check" onClick={() => setEditing(null)} disabled={busy}>
                      Cancel
                    </button>
                    <button type="submit" className="study-generate" disabled={busy || !editDraft.text.trim()}>
                      Save
                    </button>
                  </div>
                </form>
              ) : (
                <p className="req-text">{openFr.text}</p>
              )}

              {(openFr.filename || openFr.priority) && (
                <div className="req-meta">
                  {openFr.filename && (
                    <span className={openFr.document_removed ? "removed" : undefined}>
                      {openFr.document_removed ? `${openFr.filename} · file removed` : openFr.filename}
                    </span>
                  )}
                  {openFr.priority && <span>{openFr.priority} priority</span>}
                </div>
              )}

              <div className="fr-modal-actions">
                {editing !== openFr.id && (
                  <button
                    type="button"
                    className="fr-btn fr-btn-edit"
                    onClick={() => {
                      setEditing(openFr.id);
                      setEditDraft({ code: openFr.code, text: openFr.text, priority: openFr.priority });
                    }}
                    disabled={busy}
                  >
                    <EditSvg /> Edit
                  </button>
                )}
                <button
                  type="button"
                  className="fr-btn fr-btn-delete"
                  onClick={() => handleDeleteFr(openFr)}
                  disabled={busy}
                >
                  <TrashSvg /> Delete
                </button>
                {!openFr.confirmed_at && (
                  <button
                    type="button"
                    className="fr-btn fr-btn-confirm"
                    onClick={() => confirmFrs([openFr.id])}
                    disabled={busy}
                  >
                    <CheckSvg /> Confirm
                  </button>
                )}
              </div>

              {openFr.confirmed_at && (
                <div className="fr-modal-rules-section">
                  {ruleErrors[openFr.id] ? (
                    <p className="study-error" role="alert">
                      Couldn't load this requirement's rules.
                      <button type="button" className="req-check" onClick={() => loadRules(openFr.id)}>
                        Try again
                      </button>
                    </p>
                  ) : rules[openFr.id] ? (
                    <div className="fr-rules" role="group" aria-label={`Rules for ${openFr.title}`}>
                      {renderConflicts(rules[openFr.id], openFr)}
                      {renderRuleGroups(rules[openFr.id])}
                    </div>
                  ) : (
                    <p className="study-summary">Loading rules…</p>
                  )}
                </div>
              )}
            </div>
          </div>
        </div>
      )}

      {dialog}
    </section>
  );
}
