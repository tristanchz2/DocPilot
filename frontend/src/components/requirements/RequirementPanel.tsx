import React from "react";
import type {
  ConceptChunk,
  QualityReport,
  Requirement,
  RequirementDocument,
  RequirementKind,
  RequirementLink,
  RequirementLinks,
  RequirementList,
  RequirementNoteResult,
  RequirementRef,
  RequirementRelation,
  Resolution,
  ReviewOutcome,
  ReviewResponse,
  StakeholderQuestion,
} from "../../types";
import { apiRequest, downloadFile } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { ChevronSvg, CloseSvg, DocumentSvg, GearSvg, PlusSvg } from "../common/Icons";
import { useAskDialog } from "../../hooks/useAskDialog";
import { describeChanges, notifyRequirementsChanged, usePendingChanges } from "./usePendingChanges";
import { KIND_LABELS, KIND_ORDER, RELATION_LABELS, RELATION_ORDER, RELATION_VERBS, UNASSIGNED, featureGaps, summariseFeatures } from "./requirementLayout";

const EMPTY: RequirementList = { requirements: [], documents: [] };
const EMPTY_LINKS: RequirementLinks = { links: [], pending: 0, running: false, error: "" };
const NOTES_ID = -1;
const SUPERSEDED_ID = -2;
const BLANK_NOTE = { text: "", kind: "functional" as RequirementKind, feature: "" };
const RULE_LABELS: Record<string, string> = {
  vague: "Vague wording",
  unmeasured: "No measurable target",
  no_obligation: "No obligation",
  weak: "Weak obligation",
  compound: "Compound statement",
  passive: "Passive without actor",
  no_feature: "No feature",
};
const RULE_ORDER = ["vague", "unmeasured", "no_obligation", "weak", "compound", "passive", "no_feature"];

