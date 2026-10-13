import React from "react";
import type { ConceptChunk, Requirement, RequirementDocument, RequirementKind, RequirementList } from "../../types";
import { apiRequest } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { ChevronSvg, DocumentSvg, GearSvg } from "../common/Icons";

const KIND_LABELS: Record<RequirementKind, string> = {
  functional: "Functional",
  non_functional: "Non-functional",
  business_rule: "Business rule",
  constraint: "Constraint",
  other: "Other",
};
const KIND_ORDER: RequirementKind[] = ["functional", "non_functional", "business_rule", "constraint", "other"];
const EMPTY: RequirementList = { requirements: [], documents: [] };

function matches(requirement: Requirement, query: string) {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return [requirement.code, requirement.title, requirement.text, requirement.feature, requirement.priority].some((field) =>
    field.toLowerCase().includes(needle)
  );
}

function plural(count: number, word: string) {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
}

function emptyState(documents: RequirementDocument[], pending: number) {
  if (!documents.length) {
    return ["No specification yet", "Upload a URS or SRS and every requirement in it is listed here with its type and the passage it comes from."];
  }
  if (pending) return ["Files not analysed yet", "Analyse the files to extract their requirements."];
  if (!documents.some((doc) => doc.status === "ready")) return ["Nothing extracted yet", "Retry the failed file from the files view."];
  return ["No requirements found", "The files don't contain requirement statements the expert could extract."];
}

