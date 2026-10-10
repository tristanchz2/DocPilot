import React from "react";
import type { FlashcardItem, StudyAttemptResult } from "../../types";
import { apiRequest } from "../../api/client";
import { CheckSvg, ChevronSvg, StarSvg, TrashSvg, SparkSvg } from "../common/Icons";
import { SourceNote } from "./SourceNote";

const RATINGS = [
  ["again", "Again"],
  ["hard", "Hard"],
  ["good", "Good"],
  ["easy", "Easy"],
] as const;

const EMPTY = {
  all: ["No flashcards yet", "Generate some from the concepts in your files, then rate each card as you go."],
  starred: ["No starred cards yet", "Tap the star on a card to keep it here."],
  mistakes: ["Nothing here", "Mistakes are kept for quiz questions."],
} as const;

export function FlashcardDeck({
  projectId,
  items,
  total,
  count,
  view,
  onAnswered,
  onRemove,
  onError,
  onStar,
  onGenerate,
  onReviewAll,
}: {
  projectId: number;
  items: FlashcardItem[];
  total: number;
  count: number;
  view: keyof typeof EMPTY;
  onAnswered: (result: StudyAttemptResult) => void;
  onRemove: (item: FlashcardItem) => void;
  onError: (message: string) => void;
  onStar: (item: FlashcardItem) => void;
  onGenerate: () => void;
  onReviewAll?: () => void;
}) {
  const [index, setIndex] = React.useState(0);
  const [flipped, setFlipped] = React.useState(false);
  const [rating, setRating] = React.useState(false);
  const [finished, setFinished] = React.useState(false);
  const [round, setRound] = React.useState({ rated: 0, good: 0 });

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
        <p>{round.rated ? `${round.good} of ${round.rated} rated good or easy.` : `You went through all ${items.length} cards.`}</p>
        <div className="study-actions">
          <button type="button" className="study-primary" onClick={onGenerate}>
            Generate {count} more
          </button>
          <button type="button" className="study-secondary" onClick={restart}>
            Go through them again
          </button>
          {onReviewAll && (
            <button type="button" className="study-secondary" onClick={onReviewAll}>
              Review all {total} cards
            </button>
          )}
        </div>
      </div>
    );
  }

  const card = items[Math.min(index, items.length - 1)];
  const last = index >= items.length - 1;

  function move(step: number) {
    setIndex((current) => (current + step + items.length) % items.length);
    setFlipped(false);
  }

  function restart() {
    setIndex(0);
    setFlipped(false);
    setFinished(false);
    setRound({ rated: 0, good: 0 });
  }

  async function rate(value: (typeof RATINGS)[number][0]) {
    setRating(true);
    try {
      const result = await apiRequest<StudyAttemptResult>(
        `/api/projects/${projectId}/study/items/${card.id}/attempts`,
        { method: "POST", body: JSON.stringify({ rating: value }) }
      );
      onAnswered(result);
      const good = value === "good" || value === "easy";
      setRound((current) => ({ rated: current.rated + 1, good: current.good + (good ? 1 : 0) }));
      if (last) {
        setFlipped(false);
        setFinished(true);
      } else {
        move(1);
      }
    } catch (err) {
      onError(err instanceof Error ? err.message : "Couldn't save your rating.");
    } finally {
      setRating(false);
    }
  }

  const actions = (
    <div className="study-card-actions">
      <button
        type="button"
        className={`study-star ${card.starred ? "on" : ""}`}
        aria-pressed={card.starred}
        aria-label={card.starred ? "Remove star" : "Star this card"}
        onClick={(event) => {
          event.stopPropagation();
          onStar(card);
        }}
      >
        <StarSvg filled={card.starred} />
      </button>
      <button
        type="button"
        className="study-remove"
        aria-label="Remove this card"
        title="Remove this card"
        onClick={(event) => {
          event.stopPropagation();
          onRemove(card);
        }}
      >
        <TrashSvg />
      </button>
    </div>
  );

  return (
    <>
      <div
        key={card.id}
        className={`study-flip ${flipped ? "flipped" : ""}`}
        role="button"
        tabIndex={0}
        aria-label={flipped ? "Show the question" : "Show the answer"}
        onClick={() => setFlipped(!flipped)}
        onKeyDown={(event) => {
          if (event.target !== event.currentTarget) return;
          if (event.key === "Enter" || event.key === " ") {
            event.preventDefault();
            setFlipped(!flipped);
          }
        }}
      >
        <div className="study-flip-inner">
          <div className="study-card study-face front" aria-hidden={flipped} inert={flipped}>
            <div className="study-card-top">
              <span className="study-concept">{card.concept_name}</span>
              {actions}
            </div>
            <p className="study-card-text">{card.payload.front}</p>
            <span className="study-card-hint">Click to reveal the answer</span>
          </div>
          <div className="study-card study-face back" aria-hidden={!flipped} inert={!flipped}>
            <div className="study-card-top">
              <span className="study-concept">{card.concept_name}</span>
              {actions}
            </div>
            <p className="study-card-text">{card.payload.back}</p>
            {card.verified && (
              <p className="study-verified">
                <CheckSvg />
                <span>Checked against the source: {card.verification}</span>
              </p>
            )}
            <SourceNote sources={card.sources} />
          </div>
        </div>
      </div>
      <div className={`study-ratings ${flipped ? "open" : ""}`} role="group" aria-label="How well did you know it?">
        {RATINGS.map(([value, label]) => (
          <button type="button" key={value} data-rating={value} disabled={rating || !flipped} onClick={() => rate(value)}>
            {label}
          </button>
        ))}
      </div>
      <div className="study-nav">
        <button type="button" onClick={() => move(-1)} disabled={items.length < 2} aria-label="Previous card">
          <ChevronSvg direction="left" />
        </button>
        <span>
          {index + 1} / {items.length}
          <span className="study-stat">
            {card.stats.attempts ? ` · ${card.stats.correct}/${card.stats.attempts} correct` : " · not practised yet"}
          </span>
        </span>
        <button type="button" onClick={() => move(1)} disabled={items.length < 2} aria-label="Next card">
          <ChevronSvg direction="right" />
        </button>
      </div>
    </>
  );
}
