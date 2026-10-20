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
  RequirementRef,
  Resolution,
} from "../../types";
import { apiRequest, downloadFile } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { ChevronSvg, CloseSvg, DocumentSvg, GearSvg, PlusSvg } from "../common/Icons";
import { useAskDialog } from "../../hooks/useAskDialog";
import { notifyRequirementsChanged } from "./requirementsEvents";
import { KIND_LABELS, KIND_ORDER, RELATION_LABELS, RELATION_ORDER, RELATION_VERBS } from "./requirementLabels";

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

type Tab = "list" | "conflicts";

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
  if (!requirement) return "a removed requirement";
  return `${requirement.code ? `${requirement.code} ` : ""}${requirement.title}`;
}

function short(requirement: Requirement | undefined) {
  if (!requirement) return "removed";
  return requirement.code || (requirement.source === "note" ? "the note" : requirement.title.slice(0, 18));
}

function supersederLabel(requirement: Requirement, by: Requirement | undefined) {
  if (by && by.code && by.code === requirement.code) return `${by.code} ${by.title}`;
  return short(by);
}

function decisionText(link: RequirementLink, source: Requirement | undefined, target: Requirement | undefined) {
  switch (link.resolution) {
    case "keep_source":
      return `Kept ${short(source)} · ${short(target)} superseded`;
    case "keep_target":
      return `Kept ${short(target)} · ${short(source)} superseded`;
    case "both":
      return "Both apply in different situations";
    case "dismissed":
      return "Not a real conflict";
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
  const [hoverId, setHoverId] = React.useState<number | null>(null);
  const [related, setRelated] = React.useState<number | null>(null);
  const [similar, setSimilar] = React.useState<Record<number, RequirementRef[] | "loading">>({});
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [tab, setTab] = React.useState<Tab>("list");
  const [kind, setKind] = React.useState<RequirementKind | "all">("all");
  const [query, setQuery] = React.useState("");
  const [openId, setOpenId] = React.useState<number | null>(null);
  const [collapsed, setCollapsed] = React.useState<number[]>([SUPERSEDED_ID]);
  const [shown, setShown] = React.useState<number[]>([]);
  const [passages, setPassages] = React.useState<Record<number, ConceptChunk[] | "loading">>({});
  const [analysing, setAnalysing] = React.useState(false);
  const [scrollTo, setScrollTo] = React.useState<number | null>(null);
  const [composing, setComposing] = React.useState(false);
  const [draft, setDraft] = React.useState(BLANK_NOTE);
  const [saving, setSaving] = React.useState(false);
  const [notice, setNotice] = React.useState<{ text: string; warn: boolean } | null>(null);
  const [noteFor, setNoteFor] = React.useState<{ id: number; text: string } | null>(null);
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
      setRelated(null);
      const groupId = target.status === "superseded" ? SUPERSEDED_ID : target.document_id ?? NOTES_ID;
      setCollapsed((current) => current.filter((entry) => entry !== groupId));
      setOpenId(id);
      setScrollTo(id);
    },
    [data.requirements]
  );

  React.useEffect(() => {
    if (related === null) return;
    let cancelled = false;
    setSimilar((current) => (current[related] ? current : { ...current, [related]: "loading" }));
    apiRequest<RequirementRef[]>(`/api/projects/${projectId}/requirements/${related}/similar`)
      .then((found) => {
        if (!cancelled) setSimilar((current) => ({ ...current, [related]: found }));
      })
      .catch(() => {
        if (!cancelled) setSimilar((current) => ({ ...current, [related]: [] }));
      });
    return () => {
      cancelled = true;
    };
  }, [related, projectId]);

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
      if (openId === requirement.id) setOpenId(null);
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

  async function exportAs(format: "json" | "csv" | "links-csv") {
    setError("");
    try {
      await downloadFile(`/api/projects/${projectId}/requirements/export?format=${format}`, format === "links-csv" ? "relations.csv" : `requirements.${format}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't export the requirements.");
    }
  }

  const byId = React.useMemo(() => new Map(data.requirements.map((requirement) => [requirement.id, requirement])), [data.requirements]);
  React.useEffect(() => {
    setSimilar({});
  }, [links.links]);

  const linksOf = React.useMemo(() => {
    const index = new Map<number, RequirementLink[]>();
    for (const link of links.links) {
      index.set(link.source_id, [...(index.get(link.source_id) ?? []), link]);
      index.set(link.target_id, [...(index.get(link.target_id) ?? []), link]);
    }
    return index;
  }, [links.links]);
  const active = React.useMemo(() => data.requirements.filter((requirement) => requirement.status !== "superseded"), [data.requirements]);
  const superseded = data.requirements.filter((requirement) => requirement.status === "superseded");

  const total = active.length;
  const counts = Object.fromEntries(
    KIND_ORDER.map((entry) => [entry, active.filter((requirement) => requirement.kind === entry).length])
  ) as Record<RequirementKind, number>;
  const shows = (requirement: Requirement) => (kind === "all" || requirement.kind === kind) && matches(requirement, query);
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
    { id: SUPERSEDED_ID, name: "Superseded", deleted: false, items: retired },
  ].filter((group) => group.items.length > 0);
  const pending = data.documents.filter((doc) => doc.status === "ready" && doc.count === 0);
  const processing = data.documents.filter((doc) => doc.status === "processing");
  const failed = data.documents.filter((doc) => doc.status === "failed");
  const openLinks = links.links.filter((link) => !link.resolution);
  const decidedLinks = links.links.filter((link) => link.resolution);
  // Only disagreements reach the developer: a duplicate or a plain refinement is not a
  // decision anyone should be asked to make. A value/parameter mismatch arrives as a
  // refinement too, so `needs_reconcile` is what makes it actionable.
  const conflictLinks = openLinks.filter(actionable);
  const decidedConflicts = decidedLinks.filter(actionable);
  const attentionCount = conflictLinks.length;
  const needsSettings = /settings|api key|llm|ollama/i.test(error || links.error);
  const analyseLabel = analysing ? "Starting…" : `Analyse ${plural(pending.length, "file")}`;
  const [emptyTitle, emptyHint] = emptyState(data.documents, pending.length);

  function relationOf(requirement: Requirement, link: RequirementLink) {
    if (link.relation === "refinement" && link.target_id === requirement.id) return "is refined by";
    return RELATION_VERBS[link.relation];
  }

  function actionable(link: RequirementLink) {
    return link.relation === "contradiction" || Boolean(link.needs_reconcile);
  }

  function chipLabel(requirement: Requirement, other: Requirement) {
    if (!other.code) return short(other);
    const shared = other.code.toLowerCase() === requirement.code.toLowerCase() || data.requirements.filter((entry) => entry.code.toLowerCase() === other.code.toLowerCase()).length > 1;
    return shared ? `${other.code} ${other.title}` : other.code;
  }

  function chipsOf(requirement: Requirement): { link: RequirementLink; other: Requirement }[] {
    return (linksOf.get(requirement.id) ?? [])
      .map((link) => ({ link, other: byId.get(link.source_id === requirement.id ? link.target_id : link.source_id) }))
      .filter((entry): entry is { link: RequirementLink; other: Requirement } => Boolean(entry.other))
      .sort((a, b) => Number(Boolean(a.link.resolution)) - Number(Boolean(b.link.resolution)) || RELATION_ORDER.indexOf(a.link.relation) - RELATION_ORDER.indexOf(b.link.relation));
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
    const open = openId === requirement.id;
    const loaded = passages[requirement.id];
    const showing = shown.includes(requirement.id);
    const own = linksOf.get(requirement.id) ?? [];
    const issues = requirement.wording ?? [];
    const chips = chipsOf(requirement);
    return (
      <li
        key={requirement.id}
        className={`req-item ${open ? "open" : ""} ${requirement.status === "superseded" ? "superseded" : ""} ${hoverId === requirement.id ? "hinted" : ""}`}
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
          {requirement.status === "superseded" && (
            <span className="req-superseded">superseded by {supersederLabel(requirement, byId.get(requirement.superseded_by ?? -1))}</span>
          )}
          <span className={`req-kind ${requirement.kind}`}>{KIND_LABELS[requirement.kind]}</span>
        </button>
        {chips.length > 0 && (
          <div className="req-chips" role="group" aria-label={`Relations of ${label(requirement)}`}>
            {chips.slice(0, 3).map(({ link, other }) => (
              <button
                type="button"
                key={link.id}
                className={`req-chip ${link.relation} ${link.resolution ? "decided" : ""}`}
                title={link.resolution ? decisionText(link, byId.get(link.source_id), byId.get(link.target_id)) : link.explanation}
                onMouseEnter={() => setHoverId(other.id)}
                onMouseLeave={() => setHoverId(null)}
                onFocus={() => setHoverId(other.id)}
                onBlur={() => setHoverId(null)}
                onClick={() => (related !== null ? setRelated(other.id) : jumpTo(other.id))}
              >
                <span className="req-chip-verb">{relationOf(requirement, link)}</span> {chipLabel(requirement, other)}
              </button>
            ))}
            {chips.length > 3 && (
              <button type="button" className="req-chip more" onClick={() => setRelated(requirement.id)}>
                +{chips.length - 3} more
              </button>
            )}
          </div>
        )}
        {open && (
          <div className="req-detail">
            <p className="req-text">{requirement.text}</p>
            {requirement.priority && (
              <div className="req-meta">
                <span>{requirement.priority} priority</span>
              </div>
            )}
            {requirement.status !== "superseded" && related !== requirement.id && (
              <div className="req-impact">
                <span>{own.length ? `Changing this touches ${plural(own.length, "requirement")}.` : "No recorded relations yet."}</span>
                <button type="button" onClick={() => setRelated(requirement.id)}>
                  Show related
                </button>
              </div>
            )}
            {issues.length > 0 && (
              <ul className="req-issues" aria-label="Wording issues">
                {issues.map((issue) => (
                  <li key={issue.rule} className={issue.severity}>
                    <b>{RULE_LABELS[issue.rule] ?? issue.rule}</b> {issue.detail}
                  </li>
                ))}
              </ul>
            )}
            {own.length > 0 && (
              <ul className="req-relations" aria-label="Relations">
                {own.map((link) => {
                  const otherId = link.source_id === requirement.id ? link.target_id : link.source_id;
                  return (
                    <li key={link.id} className={`${link.relation} ${link.resolution ? "decided" : ""}`}>
                      <button type="button" onClick={() => jumpTo(otherId)}>
                        <span className={`req-relation ${link.relation}`}>{relationOf(requirement, link)}</span>{" "}
                        {label(byId.get(otherId))}
                      </button>
                      {link.resolution ? (
                        <span>
                          {decisionText(link, byId.get(link.source_id), byId.get(link.target_id))}
                          {link.resolution_note ? ` · ${link.resolution_note}` : ""}
                        </span>
                      ) : (
                        link.explanation && <span>{link.explanation}</span>
                      )}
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
  }

  const centre = related !== null ? byId.get(related) : undefined;
  const focusView = centre
    ? (() => {
        const ownLinks = linksOf.get(centre.id) ?? [];
        const linkedIds = new Set(ownLinks.map((link) => (link.source_id === centre.id ? link.target_id : link.source_id)));
        const groups = RELATION_ORDER.map((relation) => ({
          relation,
          items: ownLinks
            .filter((link) => link.relation === relation)
            .map((link) => byId.get(link.source_id === centre.id ? link.target_id : link.source_id))
            .filter((entry): entry is Requirement => Boolean(entry)),
        })).filter((group) => group.items.length > 0);
        const suggestions = similar[centre.id];
        const shownIds = new Set([centre.id, ...linkedIds]);
        const similarRows = Array.isArray(suggestions)
          ? suggestions.map((ref) => byId.get(ref.id)).filter((entry): entry is Requirement => Boolean(entry) && !shownIds.has(entry!.id))
          : [];
        return (
          <>
            <nav className="req-crumb" aria-label="Breadcrumb">
              <button type="button" onClick={() => setRelated(null)}>
                All requirements
              </button>
              <span>Related to {label(centre)}</span>
            </nav>
            <ul className="req-list focus">{renderRow(centre)}</ul>
            {groups.length === 0 && (
              <p className="study-summary">No recorded relation touches this requirement. Suggestions below come from wording alone.</p>
            )}
            {groups.map((group) => (
              <section className="req-section" key={group.relation} aria-label={RELATION_LABELS[group.relation]}>
                <h3 className="req-section-title">
                  {RELATION_LABELS[group.relation]} <b>{group.items.length}</b>
                </h3>
                <ul className="req-list">{group.items.map(renderRow)}</ul>
              </section>
            ))}
            <section className="req-section" aria-label="Similar wording">
              <h3 className="req-section-title">
                Similar wording <b>{similarRows.length}</b> <small>suggestions, not checked relations</small>
              </h3>
              {suggestions === "loading" || suggestions === undefined ? (
                <p className="study-summary">Looking for requirements that read like this one…</p>
              ) : similarRows.length ? (
                <ul className="req-list">{similarRows.map(renderRow)}</ul>
              ) : (
                <p className="study-summary">No other requirement reads like this one.</p>
              )}
            </section>
          </>
        );
      })()
    : null;

  const listView = loading ? (
    <p className="study-summary">Loading requirements…</p>
  ) : total === 0 ? (
    processing.length === 0 && emptyBlock
  ) : focusView ? (
    focusView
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
        placeholder="Filter by code, title or wording"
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
      {groups.map(({ id: groupId, name, deleted, items }) => {
        const isCollapsed = collapsed.includes(groupId);
        return (
          <section className={`req-group ${groupId === NOTES_ID ? "notes" : groupId === SUPERSEDED_ID ? "superseded" : ""}`} key={groupId} aria-label={name}>
            <button
              type="button"
              className="req-group-head"
              aria-expanded={!isCollapsed}
              onClick={() => setCollapsed((current) => (isCollapsed ? current.filter((entry) => entry !== groupId) : [...current, groupId]))}
            >
              <ChevronSvg direction="down" />
              <span className="req-group-name">{name}</span>
              {deleted && <span className="req-group-hint">file removed · these came from it</span>}
              {groupId === SUPERSEDED_ID && <span className="req-group-hint">set aside by a decision</span>}
              <span className="req-group-count">{items.length}</span>
            </button>
            {!isCollapsed && (
              <ul className="req-list">
                {items.map(renderRow)}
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

  const conflictsView = (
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
            <strong>{decidedConflicts.length ? "Everything is decided" : "Nothing conflicts"}</strong>
            <p>
              {decidedConflicts.length
                ? "Every disagreement that was found has a decision. Reopen one below if it needs another look."
                : "Only contradictions and genuine mismatches appear here. Duplicates and refinements stay out of the way."}
            </p>
            <button type="button" className="req-check" onClick={() => checkLinks(true)}>
              Compare everything again
            </button>
          </div>
        ) : null
      ) : (
        <>
          {[
            { key: "contradiction", name: "Contradictions", items: conflictLinks.filter((link) => link.relation === "contradiction") },
            { key: "reconcile", name: "Needs reconciliation", items: conflictLinks.filter((link) => link.relation !== "contradiction") },
          ]
            .filter((group) => group.items.length > 0)
            .map((group) => (
              <section className="req-section" key={group.key} aria-label={group.name}>
                <h3 className="req-section-title">
                  {group.name} <b>{group.items.length}</b>
                </h3>
                {group.items.map((link) => {
                  const source = byId.get(link.source_id);
                  const target = byId.get(link.target_id);
                  return (
                    <article className={`req-pair ${link.relation}`} key={link.id}>
                      <button type="button" className="req-ref" onClick={() => jumpTo(link.source_id)} disabled={!source}>
                        <span className="req-ref-title">{label(source)}</span>
                        {source && <small>{source.filename || "note"}</small>}
                      </button>
                      <span className={`req-relation ${link.relation}`}>
                        {link.relation === "contradiction" ? "contradicts" : "needs reconciling"}
                      </span>
                      <button type="button" className="req-ref" onClick={() => jumpTo(link.target_id)} disabled={!target}>
                        <span className="req-ref-title">{label(target)}</span>
                        {target && <small>{target.filename || "note"}</small>}
                      </button>
                      {link.explanation && <p className="req-why">{link.explanation}</p>}
                      {noteForm(link) ?? (
                        <div className="req-decide" role="group" aria-label="Decide">
                          <button type="button" onClick={() => resolve(link, "keep_source", "")}>
                            Keep {short(source)}
                          </button>
                          <button type="button" onClick={() => resolve(link, "keep_target", "")}>
                            Keep {short(target)}
                          </button>
                          <button type="button" onClick={() => resolve(link, "both", "")}>
                            Both apply
                          </button>
                          <button type="button" onClick={() => resolve(link, "dismissed", "")}>
                            Dismiss
                          </button>
                        </div>
                      )}
                    </article>
                  );
                })}
              </section>
            ))}
        </>
      )}
      {decidedConflicts.length > 0 && (
        <section className="req-section" aria-label="Decided">
          <h3 className="req-section-title">
            Decided <b>{decidedConflicts.length}</b>
          </h3>
          {decidedConflicts.map((link) => {
            const source = byId.get(link.source_id);
            const target = byId.get(link.target_id);
            return (
              <article className="req-pair decided" key={link.id}>
                <div className="req-decided-head">
                  <span className={`req-relation ${link.relation}`}>
                    {link.relation === "contradiction" ? "contradicts" : "needs reconciling"}
                  </span>
                  <button type="button" className="req-ref" onClick={() => jumpTo(link.source_id)} disabled={!source}>
                    <span className="req-ref-title">{label(source)}</span>
                  </button>
                  <button type="button" className="req-ref" onClick={() => jumpTo(link.target_id)} disabled={!target}>
                    <span className="req-ref-title">{label(target)}</span>
                  </button>
                </div>
                <p className="req-decision">
                  <b>{decisionText(link, source, target)}</b>
                  {link.resolution_note && <span> — {link.resolution_note}</span>}
                </p>
                {noteForm(link) ?? (
                  <div className="req-decide">
                    <button type="button" onClick={() => setNoteFor({ id: link.id, text: link.resolution_note ?? "" })}>
                      {link.resolution_note ? "Edit note" : "Add note"}
                    </button>
                    <button type="button" onClick={() => resolve(link, "", "")}>
                      Reopen
                    </button>
                  </div>
                )}
              </article>
            );
          })}
        </section>
      )}
      {!links.running && conflictLinks.length > 0 && (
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
            <button type="button" role="tab" aria-selected={tab === "conflicts"} onClick={() => setTab("conflicts")}>
              Conflicts
              {attentionCount > 0 && <span className="req-tab-badge">{attentionCount}</span>}
            </button>
          </div>
          {onOpenFrs && (
            <button
              type="button"
              className="req-impl-link"
              onClick={onOpenFrs}
              title="See what each functional requirement must comply with"
            >
              Implementation rules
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
        {notice && (
          <div className={`study-notice ${notice.warn ? "warn" : ""}`} role="status">
            {notice.text}
            <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss">
              <CloseSvg />
            </button>
          </div>
        )}
        {tab !== "conflicts" && processing.length > 0 && (
          <div className="req-progress" role="status">
            <span className="req-progress-dot" aria-hidden="true" />
            Extracting requirements from {processing.length === 1 ? processing[0].filename : plural(processing.length, "file")}…
          </div>
        )}
        {tab === "list" && total > 0 && pending.length > 0 && !busy && (
          <div className="req-notice" role="status">
            {plural(pending.length, "file")} not analysed yet: {pending.map((doc) => doc.filename).join(", ")}
            <button type="button" onClick={analyse} disabled={analysing}>
              {analyseLabel}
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
        {tab === "list" ? listView : conflictsView}
      </div>
      {dialog}
    </section>
  );
}
