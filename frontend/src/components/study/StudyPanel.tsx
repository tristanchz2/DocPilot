import React from "react";
import type { ConceptProgress, FlashcardItem, QuizItem, StudyAttemptResult, StudyItem, StudyKind } from "../../types";
import { apiRequest } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { StarSvg } from "../common/Icons";
import { useAskDialog } from "../../hooks/useAskDialog";
import { CountPicker } from "./CountPicker";
import { FlashcardDeck } from "./FlashcardDeck";
import { QuizRunner } from "./QuizRunner";

type View = "all" | "starred" | "mistakes";

const KINDS: { kind: StudyKind; label: string; plural: string }[] = [
  { kind: "flashcard", label: "Flashcards", plural: "flashcards" },
  { kind: "quiz", label: "Quiz", plural: "questions" },
];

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

export function StudyPanel({ projectId, onOpenSettings }: { projectId: number; onOpenSettings?: () => void }) {
  const [kind, setKind] = React.useState<StudyKind>("flashcard");
  const [view, setView] = React.useState<View>("all");
  const [items, setItems] = React.useState<StudyItem[]>([]);
  const [progress, setProgress] = React.useState<ConceptProgress[]>([]);
  const [loading, setLoading] = React.useState(false);
  const [generating, setGenerating] = React.useState(false);
  const [count, setCount] = React.useState(5);
  const [error, setError] = React.useState("");
  const [round, setRound] = React.useState<{ ids: number[] | null; key: number }>({ ids: null, key: 0 });
  const { confirm, dialog } = useAskDialog();

  const loadProgress = React.useCallback(async () => {
    try {
      setProgress(await apiRequest<ConceptProgress[]>(`/api/projects/${projectId}/study/progress`));
    } catch {
      return;
    }
  }, [projectId]);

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

  async function generate() {
    setGenerating(true);
    setError("");
    try {
      const created = await apiRequest<StudyItem[]>(`/api/projects/${projectId}/study/generate`, {
        method: "POST",
        body: JSON.stringify({ kind, count }),
      });
      setItems((current) => [...current, ...created]);
      setView("all");
      setRound((current) => ({ ids: created.map((item) => item.id), key: current.key + 1 }));
      loadProgress();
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
      loadProgress();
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
    loadProgress();
  }

  if (!projectId) {
    return (
      <section className="project-panel studio-panel">
        <PanelHeader title="Study" />
        <div className="studio-output">
          <div className="studio-empty">
            <span>✦</span>
            <strong>Save this project to study it</strong>
            <p>Flashcards and quizzes are generated from the files you upload, and every one links back to its source.</p>
          </div>
        </div>
      </section>
    );
  }

  const active = KINDS.find((entry) => entry.kind === kind) ?? KINDS[0];
  const needsSettings = /settings|api key|llm|ollama/i.test(error);
  const kindItems = items.filter((item) => item.kind === kind);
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

  return (
    <section className="project-panel studio-panel">
      <header className="panel-header">
        <h2>Study</h2>
        <div className="study-tabs" role="tablist" aria-label="Study modes">
          {KINDS.map((entry) => (
            <button type="button" role="tab" key={entry.kind} aria-selected={kind === entry.kind} onClick={() => switchKind(entry.kind)}>
              {entry.label}
            </button>
          ))}
        </div>
      </header>
      <div className="study-panel-body">
        <p className="study-summary">{summarise(progress)}</p>
        <div className="study-toolbar">
          <button
            type="button"
            className={`study-generate ${generating ? "is-busy" : ""}`}
            onClick={generate}
            disabled={generating || !progress.length}
            aria-busy={generating}
          >
            {generating ? "Generating…" : `Generate ${count} ${active.plural}`}
          </button>
          <CountPicker value={count} onChange={setCount} disabled={generating} />
        </div>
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
                ⚙️ Configure LLM in Settings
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
            onGenerate={generate}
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
            onGenerate={generate}
          />
        )}
      </div>
      {dialog}
    </section>
  );
}
