import React from "react";
import type { ConceptProgress, FlashcardItem, QuizItem, StudyAttemptResult, StudyGenerateResult, StudyItem, StudyKind } from "../../types";
import { apiRequest } from "../../api/client";
import { PanelHeader } from "../common/PanelHeader";
import { CloseSvg, GearSvg, StarSvg, SparkSvg, ArrowLeftSvg, DocumentSvg, ChevronSvg } from "../common/Icons";
import { useAskDialog } from "../../hooks/useAskDialog";
import { CountPicker } from "./CountPicker";
import { FlashcardDeck } from "./FlashcardDeck";
import { MistakeHistory } from "./MistakeHistory";
import { QuizRunner } from "./QuizRunner";
import { AssessmentPanel } from "./assessment/AssessmentPanel";

type ViewMode = "hub" | "detail" | "assessment" | "mistake-history";

type StudyBatch = {
  id: string;
  created_at: string;
  items: StudyItem[];
};

const KINDS: { kind: StudyKind; label: string; singular: string; plural: string }[] = [
  { kind: "flashcard", label: "Flashcards", singular: "flashcard", plural: "flashcards" },
  { kind: "quiz", label: "Quiz", singular: "question", plural: "questions" },
];

function describeGeneration(result: StudyGenerateResult, entry: (typeof KINDS)[number], requested: number) {
  const made = `${result.items.length} ${result.items.length === 1 ? entry.singular : entry.plural} added`;
  const shortfall = result.items.length < requested
    ? ` Requested ${requested}; ${requested - result.items.length} could not be produced after retrying. Try another concept or add more source material.` : "";
  if (!result.checked) return `${made}. They couldn't be checked against the source passages this time.${shortfall}`;
  if (result.dropped) {
    return `${made}. ${result.dropped} ${result.dropped === 1 ? "was" : "were"} dropped because the source passages didn't support the answer.${shortfall}`;
  }
  return `${made}, each checked against its source passages.${shortfall}`;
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

function formatBatchDate(isoString: string): string {
  try {
    const d = new Date(isoString);
    if (isNaN(d.getTime())) return "Recent";
    const pad = (n: number) => n.toString().padStart(2, "0");
    const year = d.getFullYear();
    const month = pad(d.getMonth() + 1);
    const day = pad(d.getDate());
    const hours = pad(d.getHours());
    const mins = pad(d.getMinutes());
    return `${year}-${month}-${day} ${hours}:${mins}`;
  } catch {
    return "Recent";
  }
}

function groupBatches(itemList: StudyItem[]): StudyBatch[] {
  const sorted = [...itemList].sort((a, b) => new Date(b.created_at).getTime() - new Date(a.created_at).getTime());
  const batches: StudyBatch[] = [];
  for (const item of sorted) {
    const itemTime = new Date(item.created_at).getTime();
    const current = batches[batches.length - 1];
    if (current) {
      const batchTime = new Date(current.created_at).getTime();
      if (Math.abs(batchTime - itemTime) <= 15000) {
        current.items.push(item);
        continue;
      }
    }
    batches.push({
      id: `batch-${item.id}-${item.created_at}`,
      created_at: item.created_at,
      items: [item],
    });
  }
  return batches;
}

function calculateAccuracy(itemList: StudyItem[]): { attempts: number; correct: number; rate: number | null } {
  const attempts = itemList.reduce((sum, item) => sum + (item.stats?.attempts || 0), 0);
  const correct = itemList.reduce((sum, item) => sum + (item.stats?.correct || 0), 0);
  const rate = attempts > 0 ? Math.round((correct / attempts) * 100) : null;
  return { attempts, correct, rate };
}

function formatItemCount(count: number, kind: StudyKind): string {
  const noun = kind === "quiz" ? (count === 1 ? "question" : "questions") : (count === 1 ? "card" : "cards");
  return `${count} ${noun}`;
}

function renderAccuracy(rate: number | null): React.ReactElement {
  const cls = rate !== null ? (rate >= 80 ? "high" : rate >= 50 ? "mid" : "low") : "none";
  return (
    <span className={`study-entry-accuracy ${cls}`}>
      {rate !== null ? `${rate}% correct` : "Not practised yet"}
    </span>
  );
}

export function StudyPanel({
  projectId,
  conceptId,
  embedded = false,
  onOpenSettings,
  onActivity,
  sourceRevision,
  onReviewMistakes,
  reviewBusy = false,
}: {
  projectId: number;
  conceptId?: number;
  embedded?: boolean;
  onOpenSettings?: () => void;
  onActivity?: () => void;
  sourceRevision?: string;
  onReviewMistakes?: (prompt?: string) => void;
  reviewBusy?: boolean;
}) {
  const [viewMode, setViewMode] = React.useState<ViewMode>("hub");
  const [kind, setKind] = React.useState<StudyKind>("flashcard");
  const [activeSet, setActiveSet] = React.useState<{ id: string; title: string; itemIds: number[] } | null>(null);
  const [items, setItems] = React.useState<StudyItem[]>([]);
  const [progress, setProgress] = React.useState<ConceptProgress[]>([]);
  const [loading, setLoading] = React.useState(false);
  const [generating, setGenerating] = React.useState(false);
  const [count, setCount] = React.useState(5);
  const [error, setError] = React.useState("");
  const [loadError, setLoadError] = React.useState("");
  const [notice, setNotice] = React.useState<{ text: string; warn: boolean } | null>(null);
  const { confirm, dialog } = useAskDialog();
  const generationView = React.useRef({ kind, viewMode, projectId, conceptId });
  generationView.current = { kind, viewMode, projectId, conceptId };

  React.useEffect(() => {
    setError("");
    setNotice(null);
  }, [kind, viewMode, conceptId]);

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
    setLoadError("");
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
        if (!cancelled) setLoadError(err instanceof Error ? err.message : "Couldn't load your study material.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, sourceRevision]);

  async function generate(conceptIds?: number[], requestedKind: StudyKind = kind) {
    const origin = { ...generationView.current, kind: requestedKind, viewMode: "detail" };
    const isCurrentView = () => {
      const current = generationView.current;
      return current.kind === origin.kind && current.viewMode === origin.viewMode
        && current.projectId === origin.projectId && current.conceptId === origin.conceptId;
    };
    setGenerating(true);
    setError("");
    setNotice(null);
    const scope = conceptId ? [conceptId] : conceptIds;
    try {
      const result = await apiRequest<StudyGenerateResult>(`/api/projects/${projectId}/study/generate`, {
        method: "POST",
        body: JSON.stringify(scope ? { kind: requestedKind, count, concept_ids: scope } : { kind: requestedKind, count }),
      });
      if (generationView.current.projectId !== origin.projectId) return;
      setItems((current) => [...result.items, ...current]);
      if (!isCurrentView()) return;
      setNotice({ text: describeGeneration(result, KINDS.find((entry) => entry.kind === requestedKind)!, count), warn: !result.checked || result.dropped > 0 || result.items.length < count });
      if (result.items.length > 0) {
        setActiveSet({
          id: `new-${Date.now()}`,
          title: `Generated (${formatBatchDate(result.items[0].created_at)})`,
          itemIds: result.items.map((item) => item.id),
        });
      }
      changed();
    } catch (err) {
      if (isCurrentView()) setError(err instanceof Error ? err.message : "Couldn't generate study material.");
    } finally {
      setGenerating(false);
    }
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
      setItems((current) => {
        const next = current.filter((candidate) => candidate.id !== item.id);
        if (activeSet && !next.some((candidate) => activeSet.itemIds.includes(candidate.id))) {
          setActiveSet(null);
        }
        return next;
      });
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
  
  const flashcardItems = items.filter((item) => item.kind === "flashcard" && (!conceptId || item.concept_id === conceptId));
  const quizItems = items.filter((item) => item.kind === "quiz" && (!conceptId || item.concept_id === conceptId));

  const flashcardBatches = groupBatches(flashcardItems);
  const quizBatches = groupBatches(quizItems);

  const flashcardStats = calculateAccuracy(flashcardItems);
  const quizStats = calculateAccuracy(quizItems);

  const kindItems = kind === "flashcard" ? flashcardItems : quizItems;
  const batches = kind === "flashcard" ? flashcardBatches : quizBatches;
  const starredItems = kindItems.filter((item) => item.starred);
  const mistakeItems = kindItems.filter((item) => item.mistake);

  const activeItems = activeSet
    ? items.filter((item) => activeSet.itemIds.includes(item.id) && item.kind === kind)
    : [];

  const weakest = conceptId
    ? []
    : progress
        .filter((row): row is ConceptProgress & { mastery: number } => row.mastery !== null && row.mastery < 0.8)
        .sort((a, b) => a.mastery - b.mastery)
        .slice(0, 3);
  const untested = conceptId ? 0 : progress.filter((row) => row.attempts === 0).length;

  const hubContent = (
    <div className="study-hub-body">
      {loadError && <div className="study-error" role="alert">{loadError}</div>}
      <div className="study-hub-concept-info">
        <div className="study-hub-concept-badge">
          <span>{scopedProgress.length} {scopedProgress.length === 1 ? "Concept" : "Concepts"}</span>
        </div>
        {!scopedProgress.length && (
          <p className="study-summary">Upload a file and wait for it to finish processing to get concepts to study.</p>
        )}
      </div>

      {(weakest.length > 0 || untested > 0) && (
        <div className="study-focus" aria-label="Focus">
          <span>Focus</span>
          {weakest.map((row) => (
            <button
              type="button"
              key={row.concept_id}
              className={row.mastery < 0.5 ? "" : "mid"}
              aria-label={`Practise ${row.name}`}
              title={`Generate ${count} flashcards about ${row.name}`}
              disabled={generating}
              onClick={() => {
                setKind("flashcard");
                setActiveSet(null);
                setViewMode("detail");
                generate([row.concept_id], "flashcard");
              }}
            >
              {row.name}
              <b>{Math.round(row.mastery * 100)}%</b>
            </button>
          ))}
          {untested > 0 && <em>{untested} never practised</em>}
        </div>
      )}

      <div className="study-functions-grid" role="tablist" aria-label="Study modes">
        <button
          type="button"
          className="study-function-card"
          onClick={() => {
            setKind("flashcard");
            setActiveSet(null);
            setViewMode("detail");
          }}
        >
          <div className="study-function-icon flashcard">
            <SparkSvg />
          </div>
          <div className="study-function-info">
            <h3>Flashcards</h3>
            <p>
              {flashcardBatches.length} {flashcardBatches.length === 1 ? "set" : "sets"} · {flashcardItems.length} cards
              {flashcardStats.rate !== null ? ` · ${flashcardStats.rate}% correct` : ""}
            </p>
          </div>
          <ChevronSvg direction="right" className="study-function-arrow" />
        </button>

        <button
          type="button"
          className="study-function-card"
          onClick={() => {
            setKind("quiz");
            setActiveSet(null);
            setViewMode("detail");
          }}
        >
          <div className="study-function-icon quiz">
            <DocumentSvg />
          </div>
          <div className="study-function-info">
            <h3>Quiz</h3>
            <p>
              {quizBatches.length} {quizBatches.length === 1 ? "set" : "sets"} · {quizItems.length} questions
              {quizStats.rate !== null ? ` · ${quizStats.rate}% correct` : ""}
            </p>
          </div>
          <ChevronSvg direction="right" className="study-function-arrow" />
        </button>

        <button type="button" className="study-function-card" onClick={() => { setActiveSet(null); setViewMode("mistake-history"); }}>
          <div className="study-function-icon quiz"><DocumentSvg /></div>
          <div className="study-function-info"><h3>Mistake history</h3><p>Review mistakes from Flashcards, Quiz and Assessment.</p></div>
          <ChevronSvg direction="right" className="study-function-arrow" />
        </button>

        {onReviewMistakes && (
          <button
            type="button"
            className="study-function-card"
            onClick={() => onReviewMistakes()}
            disabled={reviewBusy}
            aria-label="Review mistakes"
            aria-busy={reviewBusy}
          >
            <div className="study-function-icon quiz"><SparkSvg /></div>
            <div className="study-function-info">
              <h3>Review mistakes</h3>
              <p>{reviewBusy ? "Wait for the current answer to finish." : "Review Flashcard, Quiz and Assessment mistakes with your tutor, then practise one question at a time in chat."}</p>
            </div>
            <ChevronSvg direction="right" className="study-function-arrow" />
          </button>
        )}

        <button
          type="button"
          className="study-function-card"
          onClick={() => {
            setActiveSet(null);
            setViewMode("assessment");
          }}
        >
          <div className="study-function-icon assessment">
            <SparkSvg />
          </div>
          <div className="study-function-info">
            <h3>Assessment</h3>
            <p>Build a mock paper or follow a template, sit it against the clock, get it marked.</p>
          </div>
          <ChevronSvg direction="right" className="study-function-arrow" />
        </button>
      </div>
    </div>
  );

  const detailContent = (
    <div className="study-panel-body">
      {conceptId && <p className="study-summary">{summariseConcept(scopedProgress[0])}</p>}
      {notice && (
        <div className={`study-notice ${notice.warn ? "warn" : ""}`} role="status">
          {notice.text}
          <button type="button" onClick={() => setNotice(null)} aria-label="Dismiss">
            <CloseSvg />
          </button>
        </div>
      )}

      {(error || loadError) && (
        <div className="study-error" role="alert">
          {error || loadError}
          {needsSettings && onOpenSettings && (
            <button type="button" className="chat-fix-btn" onClick={onOpenSettings}>
              <GearSvg /> Configure LLM in Settings
            </button>
          )}
        </div>
      )}

      {activeSet ? (
        activeItems.length > 0 ? (
          kind === "flashcard" ? (
            <FlashcardDeck
              key={`deck-${activeSet.id}`}
              projectId={projectId}
              items={activeItems.filter((item): item is FlashcardItem => item.kind === "flashcard")}
              total={activeItems.length}
              count={count}
              view="all"
              onAnswered={answered}
              onRemove={remove}
              onError={setError}
              onStar={(item) => setFlags(item, { starred: !item.starred })}
              onGenerate={() => generate()}
            />
          ) : (
            <QuizRunner
              key={`quiz-${activeSet.id}`}
              projectId={projectId}
              items={activeItems.filter((item): item is QuizItem => item.kind === "quiz")}
              total={activeItems.length}
              count={count}
              view="all"
              onAnswered={answered}
              onRemove={remove}
              onError={setError}
              onStar={(item) => setFlags(item, { starred: !item.starred })}
              onMistake={(item, mistake) => setFlags(item, { mistake })}
              onGenerate={() => generate()}
            />
          )
        ) : (
          <div className="studio-empty">
            <span><SparkSvg /></span>
            <strong>No items in this set</strong>
            <p>Return to the list or generate new questions.</p>
          </div>
        )
      ) : (
        <>
          <div className="study-toolbar">
            <button
              type="button"
              className={`study-generate ${generating ? "is-busy" : ""}`}
              onClick={() => generate()}
              disabled={generating || loading}
              aria-busy={generating}
            >
              {generating ? "Generating…" : `Generate ${count} ${active.plural}`}
            </button>
            <CountPicker value={count} onChange={setCount} disabled={generating} />
          </div>

          {!scopedProgress.length && <p className="study-summary" role="status">
            No study concepts are available yet. Generate will try to extract them from completed files first. If a file failed processing, retry it in Files.
          </p>}

          {batches.length === 0 && starredItems.length === 0 ? (
            <div className="studio-empty">
              <span><SparkSvg /></span>
              <strong>{kind === "quiz" ? "No quiz questions yet" : "No flashcards yet"}</strong>
              <p>
                {kind === "quiz"
                  ? "Generate some from the concepts in your files. Every question links back to the passage it came from."
                  : "Generate some from the concepts in your files, then rate each card as you go."}
              </p>
            </div>
          ) : (
            <div className="study-entry-list">
              {starredItems.length > 0 && (() => {
                const { rate } = calculateAccuracy(starredItems);
                return (
                  <button
                    type="button"
                    className="study-entry-card starred"
                    onClick={() =>
                      setActiveSet({
                        id: "starred",
                        title: "Starred",
                        itemIds: starredItems.map((item) => item.id),
                      })
                    }
                  >
                    <div className="study-entry-icon starred">
                      <StarSvg filled />
                    </div>
                    <div className="study-entry-content">
                      <div className="study-entry-title">Starred</div>
                      <div className="study-entry-meta">
                        <span>{formatItemCount(starredItems.length, kind)}</span>
                        <span className="study-entry-dot">·</span>
                        {renderAccuracy(rate)}
                      </div>
                    </div>
                    <ChevronSvg direction="right" className="study-entry-arrow" />
                  </button>
                );
              })()}

              {kind === "quiz" && mistakeItems.length > 0 && (
                <button
                  type="button"
                  className="study-entry-card"
                  onClick={() =>
                    setActiveSet({
                      id: "mistakes",
                      title: "Mistakes",
                      itemIds: mistakeItems.map((item) => item.id),
                    })
                  }
                >
                  <div className="study-entry-badge">!</div>
                  <div className="study-entry-content">
                    <div className="study-entry-title">Mistakes</div>
                    <div className="study-entry-meta">
                      <span>{formatItemCount(mistakeItems.length, kind)}</span>
                      <span className="study-entry-dot">·</span>
                      <span className="study-entry-accuracy low">Needs review</span>
                    </div>
                  </div>
                  <ChevronSvg direction="right" className="study-entry-arrow" />
                </button>
              )}

              {batches.map((batch, idx) => {
                const { rate } = calculateAccuracy(batch.items);
                const setNumber = batches.length - idx;
                return (
                  <button
                    type="button"
                    key={batch.id}
                    className="study-entry-card"
                    aria-label={`Set ${setNumber} - ${formatBatchDate(batch.created_at)}`}
                    onClick={() =>
                      setActiveSet({
                        id: batch.id,
                        title: `Set ${setNumber} (${formatBatchDate(batch.created_at)})`,
                        itemIds: batch.items.map((item) => item.id),
                      })
                    }
                  >
                    <div className="study-entry-badge">#{setNumber}</div>
                    <div className="study-entry-content">
                      <div className="study-entry-title">Set {setNumber} · {formatBatchDate(batch.created_at)}</div>
                      <div className="study-entry-meta">
                        <span>{formatItemCount(batch.items.length, kind)}</span>
                        <span className="study-entry-dot">·</span>
                        {renderAccuracy(rate)}
                      </div>
                    </div>
                    <ChevronSvg direction="right" className="study-entry-arrow" />
                  </button>
                );
              })}
            </div>
          )}
        </>
      )}
    </div>
  );

  const historyContent = <MistakeHistory projectId={projectId} onReview={onReviewMistakes} reviewBusy={reviewBusy} />;

  const header = viewMode === "hub" ? (
    <header className="panel-header">
      <h2>Study</h2>
    </header>
  ) : (
    <div className="study-header-bar">
      <button
        type="button"
        className="study-back-btn"
        onClick={() => {
          if (activeSet) {
            setActiveSet(null);
          } else {
            setViewMode("hub");
          }
        }}
        aria-label="Back"
      >
        <ArrowLeftSvg />
        <span>Back</span>
      </button>
      <h3 className="study-header-title">
        {viewMode === "mistake-history" ? "Mistake history" : viewMode === "assessment" ? "Assessment" : activeSet ? activeSet.title : active.label}
      </h3>
    </div>
  );

  if (embedded) {
    return (
      <div className="study-embedded">
        <div className="study-embedded-head">
          <h4>Practise this concept</h4>
              <div className="study-tabs" role="tablist" aria-label="Study modes">
            {KINDS.map((entry) => (
              <button
                type="button"
                role="tab"
                key={entry.kind}
                aria-selected={viewMode !== "mistake-history" && kind === entry.kind}
                onClick={() => {
                  setKind(entry.kind);
                  setActiveSet(null);
                  setViewMode("detail");
                }}
              >
                {entry.label}
              </button>
            ))}
          </div>
        </div>
        {viewMode === "mistake-history" ? historyContent : detailContent}
        {dialog}
      </div>
    );
  }

  return (
    <section className="project-panel studio-panel">
      {header}
      {loading ? (
        <div className="study-panel-body">
          <p className="study-summary">Loading…</p>
        </div>
      ) : viewMode === "hub" ? (
        hubContent
      ) : viewMode === "mistake-history" ? (
        historyContent
      ) : viewMode === "assessment" ? (
        <AssessmentPanel projectId={projectId} confirm={confirm} onOpenSettings={onOpenSettings} />
      ) : (
        detailContent
      )}
      {dialog}
    </section>
  );
}
