import React from "react";
import type { QuizItem, StudyAttemptResult } from "../../types";
import { apiRequest } from "../../api/client";
import { CheckSvg, ChevronSvg, StarSvg, TrashSvg, SparkSvg } from "../common/Icons";
import { SourceNote } from "./SourceNote";

const EMPTY = {
  all: ["No quiz questions yet", "Generate some from the concepts in your files. Every question links back to the passage it came from."],
  starred: ["No starred questions yet", "Tap the star on a question to keep it here."],
  mistakes: ["No mistakes saved", "When you get a question wrong, you can add it here and come back to it later."],
} as const;

export function QuizRunner({
  projectId,
  items,
  total,
  count,
  view,
  onAnswered,
  onRemove,
  onError,
  onStar,
  onMistake,
  onGenerate,
  onReviewAll,
}: {
  projectId: number;
  items: QuizItem[];
  total: number;
  count: number;
  view: keyof typeof EMPTY;
  onAnswered: (result: StudyAttemptResult) => void;
  onRemove: (item: QuizItem) => void;
  onError: (message: string) => void;
  onStar: (item: QuizItem) => void;
  onMistake: (item: QuizItem, mistake: boolean) => void;
  onGenerate: () => void;
  onReviewAll?: () => void;
}) {
  const [index, setIndex] = React.useState(0);
  const [selected, setSelected] = React.useState<number | null>(null);
  const [result, setResult] = React.useState<StudyAttemptResult | null>(null);
  const [checking, setChecking] = React.useState(false);
  const [finished, setFinished] = React.useState(false);
  const [round, setRound] = React.useState({ answered: 0, correct: 0 });

  React.useEffect(() => {
    if (index >= items.length) setIndex(0);
  }, [items.length, index]);

  if (!items.length) {
    const [title, hint] = EMPTY[view];
    return (
      <div className="studio-empty">
        <span><SparkSvg /></span>
        <strong>{title}</strong>
        <p>{hint}</p>
      </div>
    );
  }

  if (finished) {
    return (
      <div className="study-done" role="status">
        <strong>Round finished</strong>
        <p>
          {round.correct} of {round.answered} correct.
        </p>
        <div className="study-actions">
          <button type="button" className="study-primary" onClick={onGenerate}>
            Generate {count} more questions
          </button>
          <button type="button" className="study-secondary" onClick={restart}>
            Go through them again
          </button>
          {onReviewAll && (
            <button type="button" className="study-secondary" onClick={onReviewAll}>
              Review all {total} questions
            </button>
          )}
        </div>
      </div>
    );
  }

  const question = items[Math.min(index, items.length - 1)];

  function move(step: number) {
    setIndex((current) => (current + step + items.length) % items.length);
    setSelected(null);
    setResult(null);
  }

  function next() {
    if (index >= items.length - 1) {
      setSelected(null);
      setResult(null);
      setFinished(true);
    } else {
      move(1);
    }
  }

  function restart() {
    setIndex(0);
    setSelected(null);
    setResult(null);
    setFinished(false);
    setRound({ answered: 0, correct: 0 });
  }

  async function check() {
    if (selected === null) return;
    setChecking(true);
    try {
      const outcome = await apiRequest<StudyAttemptResult>(
        `/api/projects/${projectId}/study/items/${question.id}/attempts`,
        { method: "POST", body: JSON.stringify({ selected }) }
      );
      setResult(outcome);
      onAnswered(outcome);
      setRound((current) => ({ answered: current.answered + 1, correct: current.correct + (outcome.correct ? 1 : 0) }));
    } catch (err) {
      onError(err instanceof Error ? err.message : "Couldn't check your answer.");
    } finally {
      setChecking(false);
    }
  }

  return (
    <>
      <article className="study-card quiz" key={question.id}>
        <div className="study-card-top">
          <span className="study-concept">{question.concept_name}</span>
          <div className="study-card-actions">
            <button
              type="button"
              className={`study-star ${question.starred ? "on" : ""}`}
              aria-pressed={question.starred}
              aria-label={question.starred ? "Remove star" : "Star this question"}
              onClick={() => onStar(question)}
            >
              <StarSvg filled={question.starred} />
            </button>
            <button
              type="button"
              className="study-remove"
              aria-label="Remove this question"
              title="Remove this question"
              onClick={() => onRemove(question)}
            >
              <TrashSvg />
            </button>
          </div>
        </div>
        <p className="study-card-text">{question.payload.question}</p>
        <div className="study-options" role="group" aria-label="Options">
          {question.payload.options.map((option, position) => {
            const chosen = selected === position;
            const outcome = result ? (result.answer === position ? "right" : chosen ? "wrong" : "") : "";
            return (
              <button
                type="button"
                key={position}
                className={outcome}
                aria-pressed={chosen}
                disabled={Boolean(result) || checking}
                onClick={() => setSelected(position)}
              >
                <b>{String.fromCharCode(65 + position)}</b>
                {option}
              </button>
            );
          })}
        </div>
        {result && (
          <div className={`study-feedback ${result.correct ? "right" : "wrong"}`} role="status">
            <strong>{result.correct ? "Correct" : "Not quite"}</strong>
            {result.explanation && <p>{result.explanation}</p>}
            {question.verified && (
              <p className="study-verified">
                <CheckSvg />
                <span>Checked against the source: {question.verification}</span>
              </p>
            )}
            {(question.mistake || !result.correct) && (
              <div className="study-flag">
                {question.mistake ? (
                  <>
                    <span>Saved in your mistakes.</span>
                    <button type="button" onClick={() => onMistake(question, false)}>
                      Remove from mistakes
                    </button>
                  </>
                ) : (
                  <button type="button" onClick={() => onMistake(question, true)}>
                    Add to mistakes
                  </button>
                )}
              </div>
            )}
            <SourceNote sources={question.sources} />
          </div>
        )}
      </article>
      <div className="study-actions">
        {result ? (
          <button type="button" className="study-primary" onClick={next}>
            {index >= items.length - 1 ? "Finish round" : "Next question"}
          </button>
        ) : (
          <button type="button" className="study-primary" disabled={selected === null || checking} onClick={check}>
            {checking ? "Checking…" : "Check answer"}
          </button>
        )}
      </div>
      <div className="study-nav">
        <button type="button" onClick={() => move(-1)} disabled={items.length < 2} aria-label="Previous">
          <ChevronSvg direction="left" />
        </button>
        <span>
          {index + 1} / {items.length}
          <span className="study-stat">
            {question.stats.attempts ? ` · ${question.stats.correct}/${question.stats.attempts} correct` : " · not answered yet"}
          </span>
        </span>
        <button type="button" onClick={() => move(1)} disabled={items.length < 2} aria-label="Next">
          <ChevronSvg direction="right" />
        </button>
      </div>
    </>
  );
}
