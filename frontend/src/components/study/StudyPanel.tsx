import React from "react";
import type { ConceptProgress, FlashcardItem, QuizItem, StudyAttemptResult, StudyGenerateResult, StudyItem, StudyKind } from "../../types";
import { apiRequest } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { CloseSvg, GearSvg, StarSvg, SparkSvg } from "../common/Icons";
import { useAskDialog } from "../../hooks/useAskDialog";
import { CountPicker } from "./CountPicker";
import { FlashcardDeck } from "./FlashcardDeck";
import { QuizRunner } from "./QuizRunner";

type View = "all" | "starred" | "mistakes";

const KINDS: { kind: StudyKind; label: string; singular: string; plural: string }[] = [
  { kind: "flashcard", label: "Flashcards", singular: "flashcard", plural: "flashcards" },
  { kind: "quiz", label: "Quiz", singular: "question", plural: "questions" },
];

function describeGeneration(result: StudyGenerateResult, entry: (typeof KINDS)[number]) {
  const made = `${result.items.length} ${result.items.length === 1 ? entry.singular : entry.plural} added`;
  if (!result.checked) return `${made}. They couldn't be checked against the source passages this time.`;
  if (result.dropped) {
    return `${made}. ${result.dropped} ${result.dropped === 1 ? "was" : "were"} dropped because the source passages didn't support the answer.`;
  }
  return `${made}, each checked against its source passages.`;
}

const VIEW_LABELS: Record<View, string> = { all: "All", starred: "Starred", mistakes: "Mistakes" };

function summarise(progress: ConceptProgress[]) {
  if (!progress.length) return "Upload a file and wait for it to finish processing to get concepts to study.";
  const practised = progress.filter((concept) => concept.attempts > 0).length;
  const attempts = progress.reduce((sum, concept) => sum + concept.attempts, 0);
  const correct = progress.reduce((sum, concept) => sum + concept.correct, 0);
  const parts = [`${progress.length} concept${progress.length === 1 ? "" : "s"}`, `${practised} practised`];
  if (attempts) parts.push(`${Math.round((correct / attempts) * 100)}% correct`);
  return parts.join(" · ");
}

function summariseConcept(row: ConceptProgress | undefined) {
  if (!row) return "This concept has no passages left to study.";
  const parts = [
    `${row.flashcards} card${row.flashcards === 1 ? "" : "s"}`,
    `${row.quizzes} question${row.quizzes === 1 ? "" : "s"}`,
  ];
  parts.push(row.attempts ? `${Math.round((row.correct / row.attempts) * 100)}% correct` : "not practised yet");
  return parts.join(" · ");
}