type Tab = "list" | "review" | "features" | "conflicts" | "quality";
const OUTCOME_ORDER: ReviewOutcome[] = ["contradiction", "duplicate", "refinement", "new"];
const OUTCOME_LABELS: Record<ReviewOutcome, string> = { contradiction: "Contradicts the base", duplicate: "Duplicates the base", refinement: "Refines the base", new: "New" };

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
    return ["Start with the base requirement set", "Upload the user requirement document (URS) into the Base zone in Files. Its requirements become version 1; later files are reviewed against it."];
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
  const [quality, setQuality] = React.useState<QualityReport | null>(null);
  const [review, setReview] = React.useState<ReviewResponse | null>(null);
  const [hoverId, setHoverId] = React.useState<number | null>(null);
  const [related, setRelated] = React.useState<number | null>(null);
  const [similar, setSimilar] = React.useState<Record<number, RequirementRef[] | "loading">>({});
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [tab, setTab] = React.useState<Tab>("list");
  const [kind, setKind] = React.useState<RequirementKind | "all">("all");
  const [query, setQuery] = React.useState("");
  const [openId, setOpenId] = React.useState<number | null>(null);
  const [openFeature, setOpenFeature] = React.useState<string | null>(null);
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
  const [questions, setQuestions] = React.useState<Record<string, StakeholderQuestion[] | "loading">>({});
  const { confirm, promptFor, dialog } = useAskDialog();
  const { pending: changes, commit, discard } = usePendingChanges(projectId);
  const [committing, setCommitting] = React.useState(false);
  const rows = React.useRef(new Map<number, HTMLLIElement>());
  const loadedOnce = React.useRef(false);
  const focused = React.useRef(0);

  const load = React.useCallback(
    async (quiet: boolean) => {
      if (!projectId) return;
      if (!quiet) setLoading(true);
      try {
        const [list, found, report, reviewed] = await Promise.all([
          apiRequest<RequirementList>(`/api/projects/${projectId}/requirements`),
          apiRequest<RequirementLinks>(`/api/projects/${projectId}/requirements/links`),
          apiRequest<QualityReport>(`/api/projects/${projectId}/requirements/quality`).catch(() => null),
          apiRequest<ReviewResponse>(`/api/projects/${projectId}/requirements/review`).catch(() => null),
        ]);
        setData(list);
        setLinks(found);
        setQuality(report);
        setReview(reviewed);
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
        body: JSON.stringify({ text: draft.text.trim(), kind: draft.kind, feature: draft.feature.trim() }),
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

  async function askQuestions(feature: string) {
    setQuestions((current) => ({ ...current, [feature]: "loading" }));
    setError("");
    try {
      const result = await apiRequest<{ feature: string; questions: StakeholderQuestion[] }>(`/api/projects/${projectId}/requirements/questions`, {
        method: "POST",
        body: JSON.stringify({ feature: feature === UNASSIGNED ? "" : feature }),
      });
      setQuestions((current) => ({ ...current, [feature]: result.questions }));
    } catch (err) {
      setQuestions((current) => {
        const next = { ...current };
        delete next[feature];
        return next;
      });
      setError(err instanceof Error ? err.message : "Couldn't prepare the questions.");
    }
  }

  async function refreshList() {
    try {
      const [list, reviewed] = await Promise.all([
        apiRequest<RequirementList>(`/api/projects/${projectId}/requirements`),
        apiRequest<ReviewResponse>(`/api/projects/${projectId}/requirements/review`).catch(() => null),
      ]);
      setData(list);
      setReview(reviewed);
    } catch {
      return;
    }
  }

  async function commitChanges() {
    if (!changes || !changes.total || committing) return;
    const number = (changes.base?.number ?? 0) + 1;
    const label = await promptFor({
      kicker: "COMMIT",
      title: `Save ${plural(changes.total, "change")} as version ${number}?`,
      message: `${describeChanges(changes)}. Everything since ${changes.base ? `version ${changes.base.number}` : "the start"} becomes one version.`,
      confirmLabel: "Commit",
      input: { label: "Label (optional)", defaultValue: "" },
    });
    if (label === null) return;
    setCommitting(true);
    setError("");
    try {
      const version = await commit(label.trim());
      setNotice({ text: `Saved as version ${version.number}.`, warn: false });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't commit the changes.");
    } finally {
      setCommitting(false);
    }
  }

  async function undoChanges() {
    if (!changes || !changes.total || committing) return;
    const confirmed = await confirm({
      kicker: "UNDO",
      title: `Undo ${plural(changes.total, "uncommitted change")}?`,
      message: `Decisions and notes go back to ${changes.base ? `version ${changes.base.number}` : "the start"}.${changes.has_file_changes ? " Requirements that came from files stay; remove the file to drop them." : ""}`,
      confirmLabel: "Undo changes",
      danger: true,
    });
    if (!confirmed) return;
    setCommitting(true);
    setError("");
    try {
      const next = await discard();
      await load(true);
      if (next.warnings.length) setNotice({ text: next.warnings.join(" "), warn: true });
      else setNotice({ text: next.total ? `Decisions and notes restored. ${plural(next.total, "file change")} still waiting to be committed.` : "Changes undone.", warn: false });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't undo the changes.");
    } finally {
      setCommitting(false);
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
  const features = React.useMemo(() => summariseFeatures(active, links.links), [active, links.links]);
  const issuesOf = React.useMemo(() => new Map((quality?.items ?? []).map((item) => [item.requirement_id, item.issues])), [quality]);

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
      items: visible.filter((requirement) => requirement.document_id === doc.document_id),
    })),
    { id: NOTES_ID, name: "Your notes", items: notes },
    { id: SUPERSEDED_ID, name: "Superseded", items: retired },
  ].filter((group) => group.items.length > 0);
  const pending = data.documents.filter((doc) => doc.status === "ready" && doc.count === 0);
  const processing = data.documents.filter((doc) => doc.status === "processing");
  const failed = data.documents.filter((doc) => doc.status === "failed");
  const openLinks = links.links.filter((link) => !link.resolution);
  const decidedLinks = links.links.filter((link) => link.resolution);
  const contradictions = openLinks.filter((link) => link.relation === "contradiction").length;
  const needsSettings = /settings|api key|llm|ollama/i.test(error || links.error);
  const analyseLabel = analysing ? "Starting…" : `Analyse ${plural(pending.length, "file")}`;
  const [emptyTitle, emptyHint] = emptyState(data.documents, pending.length);

  function relationOf(requirement: Requirement, link: RequirementLink) {
    if (link.relation === "refinement" && link.target_id === requirement.id) return "is refined by";
    return RELATION_VERBS[link.relation];
  }

  function worst(requirement: Requirement): RequirementRelation | null {
    const own = (linksOf.get(requirement.id) ?? []).filter((link) => !link.resolution);
    return RELATION_ORDER.find((relation) => own.some((link) => link.relation === relation)) ?? null;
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
    const issues = issuesOf.get(requirement.id) ?? [];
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
          {requirement.source === "note" && changes?.pending_note_ids.includes(requirement.id) && <span className="req-uncommitted">uncommitted</span>}
          {issues.length > 0 && (
            <span className={`req-flag quality ${issues.some((issue) => issue.severity === "high") ? "high" : "low"}`} title={plural(issues.length, "wording issue")}>
              {issues.length}
            </span>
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
            {(requirement.feature || requirement.priority) && (
              <div className="req-meta">
                {requirement.feature && <span>{requirement.feature}</span>}
                {requirement.priority && <span>{requirement.priority} priority</span>}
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

  const baseDocs = review?.base ?? [];
  const baseCount = baseDocs.reduce((sum, doc) => sum + doc.count, 0);
  const unreviewed = review ? review.documents.reduce((sum, doc) => sum + doc.total - doc.reviewed, 0) : 0;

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
        const sameFeature = centre.feature
          ? active.filter((entry) => entry.id !== centre.id && !linkedIds.has(entry.id) && entry.feature === centre.feature)
          : [];
        const suggestions = similar[centre.id];
        const shownIds = new Set([centre.id, ...linkedIds, ...sameFeature.map((entry) => entry.id)]);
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
            {groups.length === 0 && sameFeature.length === 0 && (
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
            {sameFeature.length > 0 && (
              <section className="req-section" aria-label="Same feature">
                <h3 className="req-section-title">
                  Same feature · {centre.feature} <b>{sameFeature.length}</b>
                </h3>
                <ul className="req-list">{sameFeature.map(renderRow)}</ul>
              </section>
            )}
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
      {baseDocs.length > 0 && (
        <p className="req-base" data-testid="req-base">
          <b>Base</b> {baseDocs.map((doc) => doc.filename).join(", ")} · {plural(baseCount, "requirement")}
          {review && review.documents.length > 0 && <span> · {plural(review.documents.length, "update")} under review</span>}
        </p>
      )}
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
          <section className={`req-group ${groupId === NOTES_ID ? "notes" : groupId === SUPERSEDED_ID ? "superseded" : ""}`} key={groupId} aria-label={name}>
            <button
              type="button"
              className="req-group-head"
              aria-expanded={!isCollapsed}
              onClick={() => setCollapsed((current) => (isCollapsed ? current.filter((entry) => entry !== groupId) : [...current, groupId]))}
            >
              <ChevronSvg direction="down" />
              <span className="req-group-name">{name}</span>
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
          const asked = questions[feature.label];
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
                              {chipsOf(requirement).length > 0 && (
                                <span className="req-feature-chips">
                                  {chipsOf(requirement)
                                    .slice(0, 2)
                                    .map(({ link, other }) => (
                                      <span key={link.id} className={`req-chip static ${link.relation} ${link.resolution ? "decided" : ""}`} title={link.explanation}>
                                        <span className="req-chip-verb">{relationOf(requirement, link)}</span> {chipLabel(requirement, other)}
                                      </span>
                                    ))}
                                </span>
                              )}
                            </li>
                          ))}
                      </ul>
                    </div>
                  ))}
                  {asked === "loading" ? (
                    <p className="study-summary">Preparing questions…</p>
                  ) : Array.isArray(asked) ? (
                    <div className="req-questions">
                      <h4>Questions to ask</h4>
                      {asked.length === 0 && <p className="study-summary">Nothing seems open for this feature.</p>}
                      <ol>
                        {asked.map((entry) => (
                          <li key={entry.question}>
                            <p>{entry.question}</p>
                            {(entry.about || entry.why) && (
                              <small>
                                {entry.about && <code className="req-code">{entry.about}</code>} {entry.why}
                              </small>
                            )}
                          </li>
                        ))}
                      </ol>
                    </div>
                  ) : null}
                  <div className="req-feature-actions">
                    {!Array.isArray(asked) && asked !== "loading" && (
                      <button type="button" className="req-check" onClick={() => askQuestions(feature.label)}>
                        Questions to ask
                      </button>
                    )}
                    {onAsk && feature.label !== UNASSIGNED && (
                      <button type="button" className="req-ask" onClick={() => onAsk(`What are the complete requirements for ${feature.label}?`)}>
                        Ask about {feature.label}
                      </button>
                    )}
                  </div>
                </div>
              )}
            </li>
          );
        })}
      </ul>
    </>
  );

  const reviewView = loading ? (
    <p className="study-summary">Loading requirements…</p>
  ) : !review || !review.base.length ? (
    <div className="studio-empty">
      <span>
        <DocumentSvg />
      </span>
      <strong>No base set yet</strong>
      <p>Upload the user requirement document into the Base zone in Files, or move an existing file there. Updates are reviewed against it.</p>
    </div>
  ) : !review.documents.length ? (
    <div className="studio-empty">
      <span>
        <DocumentSvg />
      </span>
      <strong>No updates yet</strong>
      <p>Upload addenda, SRS drafts or meeting notes into the Updates zone. Each one is listed here with how its requirements relate to the base.</p>
    </div>
  ) : (
    review.documents.map((doc) => (
      <section className="req-review-doc" key={doc.document_id} aria-label={doc.filename}>
        <header className="req-review-head">
          <strong>{doc.filename}</strong>
          <span>{doc.status === "processing" ? "Processing…" : doc.total === 0 ? "No requirements found" : `${doc.reviewed} of ${doc.total} reviewed`}</span>
        </header>
        {OUTCOME_ORDER.map((outcome) => {
          const items = doc.items.filter((item) => item.outcome === outcome);
          if (!items.length) return null;
          return (
            <section className="req-section" key={outcome} aria-label={`${OUTCOME_LABELS[outcome]} · ${doc.filename}`}>
              <h3 className="req-section-title">
                {OUTCOME_LABELS[outcome]} <b>{items.length}</b>
              </h3>
              {outcome === "new" ? (
                <ul className="req-review-new">
                  {items.map((item) => (
                    <li key={item.requirement.id}>
                      <button type="button" className="req-ref" onClick={() => jumpTo(item.requirement.id)}>
                        <span className="req-ref-title">{label(item.requirement)}</span>
                        <small>accepted</small>
                      </button>
                    </li>
                  ))}
                </ul>
              ) : (
                items.map((item) => (
                  <article className={`req-pair ${outcome} ${item.reviewed ? "decided" : ""}`} key={item.requirement.id}>
                    <button type="button" className="req-ref" onClick={() => jumpTo(item.requirement.id)}>
                      <span className="req-ref-title">{label(item.requirement)}</span>
                      {item.requirement.status === "superseded" && <span className="req-superseded">superseded</span>}
                    </button>
                    <p className="req-text">{item.requirement.text}</p>
                    {item.links.map(({ link, other }) => {
                      const otherIsSource = link.source_id === other.id;
                      const keepOther: Resolution = otherIsSource ? "keep_source" : "keep_target";
                      const keepThis: Resolution = otherIsSource ? "keep_target" : "keep_source";
                      const verb = link.relation === "refinement" && link.target_id === item.requirement.id ? "is refined by" : RELATION_VERBS[link.relation];
                      return (
                        <div className="req-review-link" key={link.id}>
                          <button type="button" className="req-ref" onClick={() => jumpTo(other.id)}>
                            <span className={`req-relation ${link.relation}`}>{verb}</span>
                            <span className="req-ref-title">{other.code ? `${other.code} ${other.title}` : other.title}</span>
                            <small>{other.filename}</small>
                          </button>
                          {link.explanation && <p className="req-why">{link.explanation}</p>}
                          {noteForm(link) ??
                            (link.resolution ? (
                              <p className="req-decision">
                                <b>{decisionText(link, byId.get(link.source_id), byId.get(link.target_id))}</b>
                                {link.resolution_note && <span> — {link.resolution_note}</span>}
                                <button type="button" className="req-reopen" onClick={() => resolve(link, "", "")}>
                                  Reopen
                                </button>
                              </p>
                            ) : (
                              <div className="req-decide" role="group" aria-label="Decide">
                                {link.relation === "refinement" ? (
                                  <>
                                    <button type="button" onClick={() => resolve(link, "both", "")}>
                                      Keep both
                                    </button>
                                    <button type="button" onClick={() => resolve(link, keepThis, "")}>
                                      Replace {other.code || "the base one"}
                                    </button>
                                  </>
                                ) : (
                                  <>
                                    <button type="button" onClick={() => resolve(link, keepOther, "")}>
                                      Keep {other.code || "the base one"}
                                    </button>
                                    <button type="button" onClick={() => resolve(link, keepThis, "")}>
                                      Keep this one
                                    </button>
                                    <button type="button" onClick={() => resolve(link, "both", "")}>
                                      Both apply
                                    </button>
                                    {link.relation === "contradiction" && (
                                      <button type="button" onClick={() => resolve(link, "dismissed", "")}>
                                        Dismiss
                                      </button>
                                    )}
                                  </>
                                )}
                              </div>
                            ))}
                        </div>
                      );
                    })}
                  </article>
                ))
              )}
            </section>
          );
        })}
      </section>
    ))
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
      {!loading && openLinks.length === 0 && !links.running ? (
        total > 0 && links.pending === 0 && !links.error ? (
          <div className="studio-empty">
            <span>
              <DocumentSvg />
            </span>
            <strong>{decidedLinks.length ? "Everything is decided" : "Nothing conflicts"}</strong>
            <p>
              {decidedLinks.length
                ? "Every relation that was found has a decision. Reopen one below if it needs another look."
                : "Every requirement was compared with the ones most like it. Duplicates, refinements and contradictions would be listed here."}
            </p>
            <button type="button" className="req-check" onClick={() => checkLinks(true)}>
              Compare everything again
            </button>
          </div>
        ) : null
      ) : (
        RELATION_ORDER.map((relation) => {
          const entries = openLinks.filter((link) => link.relation === relation);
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
                      {source && <small>{source.filename || "note"}</small>}
                    </button>
                    <span className={`req-relation ${relation}`}>{RELATION_VERBS[relation]}</span>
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
          );
        })
      )}
      {decidedLinks.length > 0 && (
        <section className="req-section" aria-label="Decided">
          <h3 className="req-section-title">
            Decided <b>{decidedLinks.length}</b>
          </h3>
          {decidedLinks.map((link) => {
            const source = byId.get(link.source_id);
            const target = byId.get(link.target_id);
            return (
              <article className="req-pair decided" key={link.id}>
                <div className="req-decided-head">
                  <span className={`req-relation ${link.relation}`}>{RELATION_VERBS[link.relation]}</span>
                  <button type="button" className="req-ref" onClick={() => jumpTo(link.source_id)} disabled={!source}>
                    <span className="req-ref-title">{label(source)}</span>
                  </button>
                  <button type="button" className="req-ref" onClick={() => jumpTo(link.target_id)} disabled={!target}>
                    <span className="req-ref-title">{label(target)}</span>
                  </button>
                  {changes?.pending_link_ids.includes(link.id) && <span className="req-uncommitted">uncommitted</span>}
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
      {!links.running && openLinks.length > 0 && (
        <button type="button" className="req-check" onClick={() => checkLinks(true)}>
          Compare everything again
        </button>
      )}
    </>
  );

  const qualityView = loading ? (
    <p className="study-summary">Loading requirements…</p>
  ) : total === 0 ? (
    processing.length === 0 && emptyBlock
  ) : !quality ? (
    <p className="study-summary">The wording check isn't available right now.</p>
  ) : (
    <>
      <div className="req-score" role="status">
        <b>{quality.score}</b>
        <div>
          <strong>{quality.flagged === 0 ? "Every statement reads as a testable requirement." : `${plural(quality.flagged, "requirement")} need a closer look.`}</strong>
          <span>{quality.checked} checked · rules: vague words, measurable targets, obligation, compound statements, actors, features</span>
        </div>
      </div>
      {quality.flagged === 0 ? (
        <div className="studio-empty">
          <span>
            <DocumentSvg />
          </span>
          <strong>Nothing to tighten</strong>
          <p>No vague words, every non-functional requirement has a target and every statement says who must do what.</p>
        </div>
      ) : (
        RULE_ORDER.filter((rule) => quality.by_rule[rule]).map((rule) => {
          const items = quality.items.filter((item) => item.issues.some((issue) => issue.rule === rule));
          return (
            <section className="req-section" key={rule} aria-label={RULE_LABELS[rule]}>
              <h3 className="req-section-title">
                {RULE_LABELS[rule]} <b>{items.length}</b>
              </h3>
              {items.map((item) => {
                const issue = item.issues.find((entry) => entry.rule === rule)!;
                return (
                  <article className={`req-pair quality ${issue.severity}`} key={item.requirement_id}>
                    <button type="button" className="req-ref" onClick={() => jumpTo(item.requirement_id)}>
                      <span className="req-ref-title">{label(byId.get(item.requirement_id))}</span>
                      {item.feature && <small>{item.feature}</small>}
                    </button>
                    <p className="req-why">{issue.detail}</p>
                  </article>
                );
              })}
            </section>
          );
        })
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
            <button type="button" role="tab" aria-selected={tab === "review"} onClick={() => setTab("review")}>
              Review
              {unreviewed > 0 && <span className="req-tab-badge soft">{unreviewed}</span>}
            </button>
            <button type="button" role="tab" aria-selected={tab === "features"} onClick={() => setTab("features")}>
              Features
            </button>
            <button type="button" role="tab" aria-selected={tab === "conflicts"} onClick={() => setTab("conflicts")}>
              Conflicts
              {contradictions > 0 && <span className="req-tab-badge">{contradictions}</span>}
            </button>
            <button type="button" role="tab" aria-selected={tab === "quality"} onClick={() => setTab("quality")}>
              Quality
              {quality && quality.flagged > 0 && <span className="req-tab-badge soft">{quality.flagged}</span>}
            </button>
          </div>
        </div>
      </PanelHeader>
      <div className="req-body">
        {changes && changes.total > 0 && (
          <div className="req-pending" role="status">
            <span>
              <strong>{plural(changes.total, "uncommitted change")}</strong> · {describeChanges(changes)}
            </span>
            <div className="req-pending-actions">
              <button type="button" onClick={undoChanges} disabled={committing}>
                Undo
              </button>
              <button type="button" className="primary" onClick={commitChanges} disabled={committing}>
                Commit…
              </button>
            </div>
          </div>
        )}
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
        {tab === "list" ? listView : tab === "review" ? reviewView : tab === "features" ? featuresView : tab === "conflicts" ? conflictsView : qualityView}
      </div>
      {dialog}
    </section>
  );
}
