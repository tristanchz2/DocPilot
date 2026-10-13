import React from "react";
import type {
  ConceptChunk,
  Requirement,
  RequirementDocument,
  RequirementKind,
  RequirementLink,
  RequirementLinks,
  RequirementList,
  RequirementNoteResult,
  RequirementRelation,
} from "../../types";
import { apiRequest, downloadFile } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { ChevronSvg, CloseSvg, DocumentSvg, GearSvg, PlusSvg } from "../common/Icons";
import { useAskDialog } from "../../hooks/useAskDialog";
import { KIND_LABELS, KIND_ORDER, RELATION_LABELS, RELATION_ORDER, RELATION_VERBS, UNASSIGNED, featureGaps, summariseFeatures } from "./requirementLayout";

const EMPTY: RequirementList = { requirements: [], documents: [] };
const EMPTY_LINKS: RequirementLinks = { links: [], pending: 0, running: false, error: "" };
const NOTES_ID = -1;
const BLANK_NOTE = { text: "", kind: "functional" as RequirementKind, feature: "" };

type Tab = "list" | "features" | "conflicts";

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

function label(requirement: Requirement | undefined) {
  if (!requirement) return "a removed requirement";
  return `${requirement.code ? `${requirement.code} ` : ""}${requirement.title}`;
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
  focus = null,
  onAsk,
  onOpenSettings,
}: {
  projectId: number;
  refreshKey?: number;
  focus?: { id: number; nonce: number } | null;
  onAsk?: (question: string) => void;
  onOpenSettings?: () => void;
}) {
  const [data, setData] = React.useState<RequirementList>(EMPTY);
  const [links, setLinks] = React.useState<RequirementLinks>(EMPTY_LINKS);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [tab, setTab] = React.useState<Tab>("list");
  const [kind, setKind] = React.useState<RequirementKind | "all">("all");
  const [query, setQuery] = React.useState("");
  const [openId, setOpenId] = React.useState<number | null>(null);
  const [openFeature, setOpenFeature] = React.useState<string | null>(null);
  const [collapsed, setCollapsed] = React.useState<number[]>([]);
  const [shown, setShown] = React.useState<number[]>([]);
  const [passages, setPassages] = React.useState<Record<number, ConceptChunk[] | "loading">>({});
  const [analysing, setAnalysing] = React.useState(false);
  const [scrollTo, setScrollTo] = React.useState<number | null>(null);
  const [composing, setComposing] = React.useState(false);
  const [draft, setDraft] = React.useState(BLANK_NOTE);
  const [saving, setSaving] = React.useState(false);
  const [notice, setNotice] = React.useState<{ text: string; warn: boolean } | null>(null);
  const { confirm, dialog } = useAskDialog();
  const rows = React.useRef(new Map<number, HTMLLIElement>());
  const loadedOnce = React.useRef(false);
  const focused = React.useRef(0);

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

  React.useEffect(() => {
    if (scrollTo === null) return;
    rows.current.get(scrollTo)?.scrollIntoView?.({ block: "center", behavior: "smooth" });
    setScrollTo(null);
  }, [scrollTo, tab]);

  const jumpTo = React.useCallback(
    (id: number) => {
      const target = data.requirements.find((requirement) => requirement.id === id);
      if (!target) return;
      setTab("list");
      setKind("all");
      setQuery("");
      setCollapsed((current) => current.filter((documentId) => documentId !== (target.document_id ?? NOTES_ID)));
      setOpenId(id);
      setScrollTo(id);
    },
    [data.requirements]
  );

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
      if (openId === requirement.id) setOpenId(null);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't remove the note.");
      return false;
    }
  }

  async function exportAs(format: "json" | "csv" | "links-csv") {
    setError("");
    try {
      await downloadFile(`/api/projects/${projectId}/requirements/export?format=${format}`, format === "links-csv" ? "relations.csv" : `requirements.${format}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't export the requirements.");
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
        body: JSON.stringify({ text: draft.text.trim(), kind: draft.kind, feature: draft.feature.trim() }),
      });
      setData((current) => ({ ...current, requirements: [...current.requirements, result.requirement] }));
      setLinks((current) => ({ ...current, links: [...current.links, ...result.links] }));
      setDraft(BLANK_NOTE);
      setComposing(false);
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

  React.useEffect(() => {
    if (!focus || focus.nonce === focused.current || !data.requirements.length) return;
    focused.current = focus.nonce;
    jumpTo(focus.id);
  }, [focus, data.requirements, jumpTo]);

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

  async function togglePassages(requirement: Requirement) {
    if (shown.includes(requirement.id)) {
      setShown((current) => current.filter((id) => id !== requirement.id));
      return;
    }
    setShown((current) => [...current, requirement.id]);
    if (passages[requirement.id]) return;
    setPassages((current) => ({ ...current, [requirement.id]: "loading" }));
    try {
      const chunks = await apiRequest<ConceptChunk[]>(`/api/projects/${projectId}/requirements/${requirement.id}/chunks`);
      setPassages((current) => ({ ...current, [requirement.id]: chunks }));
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

  const byId = React.useMemo(() => new Map(data.requirements.map((requirement) => [requirement.id, requirement])), [data.requirements]);
  const linksOf = React.useMemo(() => {
    const index = new Map<number, RequirementLink[]>();
    for (const link of links.links) {
      index.set(link.source_id, [...(index.get(link.source_id) ?? []), link]);
      index.set(link.target_id, [...(index.get(link.target_id) ?? []), link]);
    }
    return index;
  }, [links.links]);
  const features = React.useMemo(() => summariseFeatures(data.requirements, links.links), [data.requirements, links.links]);

  const total = data.requirements.length;
  const counts = Object.fromEntries(
    KIND_ORDER.map((entry) => [entry, data.requirements.filter((requirement) => requirement.kind === entry).length])
  ) as Record<RequirementKind, number>;
  const visible = data.requirements.filter((requirement) => (kind === "all" || requirement.kind === kind) && matches(requirement, query));
  const notes = visible.filter((requirement) => requirement.source === "note");
  const groups = [
    ...data.documents.map((doc) => ({
      id: doc.document_id,
      name: doc.filename,
      items: visible.filter((requirement) => requirement.document_id === doc.document_id),
    })),
    { id: NOTES_ID, name: "Your notes", items: notes },
  ].filter((group) => group.items.length > 0);
  const pending = data.documents.filter((doc) => doc.status === "ready" && doc.count === 0);
  const processing = data.documents.filter((doc) => doc.status === "processing");
  const failed = data.documents.filter((doc) => doc.status === "failed");
  const contradictions = links.links.filter((link) => link.relation === "contradiction").length;
  const needsSettings = /settings|api key|llm|ollama/i.test(error || links.error);
  const analyseLabel = analysing ? "Starting…" : `Analyse ${plural(pending.length, "file")}`;
  const [emptyTitle, emptyHint] = emptyState(data.documents, pending.length);

  function relationOf(requirement: Requirement, link: RequirementLink) {
    if (link.relation === "refinement" && link.target_id === requirement.id) return "is refined by";
    return RELATION_VERBS[link.relation];
  }

  function worst(requirement: Requirement): RequirementRelation | null {
    const own = linksOf.get(requirement.id) ?? [];
    return RELATION_ORDER.find((relation) => own.some((link) => link.relation === relation)) ?? null;
  }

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

  const listView = loading ? (
    <p className="study-summary">Loading requirements…</p>
  ) : total === 0 ? (
    processing.length === 0 && emptyBlock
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
            <select value={draft.kind} onChange={(event) => setDraft((current) => ({ ...current, kind: event.target.value as RequirementKind }))} aria-label="Kind">
              {KIND_ORDER.map((entry) => (
                <option key={entry} value={entry}>
                  {KIND_LABELS[entry]}
                </option>
              ))}
            </select>
            <input
              value={draft.feature}
              onChange={(event) => setDraft((current) => ({ ...current, feature: event.target.value }))}
              maxLength={80}
              placeholder="Feature (optional)"
              aria-label="Feature"
              list="req-feature-names"
            />
            <datalist id="req-feature-names">
              {features
                .filter((feature) => feature.label !== UNASSIGNED)
                .map((feature) => (
                  <option key={feature.label} value={feature.label} />
                ))}
            </datalist>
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
        <button type="button" className="req-add" onClick={() => setComposing(true)}>
          <PlusSvg /> Add a clarification
        </button>
      )}
      {groups.length === 0 && <p className="study-summary">No requirements match.</p>}
      {groups.map(({ id: groupId, name, items }) => {
        const isCollapsed = collapsed.includes(groupId);
        return (
          <section className={`req-group ${groupId === NOTES_ID ? "notes" : ""}`} key={groupId} aria-label={name}>
            <button
              type="button"
              className="req-group-head"
              aria-expanded={!isCollapsed}
              onClick={() => setCollapsed((current) => (isCollapsed ? current.filter((entry) => entry !== groupId) : [...current, groupId]))}
            >
              <ChevronSvg direction={isCollapsed ? "right" : "down"} />
              <span className="req-group-name">{name}</span>
              <span className="req-group-count">{items.length}</span>
            </button>
            {!isCollapsed && (
              <ul className="req-list">
                {items.map((requirement) => {
                  const open = openId === requirement.id;
                  const loaded = passages[requirement.id];
                  const showing = shown.includes(requirement.id);
                  const flag = worst(requirement);
                  const own = linksOf.get(requirement.id) ?? [];
                  return (
                    <li
                      key={requirement.id}
                      className={`req-item ${open ? "open" : ""}`}
                      ref={(element) => {
                        if (element) rows.current.set(requirement.id, element);
                        else rows.current.delete(requirement.id);
                      }}
                    >
                      <button type="button" className="req-row" aria-expanded={open} onClick={() => setOpenId(open ? null : requirement.id)}>
                        {requirement.code ? (
                          <code className="req-code">{requirement.code}</code>
                        ) : (
                          requirement.source === "note" && <code className="req-code note">note</code>
                        )}
                        <span className="req-title">{requirement.title}</span>
                        {flag && (
                          <span className={`req-flag ${flag}`} title={plural(own.length, "relation")}>
                            {own.length}
                          </span>
                        )}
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
                          {own.length > 0 && (
                            <ul className="req-relations" aria-label="Relations">
                              {own.map((link) => {
                                const otherId = link.source_id === requirement.id ? link.target_id : link.source_id;
                                return (
                                  <li key={link.id} className={link.relation}>
                                    <button type="button" onClick={() => jumpTo(otherId)}>
                                      <span className={`req-relation ${link.relation}`}>{relationOf(requirement, link)}</span>{" "}
                                      {label(byId.get(otherId))}
                                    </button>
                                    {link.explanation && <span>{link.explanation}</span>}
                                  </li>
                                );
                              })}
                            </ul>
                          )}
                          <div className="study-sources">
                            {requirement.source === "note" ? (
                              <button type="button" onClick={() => removeNote(requirement, true)}>
                                Remove note
                              </button>
                            ) : (
                              <button type="button" onClick={() => togglePassages(requirement)}>
                                {showing ? "Hide passage" : "Show passage"}
                              </button>
                            )}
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
      <div className="req-export" aria-label="Export">
        <span>Export</span>
        <button type="button" onClick={() => exportAs("json")}>
          JSON
        </button>
        <button type="button" onClick={() => exportAs("csv")}>
          CSV
        </button>
        <button type="button" onClick={() => exportAs("links-csv")}>
          Relations CSV
        </button>
      </div>
    </>
  );

  const featuresView = loading ? (
    <p className="study-summary">Loading requirements…</p>
  ) : total === 0 ? (
    processing.length === 0 && emptyBlock
  ) : (
    <>
      <p className="study-summary">
        {plural(features.length, "feature")} named in the files. Open one for its complete set of requirements and what it still lacks.
      </p>
      <ul className="req-features" aria-label="Features">
        {features.map((feature) => {
          const open = openFeature === feature.label;
          const gaps = [...featureGaps(feature), ...(feature.conflicts ? [`${feature.conflicts} of its requirements contradict another.`] : [])];
          return (
            <li key={feature.label} className={`req-feature ${open ? "open" : ""} ${feature.conflicts ? "conflicted" : ""}`}>
              <button type="button" className="req-feature-head" aria-expanded={open} onClick={() => setOpenFeature(open ? null : feature.label)}>
                <span className="req-feature-name">{feature.label}</span>
                <span className="req-feature-total">{feature.total}</span>
                <span className="req-feature-counts" aria-label={`${KIND_ORDER.map((entry) => `${feature.counts[entry]} ${KIND_LABELS[entry].toLowerCase()}`).join(", ")}`}>
                  {KIND_ORDER.filter((entry) => entry !== "other" || feature.counts.other > 0).map((entry) => (
                    <i key={entry} className={`${entry} ${feature.counts[entry] ? "" : "gap"}`} title={KIND_LABELS[entry]}>
                      {feature.counts[entry]}
                    </i>
                  ))}
                </span>
                {feature.conflicts > 0 && (
                  <span className="req-flag contradiction" title={plural(feature.conflicts, "contradiction")}>
                    {feature.conflicts}
                  </span>
                )}
              </button>
              {open && (
                <div className="req-feature-body">
                  {gaps.length > 0 && <p className="req-gap">{gaps.join(" ")}</p>}
                  {KIND_ORDER.filter((entry) => feature.counts[entry] > 0).map((entry) => (
                    <div className="req-feature-kind" key={entry}>
                      <span className={`req-kind ${entry}`}>{KIND_LABELS[entry]}</span>
                      <ul>
                        {feature.requirements
                          .filter((requirement) => requirement.kind === entry)
                          .map((requirement) => (
                            <li key={requirement.id}>
                              <button type="button" onClick={() => jumpTo(requirement.id)}>
                                {requirement.code && <code className="req-code">{requirement.code}</code>} {requirement.title}
                              </button>
                            </li>
                          ))}
                      </ul>
                    </div>
                  ))}
                  {onAsk && feature.label !== UNASSIGNED && (
                    <button type="button" className="req-ask" onClick={() => onAsk(`What are the complete requirements for ${feature.label}?`)}>
                      Ask about {feature.label}
                    </button>
                  )}
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );

  const conflictsView = (
    <>
      {links.running ? (
        <div className="req-progress" role="status">
          <span className="req-progress-dot" aria-hidden="true" />
          Comparing each requirement with the ones most like it…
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
          {plural(links.pending, "requirement")} not compared with the others yet.
          <button type="button" onClick={() => checkLinks(false)}>
            Check now
          </button>
        </div>
      ) : null}
      {!loading && links.links.length === 0 && !links.running ? (
        total > 0 && links.pending === 0 && !links.error ? (
          <div className="studio-empty">
            <span>
              <DocumentSvg />
            </span>
            <strong>Nothing conflicts</strong>
            <p>Every requirement was compared with the ones most like it. Duplicates, refinements and contradictions would be listed here.</p>
            <button type="button" className="req-check" onClick={() => checkLinks(true)}>
              Compare everything again
            </button>
          </div>
        ) : null
      ) : (
        RELATION_ORDER.map((relation) => {
          const entries = links.links.filter((link) => link.relation === relation);
          if (!entries.length) return null;
          return (
            <section className="req-section" key={relation} aria-label={RELATION_LABELS[relation]}>
              <h3 className="req-section-title">
                {RELATION_LABELS[relation]} <b>{entries.length}</b>
              </h3>
              {entries.map((link) => {
                const source = byId.get(link.source_id);
                const target = byId.get(link.target_id);
                return (
                  <article className={`req-pair ${relation}`} key={link.id}>
                    <button type="button" className="req-ref" onClick={() => jumpTo(link.source_id)} disabled={!source}>
                      <span className="req-ref-title">{label(source)}</span>
                      {source && <small>{source.filename}</small>}
                    </button>
                    <span className={`req-relation ${relation}`}>{RELATION_VERBS[relation]}</span>
                    <button type="button" className="req-ref" onClick={() => jumpTo(link.target_id)} disabled={!target}>
                      <span className="req-ref-title">{label(target)}</span>
                      {target && <small>{target.filename}</small>}
                    </button>
                    {link.explanation && <p className="req-why">{link.explanation}</p>}
                  </article>
                );
              })}
            </section>
          );
        })
      )}
      {links.links.length > 0 && !links.running && (
        <button type="button" className="req-check" onClick={() => checkLinks(true)}>
          Compare everything again
        </button>
      )}
    </>
  );

  return (
    <section className="project-panel studio-panel req-panel" aria-label="Requirements">
      <PanelHeader title="Requirements">
        <div className="req-head">
          <div className="study-tabs" role="tablist" aria-label="Requirement views">
            <button type="button" role="tab" aria-selected={tab === "list"} onClick={() => setTab("list")}>
              List
            </button>
            <button type="button" role="tab" aria-selected={tab === "features"} onClick={() => setTab("features")}>
              Features
            </button>
            <button type="button" role="tab" aria-selected={tab === "conflicts"} onClick={() => setTab("conflicts")}>
              Conflicts
              {contradictions > 0 && <span className="req-tab-badge">{contradictions}</span>}
            </button>
          </div>
          {tab === "list" && total > 0 && pending.length > 0 && !busy && (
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
        {tab !== "conflicts" && processing.length > 0 && (
          <div className="req-progress" role="status">
            <span className="req-progress-dot" aria-hidden="true" />
            Extracting requirements from {processing.length === 1 ? processing[0].filename : plural(processing.length, "file")}…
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
        {tab === "list" &&
          failed.map((doc) => (
            <div className="study-error" role="alert" key={doc.document_id}>
              <strong>{doc.filename}</strong>
              {doc.error_message ?? "Processing failed."} Retry it from the files view.
            </div>
          ))}
        {tab === "list" ? listView : tab === "features" ? featuresView : conflictsView}
      </div>
      {dialog}
    </section>
  );
}