export function RequirementPanel({
  projectId,
  refreshKey = 0,
  onOpenSettings,
}: {
  projectId: number;
  refreshKey?: number;
  onOpenSettings?: () => void;
}) {
  const [data, setData] = React.useState<RequirementList>(EMPTY);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [kind, setKind] = React.useState<RequirementKind | "all">("all");
  const [query, setQuery] = React.useState("");
  const [openId, setOpenId] = React.useState<number | null>(null);
  const [collapsed, setCollapsed] = React.useState<number[]>([]);
  const [shown, setShown] = React.useState<number[]>([]);
  const [passages, setPassages] = React.useState<Record<number, ConceptChunk[] | "loading">>({});
  const [analysing, setAnalysing] = React.useState(false);
  const loadedOnce = React.useRef(false);

  const load = React.useCallback(
    async (quiet: boolean) => {
      if (!projectId) return;
      if (!quiet) setLoading(true);
      try {
        setData(await apiRequest<RequirementList>(`/api/projects/${projectId}/requirements`));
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
    if (!busy) return;
    const timer = setInterval(() => load(true), 2000);
    return () => clearInterval(timer);
  }, [busy, load]);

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

  async function togglePassages(requirement: Requirement) {
    if (shown.includes(requirement.id)) {
      setShown((current) => current.filter((id) => id !== requirement.id));
      return;
    }
    setShown((current) => [...current, requirement.id]);
    if (passages[requirement.id]) return;
    setPassages((current) => ({ ...current, [requirement.id]: "loading" }));
    try {
      const rows = await apiRequest<ConceptChunk[]>(`/api/projects/${projectId}/requirements/${requirement.id}/chunks`);
      setPassages((current) => ({ ...current, [requirement.id]: rows }));
    } catch (err) {
      setPassages((current) => {
        const next = { ...current };
        delete next[requirement.id];
        return next;
      });
      setShown((current) => current.filter((id) => id !== requirement.id));
      setError(err instanceof Error ? err.message : "Couldn't load the passage.");
    }
  }

  const total = data.requirements.length;
  const counts = Object.fromEntries(
    KIND_ORDER.map((entry) => [entry, data.requirements.filter((requirement) => requirement.kind === entry).length])
  ) as Record<RequirementKind, number>;
  const visible = data.requirements.filter((requirement) => (kind === "all" || requirement.kind === kind) && matches(requirement, query));
  const groups = data.documents
    .map((doc) => ({ doc, items: visible.filter((requirement) => requirement.document_id === doc.document_id) }))
    .filter((group) => group.items.length > 0);
  const pending = data.documents.filter((doc) => doc.status === "ready" && doc.count === 0);
  const processing = data.documents.filter((doc) => doc.status === "processing");
  const failed = data.documents.filter((doc) => doc.status === "failed");
  const needsSettings = /settings|api key|llm|ollama/i.test(error);
  const analyseLabel = analysing ? "Starting…" : `Analyse ${plural(pending.length, "file")}`;
  const [emptyTitle, emptyHint] = emptyState(data.documents, pending.length);

  return (
    <section className="project-panel studio-panel req-panel" aria-label="Requirements">
      <PanelHeader title="Requirements">
        <div className="req-tools">
          {total > 0 && (
            <span className="req-count" aria-label={`${total} requirements`}>
              {total}
            </span>
          )}
          {total > 0 && pending.length > 0 && !busy && (
            <button type="button" className="req-analyse" onClick={analyse} disabled={analysing}>
              {analyseLabel}
            </button>
          )}
        </div>
      </PanelHeader>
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
        {processing.length > 0 && (
          <div className="req-progress" role="status">
            <span className="req-progress-dot" aria-hidden="true" />
            Extracting requirements from {processing.length === 1 ? processing[0].filename : plural(processing.length, "file")}…
          </div>
        )}
        {failed.map((doc) => (
          <div className="study-error" role="alert" key={doc.document_id}>
            <strong>{doc.filename}</strong>
            {doc.error_message ?? "Processing failed."} Retry it from the files view.
          </div>
        ))}
        {loading ? (
          <p className="study-summary">Loading requirements…</p>
        ) : total === 0 ? (
          processing.length === 0 && (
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
          )
        ) : (
          <>
            <div className="req-filters" role="tablist" aria-label="Requirement kinds">
              <button type="button" role="tab" aria-selected={kind === "all"} onClick={() => setKind("all")}>
                All <b>{total}</b>
              </button>
              {KIND_ORDER.filter((entry) => counts[entry] > 0).map((entry) => (
                <button type="button" role="tab" key={entry} aria-selected={kind === entry} onClick={() => setKind(entry)}>
                  {KIND_LABELS[entry]} <b>{counts[entry]}</b>
                </button>
              ))}
            </div>
            <input
              className="req-search"
              type="search"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="Filter by code, wording or feature"
              aria-label="Filter requirements"
            />
            {groups.length === 0 && <p className="study-summary">No requirements match.</p>}
            {groups.map(({ doc, items }) => {
              const isCollapsed = collapsed.includes(doc.document_id);
              return (
                <section className="req-group" key={doc.document_id} aria-label={doc.filename}>
                  <button
                    type="button"
                    className="req-group-head"
                    aria-expanded={!isCollapsed}
                    onClick={() =>
                      setCollapsed((current) =>
                        isCollapsed ? current.filter((id) => id !== doc.document_id) : [...current, doc.document_id]
                      )
                    }
                  >
                    <ChevronSvg direction={isCollapsed ? "right" : "down"} />
                    <span className="req-group-name">{doc.filename}</span>
                    <span className="req-group-count">{items.length}</span>
                  </button>
                  {!isCollapsed && (
                    <ul className="req-list">
                      {items.map((requirement) => {
                        const open = openId === requirement.id;
                        const loaded = passages[requirement.id];
                        const showing = shown.includes(requirement.id);
                        return (
                          <li key={requirement.id} className={`req-item ${open ? "open" : ""}`}>
                            <button
                              type="button"
                              className="req-row"
                              aria-expanded={open}
                              onClick={() => setOpenId(open ? null : requirement.id)}
                            >
                              {requirement.code && <code className="req-code">{requirement.code}</code>}
                              <span className="req-title">{requirement.title}</span>
                              <span className={`req-kind ${requirement.kind}`}>{KIND_LABELS[requirement.kind]}</span>
                            </button>
                            {open && (
                              <div className="req-detail">
                                <p className="req-text">{requirement.text}</p>
                                {(requirement.feature || requirement.priority) && (
                                  <div className="req-meta">
                                    {requirement.feature && <span>{requirement.feature}</span>}
                                    {requirement.priority && <span>{requirement.priority} priority</span>}
                                  </div>
                                )}
                                <div className="study-sources">
                                  <button type="button" onClick={() => togglePassages(requirement)}>
                                    {showing ? "Hide passage" : "Show passage"}
                                  </button>
                                  {showing && loaded === "loading" && <p className="study-summary">Loading passage…</p>}
                                  {showing &&
                                    Array.isArray(loaded) &&
                                    loaded.map((chunk) => (
                                      <p className="study-passage" key={chunk.id}>
                                        <small>
                                          {chunk.filename} · chunk #{chunk.chunk_index}
                                        </small>
                                        {chunk.content}
                                      </p>
                                    ))}
                                </div>
                              </div>
                            )}
                          </li>
                        );
                      })}
                    </ul>
                  )}
                </section>
              );
            })}
          </>
        )}
      </div>
    </section>
  );
}