export function StudyPanel({
  projectId,
  conceptId,
  embedded = false,
  onOpenSettings,
  onActivity,
}: {
  projectId: number;
  conceptId?: number;
  embedded?: boolean;
  onOpenSettings?: () => void;
  onActivity?: () => void;
}) {
  const [kind, setKind] = React.useState<StudyKind>("flashcard");
  const [view, setView] = React.useState<View>("all");
  const [items, setItems] = React.useState<StudyItem[]>([]);
  const [progress, setProgress] = React.useState<ConceptProgress[]>([]);
  const [loading, setLoading] = React.useState(false);
  const [generating, setGenerating] = React.useState(false);
  const [count, setCount] = React.useState(5);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState<{ text: string; warn: boolean } | null>(null);
  const [round, setRound] = React.useState<{ ids: number[] | null; key: number }>({ ids: null, key: 0 });
  const { confirm, dialog } = useAskDialog();

  const loadProgress = React.useCallback(async () => {
    try {
      setProgress(await apiRequest<ConceptProgress[]>(`/api/projects/${projectId}/study/progress`));
    } catch {
      return;
    }
  }, [projectId]);

  function changed() {
    loadProgress();
    onActivity?.();
  }

  React.useEffect(() => {
    if (!projectId) return;
    let cancelled = false;
    setLoading(true);
    setError("");
    Promise.all([
      apiRequest<StudyItem[]>(`/api/projects/${projectId}/study/items`),
      apiRequest<ConceptProgress[]>(`/api/projects/${projectId}/study/progress`),
    ])
      .then(([loadedItems, loadedProgress]) => {
        if (cancelled) return;
        setItems(loadedItems);
        setProgress(loadedProgress);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load your study material.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  function switchKind(next: StudyKind) {
    setKind(next);
    setError("");
    if (next === "flashcard" && view === "mistakes") setView("all");
  }

  async function generate(conceptIds?: number[]) {
    setGenerating(true);
    setError("");
    setNotice(null);
    const scope = conceptId ? [conceptId] : conceptIds;
    try {
      const result = await apiRequest<StudyGenerateResult>(`/api/projects/${projectId}/study/generate`, {
        method: "POST",
        body: JSON.stringify(scope ? { kind, count, concept_ids: scope } : { kind, count }),
      });
      setItems((current) => [...current, ...result.items]);
      setView("all");
      setRound((current) => ({ ids: result.items.map((item) => item.id), key: current.key + 1 }));
      setNotice({ text: describeGeneration(result, active), warn: !result.checked || result.dropped > 0 });
      changed();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't generate study material.");
    } finally {
      setGenerating(false);
    }
  }

  function reviewAll() {
    setRound((current) => ({ ids: null, key: current.key + 1 }));
  }

  async function remove(item: StudyItem) {
    const confirmed = await confirm({
      kicker: "REMOVE",
      title: `Remove this ${item.kind === "quiz" ? "question" : "card"}?`,
      message: "Its answer history goes with it.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!confirmed) return;
    try {
      await apiRequest<void>(`/api/projects/${projectId}/study/items/${item.id}`, { method: "DELETE" });
      setItems((current) => current.filter((candidate) => candidate.id !== item.id));
      changed();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't remove it.");
    }
  }

  async function setFlags(item: StudyItem, patch: { starred?: boolean; mistake?: boolean }) {
    try {
      const updated = await apiRequest<StudyItem>(`/api/projects/${projectId}/study/items/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify(patch),
      });
      setItems((current) => current.map((candidate) => (candidate.id === updated.id ? updated : candidate)));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't update it.");
    }
  }

  function answered(result: StudyAttemptResult) {
    setItems((current) => current.map((item) => (item.id === result.item.id ? result.item : item)));
    changed();
  }

  if (!projectId) {
    return (
      <section className="project-panel studio-panel">
        <PanelHeader title="Study" />
        <div className="studio-output">
          <div className="studio-empty">
            <span><SparkSvg /></span>
            <strong>Save this project to study it</strong>
            <p>Flashcards and quizzes are generated from the files you upload, and every one links back to its source.</p>
          </div>
        </div>
      </section>
    );
  }

  const active = KINDS.find((entry) => entry.kind === kind) ?? KINDS[0];
  const needsSettings = /settings|api key|llm|ollama/i.test(error);
  const scopedProgress = conceptId ? progress.filter((row) => row.concept_id === conceptId) : progress;
  const kindItems = items.filter((item) => item.kind === kind && (!conceptId || item.concept_id === conceptId));
  const counts: Record<View, number> = {
    all: kindItems.length,
    starred: kindItems.filter((item) => item.starred).length,
    mistakes: kindItems.filter((item) => item.mistake).length,
  };
  const views: View[] = kind === "quiz" ? ["all", "starred", "mistakes"] : ["all", "starred"];
  const viewItems = kindItems.filter((item) => view === "all" || (view === "starred" ? item.starred : item.mistake));
  const batch = view === "all" && round.ids ? viewItems.filter((item) => round.ids?.includes(item.id)) : viewItems;
  const visible = batch.length ? batch : viewItems;
  const onReviewAll = visible.length < viewItems.length ? reviewAll : undefined;
  const weakest = conceptId
    ? []
    : progress
        .filter((row): row is ConceptProgress & { mastery: number } => row.mastery !== null && row.mastery < 0.8)
        .sort((a, b) => a.mastery - b.mastery)
        .slice(0, 3);
  const untested = conceptId ? 0 : progress.filter((row) => row.attempts === 0).length;

  const tabs = (
    <div className="study-tabs" role="tablist" aria-label="Study modes">
      {KINDS.map((entry) => (
        <button type="button" role="tab" key={entry.kind} aria-selected={kind === entry.kind} onClick={() => switchKind(entry.kind)}>
          {entry.label}
        </button>
      ))}
    </div>
  );

  const body = (
    <div className="study-panel-body">
      <p className="study-summary">{conceptId ? summariseConcept(scopedProgress[0]) : summarise(progress)}</p>
      {(weakest.length > 0 || untested > 0) && (
        <div className="study-focus" aria-label="Focus">
          <span>Focus</span>
          {weakest.map((row) => (
            <button
              type="button"
              key={row.concept_id}
              className={row.mastery < 0.5 ? "" : "mid"}
              aria-label={`Practise ${row.name}`}
              title={`Generate ${count} ${active.plural} about ${row.name}`}
              disabled={generating}
              onClick={() => generate([row.concept_id])}
            >
              {row.name}
              <b>{Math.round(row.mastery * 100)}%</b>
            </button>
          ))}
          {untested > 0 && <em>{untested} never practised</em>}
        </div>
      )}
      <div className="study-toolbar">
        <button
          type="button"
          className={`study-generate ${generating ? "is-busy" : ""}`}
          onClick={() => generate()}
          disabled={generating || !scopedProgress.length}
          aria-busy={generating}
        >
          {generating ? "Generating…" : `Generate ${count} ${active.plural}`}
        </button>
        <CountPicker value={count} onChange={setCount} disabled={generating} />
      </div>
      {notice && (
        <div className={`study-notice ${notice.warn ? "warn" : ""}`} role="status">
          {notice.text}
          <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss">
            <CloseSvg />
          </button>
        </div>
      )}
      {kindItems.length > 0 && (
        <div className="study-views" role="tablist" aria-label="Which items to show">
          {views.map((entry) => (
            <button type="button" role="tab" key={entry} aria-selected={view === entry} onClick={() => setView(entry)}>
              {entry === "starred" && <StarSvg filled />}
              {VIEW_LABELS[entry]}
              <b>{counts[entry]}</b>
            </button>
          ))}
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
      {loading ? (
        <p className="study-summary">Loading…</p>
      ) : kind === "flashcard" ? (
        <FlashcardDeck
          key={`flashcard-${view}-${round.key}`}
          projectId={projectId}
          items={visible.filter((item): item is FlashcardItem => item.kind === "flashcard")}
          total={viewItems.length}
          count={count}
          view={view}
          onReviewAll={onReviewAll}
          onAnswered={answered}
          onRemove={remove}
          onError={setError}
          onStar={(item) => setFlags(item, { starred: !item.starred })}
          onGenerate={() => generate()}
        />
      ) : (
        <QuizRunner
          key={`quiz-${view}-${round.key}`}
          projectId={projectId}
          items={visible.filter((item): item is QuizItem => item.kind === "quiz")}
          total={viewItems.length}
          count={count}
          view={view}
          onReviewAll={onReviewAll}
          onAnswered={answered}
          onRemove={remove}
          onError={setError}
          onStar={(item) => setFlags(item, { starred: !item.starred })}
          onMistake={(item, mistake) => setFlags(item, { mistake })}
          onGenerate={() => generate()}
        />
      )}
    </div>
  );

  if (embedded) {
    return (
      <div className="study-embedded">
        <div className="study-embedded-head">
          <h4>Practise this concept</h4>
          {tabs}
        </div>
        {body}
        {dialog}
      </div>
    );
  }

  return (
    <section className="project-panel studio-panel">
      <header className="panel-header">
        <h2>Study</h2>
        {tabs}
      </header>
      {body}
      {dialog}
    </section>
  );
}
