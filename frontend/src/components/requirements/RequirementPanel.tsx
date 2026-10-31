import React from "react";
import type {
  Requirement,
  RequirementDocument,
  RequirementKind,
  RequirementLink,
  RequirementLinks,
  RequirementList,
  RequirementNoteResult,
  Resolution,
} from "../../types";
import { apiRequest } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { ChevronSvg, CloseSvg, DocumentSvg, GearSvg, PlusSvg } from "../common/Icons";
import { useAskDialog } from "../../hooks/useAskDialog";
import { useEscapeKey } from "../../hooks/useEscapeKey";
import { notifyRequirementsChanged } from "./requirementsEvents";
import { KIND_LABELS, KIND_ORDER } from "./requirementLabels";

const EMPTY: RequirementList = { requirements: [], documents: [] };
const EMPTY_LINKS: RequirementLinks = { links: [], pending: 0, running: false, error: "" };
const NOTES_ID = -1;
const SUPERSEDED_ID = -2;
const BLANK_NOTE = { text: "", kind: "functional" as RequirementKind };
const RULE_LABELS: Record<string, string> = {
  vague: "Vague wording",
  unmeasured: "No measurable target",
  no_obligation: "No obligation",
  weak: "Weak obligation",
  compound: "Compound statement",
  passive: "Passive without actor",
};

type Tab = "list" | "actions" | "solved";

function matches(requirement: Requirement, query: string) {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return [requirement.code, requirement.title, requirement.text, requirement.priority].some((field) =>
    field.toLowerCase().includes(needle)
  );
}

function plural(count: number, word: string) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

function label(requirement: Requirement | undefined) {
  if (!requirement) return "a removed rule";
  return `${requirement.code ? `${requirement.code} ` : ""}${requirement.title}`;
}

function short(requirement: Requirement | undefined) {
  if (!requirement) return "removed";
  return requirement.code || (requirement.source === "note" ? "the note" : requirement.title.length > 25 ? `${requirement.title.slice(0, 25)}…` : requirement.title);
}

function getTakenDownInfo(
  requirement: Requirement,
  byId: Map<number, Requirement>,
  linkList: RequirementLink[]
): string {
  const superseder = byId.get(requirement.superseded_by ?? -1);
  const byName = superseder
    ? superseder.code
      ? `${superseder.code} ${superseder.title}`
      : superseder.title
    : "another rule";

  const link = linkList.find(
    (l) =>
      (l.resolution === "keep_source" && l.target_id === requirement.id) ||
      (l.resolution === "keep_target" && l.source_id === requirement.id)
  );

  const relation = link
    ? link.relation === "refinement"
      ? "refinement"
      : link.relation === "contradiction"
      ? "contradiction"
      : link.relation
    : "contradiction";

  return `taken down by ${byName} as ${relation}`;
}

function decisionText(link: RequirementLink, source: Requirement | undefined, target: Requirement | undefined) {
  const reason = link.relation === "refinement" ? "as refinement" : "as contradiction";
  switch (link.resolution) {
    case "keep_source":
      return `Kept ${short(source)} · ${short(target)} taken down ${reason}`;
    case "keep_target":
      return `Kept ${short(target)} · ${short(source)} taken down ${reason}`;
    case "both":
      return "Both apply in different situations";
    case "dismissed":
      return "Warning ignored";
    default:
      return "";
  }
}

function emptyState(documents: RequirementDocument[], pending: number) {
  if (!documents.length) {
    return ["No documents yet", "Add the user requirement document (URS) in Files. Its requirements become version 1; files added later are reviewed against it."];
  }
  if (pending) return ["Files not analysed yet", "Analyse the files to extract their requirements."];
  if (!documents.some((doc) => doc.status === "ready")) return ["Nothing extracted yet", "Retry the failed file from the files view."];
  return ["No requirements found", "The files don't contain requirement statements the expert could extract."];
}

