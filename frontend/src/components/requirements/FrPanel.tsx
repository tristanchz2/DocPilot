import React from "react";
import type { Fr, FrList, FrRuleConflict, FrRuleLink, FrRules, RuleRef } from "../../types";
import { apiRequest } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { CheckSvg, CloseSvg, TrashSvg } from "../common/Icons";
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
function plural(count: number, noun: string): string {
  return `${count} ${noun}${count === 1 ? "" : "s"}`;
}

function activeCount(links: FrRuleLink[]): number {
  return links.filter((link) => link.status !== "dismissed").length;
}

export function FrPanel({ projectId, title }: { projectId: number; title: string }) {
  const { confirm, dialog } = useAskDialog();
  const [list, setList] = React.useState<FrList>(EMPTY_LIST);
  const [loading, setLoading] = React.useState(true);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [filter, setFilter] = React.useState<"all" | "draft" | "confirmed">("all");
  const [editing, setEditing] = React.useState<number | null>(null);
  const [editDraft, setEditDraft] = React.useState(EMPTY_DRAFT);
  const [openId, setOpenId] = React.useState<number | null>(null);
  const [rules, setRules] = React.useState<Record<number, FrRules>>({});
  const [ruleErrors, setRuleErrors] = React.useState<Record<number, boolean>>({});
  const [globals, setGlobals] = React.useState<FrRuleLink[]>([]);
  const [scrollTick, setScrollTick] = React.useState(0);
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

  // Expanding adds content below the row. Keep the row in view rather than leaving the
  // rules off the bottom edge of the panel.
  React.useEffect(() => {
    if (openId === null) return;
    const frame = requestAnimationFrame(() => {
      rows.current.get(openId)?.scrollIntoView?.({ block: "nearest", behavior: "smooth" });
    });
    return () => cancelAnimationFrame(frame);
  }, [openId, scrollTick]);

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

  async function loadRules(frId: number) {
    try {
      const payload = await apiRequest<FrRules>(`/api/projects/${projectId}/requirements/${frId}/rules`);
      setRules((current) => ({ ...current, [frId]: payload }));
      setRuleErrors((current) => ({ ...current, [frId]: false }));
      setScrollTick((tick) => tick + 1);
    } catch {
      // the rule panel is best effort; matching may still be running
      setRuleErrors((current) => ({ ...current, [frId]: true }));
    }
  }

  function toggleRules(fr: Fr) {
    if (openId === fr.id) {
      setOpenId(null);
      return;
    }
    setOpenId(fr.id);
    // Always re-read: matching runs in the background and may have changed the list.
    if (fr.confirmed_at) loadRules(fr.id);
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

  const visible = list.frs.filter((fr) =>
    filter === "all" ? true : filter === "draft" ? !fr.confirmed_at : Boolean(fr.confirmed_at)
  );

  function renderRule(link: FrRuleLink, frId?: number) {
    const dismissed = link.status === "dismissed";
    const perFr = link.scope === "global" && frId !== undefined && (link.status === "active" || Boolean(link.overridden));
    const target = link.scope === "global" && !perFr ? "this whole project" : "this requirement";
    const action = dismissed ? `Apply this rule to ${target} again` : `Ignore this rule for ${target}`;
    return (
      <li
        key={link.edge_id}
        className={`fr-rule ${link.strength}${dismissed ? " dismissed" : ""}${link.origin === "user" ? " decided" : ""}`}
      >
        <div className="fr-rule-head">
          <span className="fr-rule-strength">{STRENGTH_LABELS[link.strength] ?? link.strength}</span>
          {link.rule.code && <code className="req-code">{link.rule.code}</code>}
          <span className="fr-rule-title">{link.rule.title}</span>
          {link.scope === "global" && (
            <span className="fr-rule-scope">{link.overridden ? "ignored here" : "project-wide"}</span>
          )}
          <button
            type="button"
            aria-label={action}
            title={action}
            onClick={() => setRuleStatus(link, dismissed ? "active" : "dismissed", frId)}
            disabled={busy}
          >
            {dismissed ? <CheckSvg className="req-chip-icon" /> : <CloseSvg className="req-chip-icon" />}
          </button>
          <button
            type="button"
            className="fr-rule-delete"
            aria-label={`Delete ${ruleName(link.rule)} from the project`}
            title="Delete this rule from the project"
            onClick={() => removeRule(link.rule)}
            disabled={busy}
          >
            <TrashSvg className="req-chip-icon" />
          </button>
        </div>
        {link.rule.text && <p className="fr-rule-text">{link.rule.text}</p>}
        {link.rationale && <p className="fr-rule-why">Why: {link.rationale}</p>}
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

  function renderRuleGroups(entry: FrRules, frId: number) {
    const groups = [
      { key: "global", label: "Project-wide", rules: entry.global },
      ...RULE_KIND_ORDER.map((kind) => ({
        key: kind,
        label: RULE_KIND_LABELS[kind] ?? kind,
        rules: entry.rules.filter((link) => link.rule.kind === kind),
      })),
    ].filter((group) => group.rules.length > 0);
    if (!groups.length) {
      return <p className="study-summary">No rules matched yet.</p>;
    }
    return groups.map((group) => (
      <section className="fr-rule-group" key={group.key}>
        <h4 className="fr-rule-group-head">
          <span>{group.label}</span>
          <b>{activeCount(group.rules)}</b>
          {group.key === "global" && (
            <small>{group.rules.some((link) => link.overridden) ? "shared, with exceptions here" : "applies to every requirement"}</small>
          )}
        </h4>
        <ul className="fr-rule-list">{group.rules.map((link) => renderRule(link, frId))}</ul>
      </section>
    ));
  }

  function ruleSummary(fr: Fr) {
    const shared = fr.global_rule_count ?? 0;
    const total = (fr.rule_count ?? 0) + shared;
    if (!fr.confirmed_at || total === 0) return null;
    const kinds = [
      fr.non_functional_count ? `NFR ${fr.non_functional_count}` : "",
      fr.business_rule_count ? `BR ${fr.business_rule_count}` : "",
      fr.constraint_count ? `API ${fr.constraint_count}` : "",
    ].filter(Boolean);
    return (
      <span
        className="fr-rule-summary"
        title={`${plural(fr.rule_count ?? 0, "requirement-specific rule")} plus ${plural(shared, "project-wide rule")}`}
      >
        <i className="fr-rule-total">{plural(total, "rule")}</i>
        {kinds.map((kind) => (
          <i key={kind} className="fr-rule-chip">{kind}</i>
        ))}
        {shared > 0 && <i className="fr-rule-chip global">+{shared} shared</i>}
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
        <div className="req-filters" role="group" aria-label="Filter functional requirements">
          {(["all", "draft", "confirmed"] as const).map((entry) => (
            <button
              type="button"
              key={entry}
              className={filter === entry ? "active" : ""}
              aria-pressed={filter === entry}
              onClick={() => setFilter(entry)}
            >
              {entry === "all" ? `All (${list.counts.total})` : entry === "draft" ? `Draft (${list.counts.draft})` : `Confirmed (${list.counts.confirmed})`}
            </button>
          ))}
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
              const open = openId === fr.id;
              const entry = rules[fr.id];
              return (
                <li
                  key={fr.id}
                  ref={(element) => {
                    if (element) rows.current.set(fr.id, element);
                    else rows.current.delete(fr.id);
                  }}
                  className={`req-item ${open ? "open" : ""} ${fr.confirmed_at ? "" : "draft"}`}
                >
                  <button type="button" className="req-row" aria-expanded={open} onClick={() => toggleRules(fr)}>
                    {fr.code ? <code className="req-code">{fr.code}</code> : <code className="req-code note">draft</code>}
                    <span className="req-title">{fr.title}</span>
                    {ruleSummary(fr)}
                    <span className={`req-kind ${fr.confirmed_at ? "functional" : "other"}`}>
                      {fr.confirmed_at ? "confirmed" : "draft"}
                    </span>
                  </button>
                  {open && (
                    <div className="req-detail">
                      {editing === fr.id ? (
                        <form
                          className="req-compose"
                          onSubmit={(event) => {
                            event.preventDefault();
                            saveEdit(fr.id);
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
                            <input value={editDraft.code} onChange={(event) => setEditDraft((current) => ({ ...current, code: event.target.value }))} maxLength={40} placeholder="Code" aria-label="Code" />
                            <input value={editDraft.priority} onChange={(event) => setEditDraft((current) => ({ ...current, priority: event.target.value }))} maxLength={20} placeholder="Priority" aria-label="Priority" />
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
                        <p className="req-text">{fr.text}</p>
                      )}
                      {(fr.filename || fr.priority) && (
                        <div className="req-meta">
                          {fr.filename && (
                            <span className={fr.document_removed ? "removed" : undefined}>
                              {fr.document_removed ? `${fr.filename} · file removed` : fr.filename}
                            </span>
                          )}
                          {fr.priority && <span>{fr.priority} priority</span>}
                        </div>
                      )}
                      {fr.confirmed_at && (
                        <>
                          <p className="req-impact">
                            <span>
                              {plural(fr.rule_count ?? 0, "requirement-specific rule")}
                              {fr.global_rule_count > 0 && ` + ${plural(fr.global_rule_count, "project-wide rule")}`}
                            </span>
                          </p>
                          {ruleErrors[fr.id] ? (
                            <p className="study-error" role="alert">
                              Couldn't load this requirement's rules.
                              <button type="button" className="req-check" onClick={() => loadRules(fr.id)}>
                                Try again
                              </button>
                            </p>
                          ) : entry ? (
                            <div className="fr-rules" role="group" aria-label={`Rules for ${fr.title}`}>
                              {renderConflicts(entry, fr)}
                              {renderRuleGroups(entry, fr.id)}
                            </div>
                          ) : (
                            <p className="study-summary">Loading rules…</p>
                          )}
                        </>
                      )}
                      <div className="study-sources">
                        {!fr.confirmed_at && (
                          <button type="button" onClick={() => confirmFrs([fr.id])} disabled={busy}>
                            <CheckSvg /> Confirm
                          </button>
                        )}
                        <button
                          type="button"
                          onClick={() => {
                            setEditing(fr.id);
                            setEditDraft({ code: fr.code, text: fr.text, priority: fr.priority });
                          }}
                        >
                          Edit
                        </button>
                        <button type="button" onClick={() => removeFr(fr.id)} disabled={busy}>
                          <TrashSvg /> Delete
                        </button>
                      </div>
                    </div>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </div>
      {dialog}
    </section>
  );
}