export function RequirementPanel({
  projectId,
  refreshKey = 0,
  focus = null,
  onOpenSettings,
  onOpenFrs,
}: {
  projectId: number;
  refreshKey?: number;
  focus?: { id: number; nonce: number } | null;
  onOpenSettings?: () => void;
  onOpenFrs?: () => void;
}) {
  const [data, setData] = React.useState<RequirementList>(EMPTY);
  const [links, setLinks] = React.useState<RequirementLinks>(EMPTY_LINKS);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [query, setQuery] = React.useState("");
  const [expanded, setExpanded] = React.useState<number[]>([]);
  const [analysing, setAnalysing] = React.useState(false);
  const [composing, setComposing] = React.useState(false);
  const [draft, setDraft] = React.useState(BLANK_NOTE);
  const [saving, setSaving] = React.useState(false);
  const [notice, setNotice] = React.useState<{ text: string; warn: boolean } | null>(null);
  const [noteFor, setNoteFor] = React.useState<{ id: number; text: string } | null>(null);
  const [viewingRule, setViewingRule] = React.useState<Requirement | null>(null);
  const [openActionsModal, setOpenActionsModal] = React.useState(false);
  const [modalTab, setModalTab] = React.useState<"actions" | "solved">("actions");
  const { confirm, dialog } = useAskDialog();
  const loadedOnce = React.useRef(false);
  const focused = React.useRef(0);

  useEscapeKey(() => {
    if (viewingRule) {
      setViewingRule(null);
    } else if (openActionsModal) {
      setOpenActionsModal(false);
    }
  }, Boolean(viewingRule || openActionsModal));

  const load = React.useCallback(
    async (quiet: boolean) => {
      if (!projectId) return;
      if (!quiet) setLoading(true);
      try {
        const [list, found] = await Promise.all([
          apiRequest<RequirementList>(`/api/projects/${projectId}/requirements`),
          apiRequest<RequirementLinks>(`/api/projects/${projectId}/requirements/links`),
        ]);
        setData(list);
        setLinks(found);
      } catch (err) {
        if (!quiet) setError(err instanceof Error ? err.message : "Couldn't load the requirements.");
      } finally {
        if (!quiet) setLoading(false);
      }
    },
    [projectId]
  );

  React.useEffect(() => {
    load(loadedOnce.current);
    loadedOnce.current = true;
  }, [load, refreshKey]);

  const busy = data.documents.some((doc) => doc.status === "processing");
  React.useEffect(() => {
    if (!busy && !links.running) return;
    const timer = setInterval(() => load(true), 2000);
    return () => clearInterval(timer);
  }, [busy, links.running, load]);

  const jumpTo = React.useCallback(
    (id: number) => {
      const target = data.requirements.find((requirement) => requirement.id === id);
      if (!target) return;
      setViewingRule(target);
    },
    [data.requirements]
  );

  React.useEffect(() => {
    if (!focus || focus.nonce === focused.current || !data.requirements.length) return;
    focused.current = focus.nonce;
    jumpTo(focus.id);
  }, [focus, data.requirements, jumpTo]);

  async function removeNote(requirement: Requirement, ask: boolean) {
    if (ask) {
      const confirmed = await confirm({
        kicker: "NOTE",
        title: "Remove this note?",
        message: "Its relations to other requirements go with it.",
        confirmLabel: "Remove",
        danger: true,
      });
      if (!confirmed) return false;
    }
    try {
      await apiRequest<void>(`/api/projects/${projectId}/requirements/notes/${requirement.id}`, { method: "DELETE" });
      setData((current) => ({ ...current, requirements: current.requirements.filter((entry) => entry.id !== requirement.id) }));
      setLinks((current) => ({
        ...current,
        links: current.links.filter((link) => link.source_id !== requirement.id && link.target_id !== requirement.id),
      }));
      if (viewingRule?.id === requirement.id) setViewingRule(null);
      notifyRequirementsChanged();
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't remove the note.");
      return false;
    }
  }

  async function saveNote() {
    if (!draft.text.trim() || saving) return;
    setSaving(true);
    setError("");
    setNotice(null);
    try {
      const result = await apiRequest<RequirementNoteResult>(`/api/projects/${projectId}/requirements/notes`, {
        method: "POST",
        body: JSON.stringify({ text: draft.text.trim(), kind: draft.kind }),
      });
      setData((current) => ({ ...current, requirements: [...current.requirements, result.requirement] }));
      setLinks((current) => ({ ...current, links: [...current.links, ...result.links] }));
      setExpanded((current) => (current.includes(NOTES_ID) ? current : [...current, NOTES_ID]));
      setDraft(BLANK_NOTE);
      setComposing(false);
      notifyRequirementsChanged();
      const contradictions = result.links.filter((link) => link.relation === "contradiction");
      if (contradictions.length) {
        const others = contradictions.map((link) => byId.get(link.source_id === result.requirement.id ? link.target_id : link.source_id));
        const rollBack = await confirm({
          kicker: "CONFLICT",
          title: `This note contradicts ${others.map((other) => label(other)).join(" and ")}`,
          message: contradictions.map((link) => link.explanation).filter(Boolean).join(" "),
          confirmLabel: "Roll back",
          cancelLabel: "Keep note",
          danger: true,
        });
        if (rollBack) {
          if (await removeNote(result.requirement, false)) setNotice({ text: "The note was rolled back.", warn: false });
        } else {
          setNotice({ text: "Note kept. The contradiction is listed under Conflicts.", warn: true });
        }
      } else if (!result.checked) {
        setNotice({ text: `Note saved, but it couldn't be checked against the other requirements: ${result.error}`, warn: true });
      } else {
        setNotice({ text: "Note saved. It doesn't conflict with the other requirements.", warn: false });
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save the note.");
    } finally {
      setSaving(false);
    }
  }

  async function analyse() {
    setAnalysing(true);
    setError("");
    try {
      const documents = await apiRequest<RequirementDocument[]>(`/api/projects/${projectId}/requirements/analyse`, {
        method: "POST",
        body: JSON.stringify({}),
      });
      setData((current) => ({ ...current, documents }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't start the analysis.");
    } finally {
      setAnalysing(false);
    }
  }

  async function checkLinks(force: boolean) {
    setError("");
    try {
      setLinks(
        await apiRequest<RequirementLinks>(`/api/projects/${projectId}/requirements/links/analyse`, {
          method: "POST",
          body: JSON.stringify({ force }),
        })
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't check the relations.");
    }
  }

  async function resolve(link: RequirementLink, resolution: Resolution, note: string) {
    setError("");
    try {
      const updated = await apiRequest<RequirementLink>(`/api/projects/${projectId}/requirements/links/${link.id}`, {
        method: "PATCH",
        body: JSON.stringify({ resolution, note }),
      });
      setLinks((current) => ({ ...current, links: current.links.map((entry) => (entry.id === updated.id ? updated : entry)) }));
      setNoteFor(resolution && !note ? { id: updated.id, text: "" } : null);
      notifyRequirementsChanged();
      refreshList();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't save the decision.");
    }
  }

  async function refreshList() {
    try {
      const list = await apiRequest<RequirementList>(`/api/projects/${projectId}/requirements`);
      setData(list);
    } catch {
      return;
    }
  }


  const byId = React.useMemo(() => new Map(data.requirements.map((requirement) => [requirement.id, requirement])), [data.requirements]);

  const active = React.useMemo(() => data.requirements.filter((requirement) => requirement.status !== "superseded"), [data.requirements]);
  const superseded = data.requirements.filter((requirement) => requirement.status === "superseded");

  const total = active.length;
  const shows = (requirement: Requirement) => matches(requirement, query);
  const visible = active.filter(shows);
  const notes = visible.filter((requirement) => requirement.source === "note");
  const retired = superseded.filter(shows);
  const groups = [
    ...data.documents.map((doc) => ({
      id: doc.document_id,
      name: doc.filename,
      deleted: Boolean(doc.deleted_at),
      items: visible.filter((requirement) => requirement.document_id === doc.document_id),
    })),
    { id: NOTES_ID, name: "Your notes", deleted: false, items: notes },
    { id: SUPERSEDED_ID, name: "Taken down", deleted: false, items: retired },
  ].filter((group) => group.items.length > 0);
  const pending = data.documents.filter((doc) => doc.status === "ready" && doc.count === 0);
  const processing = data.documents.filter((doc) => doc.status === "processing");
  const failed = data.documents.filter((doc) => doc.status === "failed");
  const openLinks = links.links.filter((link) => !link.resolution);
  const decidedLinks = links.links.filter((link) => link.resolution);
  const conflictLinks = openLinks.filter(actionable);
  const decidedConflicts = decidedLinks.filter(actionable);
  const attentionCount = conflictLinks.length;
  const needsSettings = /settings|api key|llm|ollama/i.test(error || links.error);
  const analyseLabel = analysing ? "Starting…" : `Analyse ${plural(pending.length, "file")}`;
  const [emptyTitle, emptyHint] = emptyState(data.documents, pending.length);

  function actionable(link: RequirementLink) {
    return link.relation === "contradiction" || link.relation === "refinement" || Boolean(link.needs_reconcile);
  }

  const noteForm = (link: RequirementLink) =>
    noteFor?.id === link.id ? (
      <form
        className="req-note-form"
        onSubmit={(event) => {
          event.preventDefault();
          const text = noteFor.text.trim();
          if (text === (link.resolution_note ?? "")) {
            setNoteFor(null);
            return;
          }
          resolve(link, link.resolution ?? "", text);
        }}
      >
        <input
          value={noteFor.text}
          onChange={(event) => setNoteFor({ id: link.id, text: event.target.value })}
          maxLength={500}
          placeholder="Why? (optional)"
          aria-label="Decision note"
          autoFocus
        />
        <button type="submit">Save</button>
        <button type="button" className="secondary" onClick={() => setNoteFor(null)}>
          Skip
        </button>
      </form>
    ) : null;

  const emptyBlock = (
    <div className="studio-empty">
      <span>
        <DocumentSvg />
      </span>
      <strong>{emptyTitle}</strong>
      <p>{emptyHint}</p>
      {pending.length > 0 && (
        <button type="button" className="study-generate" onClick={analyse} disabled={analysing}>
          {analyseLabel}
        </button>
      )}
    </div>
  );

  function renderRow(requirement: Requirement) {
    const isSuperseded = requirement.status === "superseded";
    const takenDownNotice = isSuperseded ? getTakenDownInfo(requirement, byId, links.links) : null;
    return (
      <li
        key={requirement.id}
        className={`req-item ${isSuperseded ? "superseded" : ""}`}
      >
        <button
          type="button"
          className="req-row"
          onClick={() => setViewingRule(requirement)}
          aria-haspopup="dialog"
          title="Click to view rule details"
        >
          {requirement.code ? (
            <code className="req-code">{requirement.code}</code>
          ) : (
            requirement.source === "note" && <code className="req-code note">note</code>
          )}
          <span className="req-title">{requirement.title}</span>
          {isSuperseded ? (
            <span className="req-taken-down-tag" title={takenDownNotice || ""}>
              {takenDownNotice}
            </span>
          ) : (
            <span className="req-status-tag active">Active</span>
          )}
          <span className={`req-kind ${requirement.kind}`}>{KIND_LABELS[requirement.kind]}</span>
        </button>
      </li>
    );
  }

  const listView = loading ? (
    <p className="study-summary">Loading requirements…</p>
  ) : total === 0 ? (
    processing.length === 0 && emptyBlock
  ) : (
    <>
      {composing ? (
        <form
          className="req-compose"
          aria-label="New note"
          onSubmit={(event) => {
            event.preventDefault();
            saveNote();
          }}
        >
          <textarea
            value={draft.text}
            onChange={(event) => setDraft((current) => ({ ...current, text: event.target.value }))}
            rows={3}
            maxLength={1200}
            placeholder="State the requirement as it should read, e.g. The system shall…"
            aria-label="Requirement"
            autoFocus
          />
          <div className="req-compose-row">
            <select
              value={draft.kind}
              onChange={(event) => setDraft((current) => ({ ...current, kind: event.target.value as RequirementKind }))}
              aria-label="Kind"
            >
              {KIND_ORDER.map((entry) => (
                <option key={entry} value={entry}>
                  {KIND_LABELS[entry]}
                </option>
              ))}
            </select>
          </div>
          <div className="req-compose-actions">
            <button type="button" className="req-check" onClick={() => setComposing(false)} disabled={saving}>
              Cancel
            </button>
            <button type="submit" className="study-generate" disabled={saving || !draft.text.trim()} aria-busy={saving}>
              {saving ? "Checking…" : "Save note"}
            </button>
          </div>
        </form>
      ) : (
        <div className="req-top-actions">
          <button type="button" className="req-add" onClick={() => setComposing(true)}>
            <PlusSvg /> Add a clarification
          </button>
          <button
            type="button"
            className="req-recheck-btn"
            onClick={() => checkLinks(true)}
            disabled={links.running}
            title="Compare all requirements against each other"
          >
            {links.running ? "Comparing…" : "Compare everything again"}
          </button>
        </div>
      )}
      {groups.length === 0 && <p className="study-summary">No requirements match.</p>}
      {groups.map(({ id: groupId, name, deleted, items }) => {
        const isExpanded = query.trim() ? true : expanded.includes(groupId);
        return (
          <section
            className={`req-group ${groupId === NOTES_ID ? "notes" : groupId === SUPERSEDED_ID ? "superseded" : ""}`}
            key={groupId}
            aria-label={name}
          >
            <button
              type="button"
              className="req-group-head"
              aria-expanded={isExpanded}
              onClick={() =>
                setExpanded((current) =>
                  isExpanded ? current.filter((entry) => entry !== groupId) : [...current, groupId]
                )
              }
            >
              <ChevronSvg direction="down" />
              <span className="req-group-name">{name}</span>
              {deleted && <span className="req-group-hint">file removed · these came from it</span>}
              {groupId === SUPERSEDED_ID && <span className="req-group-hint">taken down by decisions</span>}
              <span className="req-group-count">{items.length}</span>
            </button>
            {isExpanded && <ul className="req-list">{items.map(renderRow)}</ul>}
          </section>
        );
      })}
    </>
  );

  return (
    <section className="project-panel studio-panel req-panel" aria-label="Requirements">
      <PanelHeader title="Requirements">
        {onOpenFrs && (
          <button
            type="button"
            className="req-impl-link"
            onClick={onOpenFrs}
            title="See what each functional requirement must comply with"
          >
            Start implementing &rarr;
          </button>
        )}
      </PanelHeader>
      <div className="req-subhead">
        <input
          className="req-search"
          type="search"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder="Search"
          aria-label="Filter requirements"
        />
        <button
          type="button"
          className="req-impl-link req-subhead-action"
          onClick={() => {
            setModalTab("actions");
            setOpenActionsModal(true);
          }}
          title="Review required actions"
        >
          Action required
          {attentionCount > 0 && <span className="req-tab-badge">{attentionCount}</span>}
        </button>
      </div>
      <div className="req-body">
        {error && (
          <div className="study-error" role="alert">
            {error}
            {needsSettings && onOpenSettings && (
              <button type="button" className="chat-fix-btn" onClick={onOpenSettings}>
                <GearSvg /> Configure LLM in Settings
              </button>
            )}
          </div>
        )}
        {notice && (
          <div className={`study-notice ${notice.warn ? "warn" : ""}`} role="status">
            {notice.text}
            <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss">
              <CloseSvg />
            </button>
          </div>
        )}
        {processing.length > 0 && (
          <div className="req-progress" role="status">
            <span className="req-progress-dot" aria-hidden="true" />
            Extracting requirements from {processing.length === 1 ? processing[0].filename : plural(processing.length, "file")}…
          </div>
        )}
        {total > 0 && pending.length > 0 && !busy && (
          <div className="req-notice" role="status">
            {plural(pending.length, "file")} not analysed yet: {pending.map((doc) => doc.filename).join(", ")}
            <button type="button" onClick={analyse} disabled={analysing}>
              {analyseLabel}
            </button>
          </div>
        )}
        {failed.map((doc) => (
          <div className="study-error" role="alert" key={doc.document_id}>
            <strong>{doc.filename}</strong>
            {doc.error_message ?? "Processing failed."} Retry it from the files view.
          </div>
        ))}
        {listView}
      </div>
      {openActionsModal && (
        <div
          className="dialog-backdrop"
          role="presentation"
          onMouseDown={() => setOpenActionsModal(false)}
        >
          <div
            className="req-actions-modal"
            role="dialog"
            aria-modal="true"
            aria-label={modalTab === "actions" ? "Action required" : "Solved cases"}
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="req-actions-modal-header">
              <div className="req-actions-modal-tabs" role="tablist" aria-label="Action required views">
                <button
                  type="button"
                  role="tab"
                  className={`req-actions-modal-tab ${modalTab === "actions" ? "active" : ""}`}
                  aria-selected={modalTab === "actions"}
                  onClick={() => setModalTab("actions")}
                >
                  Action required
                  {attentionCount > 0 && <span className="req-tab-badge">{attentionCount}</span>}
                </button>
                <button
                  type="button"
                  role="tab"
                  className={`req-actions-modal-tab ${modalTab === "solved" ? "active" : ""}`}
                  aria-selected={modalTab === "solved"}
                  onClick={() => setModalTab("solved")}
                >
                  Solved
                </button>
              </div>
              <button
                type="button"
                className="dialog-close"
                onClick={() => setOpenActionsModal(false)}
                aria-label="Close"
              >
                <CloseSvg />
              </button>
            </div>

            <div className="req-actions-modal-body">
              {modalTab === "actions" ? (
                <>
                  {links.running ? (
                    <div className="req-progress" role="status">
                      <span className="req-progress-dot" aria-hidden="true" />
                      Comparing rules and the requirements they constrain…
                    </div>
                  ) : links.error ? (
                    <div className="study-error" role="alert">
                      Relations couldn't be checked: {links.error}
                      <button type="button" className="req-check" onClick={() => checkLinks(false)}>
                        Try again
                      </button>
                      {needsSettings && onOpenSettings && (
                        <button type="button" className="chat-fix-btn" onClick={onOpenSettings}>
                          <GearSvg /> Configure LLM in Settings
                        </button>
                      )}
                    </div>
                  ) : links.pending > 0 ? (
                    <div className="req-notice" role="status">
                      {plural(links.pending, "rule")} not compared with the others yet.
                      <button type="button" onClick={() => checkLinks(false)}>
                        Check now
                      </button>
                    </div>
                  ) : null}

                  {!loading && conflictLinks.length === 0 && !links.running ? (
                    total > 0 && links.pending === 0 && !links.error ? (
                      <div className="studio-empty">
                        <span>
                          <DocumentSvg />
                        </span>
                        <strong>{decidedConflicts.length ? "All issues resolved" : "No actions required"}</strong>
                        <p>
                          {decidedConflicts.length
                            ? "Every relation that was found has been resolved. You can review or reopen decisions in Solved."
                            : "Contradictions, refinements and genuine mismatches will appear here for you to decide."}
                        </p>
                        <button type="button" className="req-check" onClick={() => checkLinks(true)}>
                          Compare everything again
                        </button>
                      </div>
                    ) : null
                  ) : (
                    <div className="req-compare-list" aria-label="Action required list">
                      {conflictLinks.map((link) => {
                        const source = byId.get(link.source_id);
                        const target = byId.get(link.target_id);
                        const relationText =
                          link.relation === "contradiction"
                            ? "contradicts"
                            : link.relation === "refinement"
                            ? "refines"
                            : "needs reconciling";
                        return (
                          <article className={`req-compare-card ${link.relation}`} key={link.id}>
                            <div className="req-strip-rule">
                              <div className="req-strip-tag-row">
                                <span className="req-rule-tag">Rule 1</span>
                                {source?.filename && (
                                  <small className="req-strip-doc">{source.filename}</small>
                                )}
                              </div>
                              <div className="req-strip-title-row">
                                {source?.code && <code className="req-code">{source.code}</code>}
                                <strong className="req-strip-title">
                                  {source ? source.title : "Removed rule"}
                                </strong>
                              </div>
                              <div className="req-strip-statement">
                                {source ? source.text : "Statement not available."}
                              </div>
                            </div>

                            <div className="req-strip-connector">
                              <span className={`req-relation ${link.relation}`}>
                                {relationText}
                              </span>
                            </div>

                            <div className="req-strip-rule">
                              <div className="req-strip-tag-row">
                                <span className="req-rule-tag">Rule 2</span>
                                {target?.filename && (
                                  <small className="req-strip-doc">{target.filename}</small>
                                )}
                              </div>
                              <div className="req-strip-title-row">
                                {target?.code && <code className="req-code">{target.code}</code>}
                                <strong className="req-strip-title">
                                  {target ? target.title : "Removed rule"}
                                </strong>
                              </div>
                              <div className="req-strip-statement">
                                {target ? target.text : "Statement not available."}
                              </div>
                            </div>

                            {link.explanation && (
                              <div className="req-strip-reason">
                                <strong>Reason: </strong>
                                <span>{link.explanation}</span>
                              </div>
                            )}

                            {noteForm(link) ?? (
                              <div className="req-compare-actions" role="group" aria-label="Decide">
                                <button
                                  type="button"
                                  className="req-btn-take-down"
                                  onClick={() => resolve(link, "keep_target", "")}
                                  title={`Take down ${short(source)}, keep ${short(target)}`}
                                >
                                  Take down Rule 1
                                </button>
                                <button
                                  type="button"
                                  className="req-btn-take-down"
                                  onClick={() => resolve(link, "keep_source", "")}
                                  title={`Take down ${short(target)}, keep ${short(source)}`}
                                >
                                  Take down Rule 2
                                </button>
                                <button
                                  type="button"
                                  className="req-btn-ignore"
                                  onClick={() => resolve(link, "dismissed", "")}
                                  title="Ignore this warning"
                                >
                                  Ignore
                                </button>
                              </div>
                            )}
                          </article>
                        );
                      })}
                    </div>
                  )}
                </>
              ) : (
                <div className="req-solved-list" aria-label="Solved list">
                  {decidedConflicts.length === 0 ? (
                    <div className="studio-empty">
                      <span>
                        <DocumentSvg />
                      </span>
                      <strong>No solved cases yet</strong>
                      <p>When you resolve contradictions or refinements, they will appear here. You can reopen them at any time.</p>
                    </div>
                  ) : (
                    decidedConflicts.map((link) => {
                      const source = byId.get(link.source_id);
                      const target = byId.get(link.target_id);
                      const relationText =
                        link.relation === "contradiction"
                          ? "contradicts"
                          : link.relation === "refinement"
                          ? "refines"
                          : "needs reconciling";
                      return (
                        <article className="req-pair decided" key={link.id}>
                          <div className="req-solved-relation-row">
                            <span className="req-solved-rule">
                              {source?.code && <code className="req-code">{source.code}</code>}
                              <strong>{source ? source.title : "Removed rule"}</strong>
                            </span>
                            <span className={`req-relation ${link.relation}`}>
                              {relationText}
                            </span>
                            <span className="req-solved-rule">
                              {target?.code && <code className="req-code">{target.code}</code>}
                              <strong>{target ? target.title : "Removed rule"}</strong>
                            </span>
                          </div>
                          <p className="req-decision">
                            <b>{decisionText(link, source, target)}</b>
                            {link.resolution_note && <span> — {link.resolution_note}</span>}
                          </p>
                          {noteForm(link) ?? (
                            <div className="req-decide">
                              <button
                                type="button"
                                onClick={() => setNoteFor({ id: link.id, text: link.resolution_note ?? "" })}
                              >
                                {link.resolution_note ? "Edit note" : "Add note"}
                              </button>
                              <button
                                type="button"
                                className="secondary req-reopen-btn"
                                onClick={() => resolve(link, "", "")}
                              >
                                Reopen
                              </button>
                            </div>
                          )}
                        </article>
                      );
                    })
                  )}
                </div>
              )}
            </div>

            <div className="req-actions-modal-footer">
              <button
                type="button"
                className="modal-save-btn"
                onClick={() => setOpenActionsModal(false)}
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
      {viewingRule && (
        <div
          className="dialog-backdrop"
          role="presentation"
          onMouseDown={() => setViewingRule(null)}
        >
          <div
            className="req-rule-dialog"
            role="dialog"
            aria-modal="true"
            aria-labelledby="rule-dialog-title"
            onMouseDown={(event) => event.stopPropagation()}
          >
            <div className="req-rule-dialog-header">
              <div className="req-rule-dialog-title-box">
                {viewingRule.code && <code className="req-code">{viewingRule.code}</code>}
                <h3 id="rule-dialog-title" className="req-rule-dialog-title">
                  {viewingRule.title}
                </h3>
                {viewingRule.status === "superseded" ? (
                  <span className="req-status-tag superseded">Taken down</span>
                ) : (
                  <span className="req-status-tag active">Active</span>
                )}
              </div>
              <button
                type="button"
                className="dialog-close"
                onClick={() => setViewingRule(null)}
                aria-label="Close"
              >
                <CloseSvg />
              </button>
            </div>

            <div className="req-rule-dialog-body">
              {viewingRule.status === "superseded" && (
                <div className="req-rule-dialog-alert" role="status">
                  <strong>Notice:</strong> {getTakenDownInfo(viewingRule, byId, links.links)}
                </div>
              )}

              <div className="req-rule-dialog-section">
                <h4>Requirement Statement</h4>
                <p className="req-rule-dialog-text">{viewingRule.text}</p>
              </div>

              <div className="req-rule-dialog-meta-grid">
                <div>
                  <label>Category</label>
                  <span>{KIND_LABELS[viewingRule.kind] ?? viewingRule.kind}</span>
                </div>
                {viewingRule.priority && (
                  <div>
                    <label>Priority</label>
                    <span>{viewingRule.priority} priority</span>
                  </div>
                )}
                {viewingRule.filename && (
                  <div>
                    <label>Source Document</label>
                    <span>{viewingRule.filename}</span>
                  </div>
                )}
              </div>

              {viewingRule.wording && viewingRule.wording.length > 0 && (
                <div className="req-rule-dialog-section">
                  <h4>Wording Quality Notes</h4>
                  <ul className="req-issues" aria-label="Wording issues">
                    {viewingRule.wording.map((issue) => (
                      <li key={issue.rule} className={issue.severity}>
                        <b>{RULE_LABELS[issue.rule] ?? issue.rule}:</b> {issue.detail}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>

            <div className="req-rule-dialog-footer">
              {viewingRule.source === "note" && (
                <button
                  type="button"
                  className="req-remove-note-btn"
                  onClick={async () => {
                    if (await removeNote(viewingRule, true)) {
                      setViewingRule(null);
                    }
                  }}
                >
                  Delete Note
                </button>
              )}
              <button
                type="button"
                className="modal-save-btn"
                onClick={() => setViewingRule(null)}
              >
                Close
              </button>
            </div>
          </div>
        </div>
      )}
      {dialog}
    </section>
  );
}
