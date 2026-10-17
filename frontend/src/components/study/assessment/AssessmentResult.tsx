import React from "react";
import type { AssessmentAttempt, MarkedQuestion } from "../../../types";
import { KIND_LABELS } from "./BlueprintBuilder";

function formatMarks(value: number) {
  return Number.isInteger(value) ? String(value) : value.toFixed(1);
}

function Passages({ question }: { question: MarkedQuestion }) {
  const [open, setOpen] = React.useState(false);
  if (!question.sources.length) return null;
  return (
    <div className="study-sources">
      <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide source" : `From ${question.sources.map((source) => `${source.filename} · chunk #${source.chunk_index}`).join(", ")}`}
      </button>
      {open &&
        question.sources.map((source) => (
          <blockquote className="study-passage" key={source.chunk_id}>
            <small>
              {source.filename} · chunk #{source.chunk_index}
            </small>
            {source.content}
          </blockquote>
        ))}
    </div>
  );
}

function modelAnswer(question: MarkedQuestion) {
  const payload = question.payload;
  if (question.kind === "mcq") {
    const index = typeof payload.answer === "number" ? payload.answer : -1;
    return index >= 0 ? `${String.fromCharCode(65 + index)}) ${payload.options?.[index] ?? ""}` : "";
  }
  if (question.kind === "true_false") return payload.answer ? "True" : "False";
  return payload.model_answer ?? "";
}

function givenAnswer(question: MarkedQuestion) {
  const answer = question.answer;
  if (!answer.trim()) return "";
  if (question.kind === "mcq") {
    const index = Number(answer);
    return Number.isInteger(index) && question.payload.options?.[index] ? `${String.fromCharCode(65 + index)}) ${question.payload.options[index]}` : answer;
  }
  if (question.kind === "true_false") return answer === "true" ? "True" : "False";
  return answer;
}

export function AssessmentResult({
  attempt,
  title,
  marking,
  onMarkAgain,
  onRetake,
  onBack,
}: {
  attempt: AssessmentAttempt;
  title: string;
  marking: boolean;
  onMarkAgain: () => void;
  onRetake: () => void;
  onBack: () => void;
}) {
  const percent = attempt.score !== null && attempt.total > 0 ? Math.round((attempt.score / attempt.total) * 100) : null;
  const bySection = new Map<number, { awarded: number; total: number }>();
  for (const question of attempt.questions) {
    const entry = bySection.get(question.section) ?? { awarded: 0, total: 0 };
    entry.awarded += question.awarded ?? 0;
    entry.total += question.marks;
    bySection.set(question.section, entry);
  }
  return (
    <div className="asm-result" aria-label={`Result for ${title}`}>
      <header className="asm-result-head">
        <div className={`asm-score ${percent === null ? "pending" : percent >= 80 ? "high" : percent >= 50 ? "mid" : "low"}`}>
          {attempt.score !== null ? (
            <>
              <b>{formatMarks(attempt.score)}</b>
              <span>/ {attempt.total}</span>
            </>
          ) : (
            <b>…</b>
          )}
        </div>
        <div className="asm-result-copy">
          <strong>{attempt.status === "marked" ? (percent !== null ? `${percent}%` : "Marked") : "Marking unfinished"}</strong>
          <span>
            {attempt.late ? "Submitted after the time limit · " : ""}
            {attempt.status === "marked"
              ? "Every answer was marked against the model answer and the passages it came from."
              : attempt.marking_error
              ? `The written answers couldn't be marked: ${attempt.marking_error}`
              : "The written answers haven't been marked yet."}
          </span>
          {[...bySection.entries()].length > 1 && (
            <span className="asm-section-scores">
              {[...bySection.entries()].map(([section, entry]) => (
                <em key={section}>
                  Section {section + 1}: {formatMarks(entry.awarded)} / {entry.total}
                </em>
              ))}
            </span>
          )}
        </div>
        <div className="asm-result-actions">
          {attempt.status !== "marked" && (
            <button type="button" className="study-generate" onClick={onMarkAgain} disabled={marking}>
              {marking ? "Marking…" : "Mark again"}
            </button>
          )}
          <button type="button" className="study-secondary" onClick={onRetake}>
            Take it again
          </button>
          <button type="button" className="study-secondary" onClick={onBack}>
            All assessments
          </button>
        </div>
      </header>
      <ol className="asm-review" aria-label="Questions">
        {attempt.questions.map((question, index) => {
          const given = givenAnswer(question);
          const state = question.awarded === null ? "pending" : question.correct ? "right" : question.awarded > 0 ? "partial" : "wrong";
          return (
            <li key={question.id} className={`asm-review-item ${state}`} aria-label={`Question ${index + 1}`}>
              <header>
                <span className="asm-card-number">{index + 1}</span>
                <span className="asm-review-kind">{KIND_LABELS[question.kind]}</span>
                {question.concept_name && <span className="asm-review-concept">{question.concept_name}</span>}
                <b className="asm-review-marks">
                  {question.awarded === null ? "not marked" : `${formatMarks(question.awarded)} / ${question.marks}`}
                </b>
              </header>
              <p className="asm-question-text">{question.payload.statement ?? question.payload.question}</p>
              <dl className="asm-answers">
                <div>
                  <dt>Your answer</dt>
                  <dd className={given ? "" : "empty"}>{given || "No answer"}</dd>
                </div>
                <div>
                  <dt>{question.kind === "short" || question.kind === "long" ? "Model answer" : "Correct answer"}</dt>
                  <dd>{modelAnswer(question)}</dd>
                </div>
              </dl>
              {question.payload.key_points && question.payload.key_points.length > 0 && (
                <ul className="asm-points" aria-label="Key points">
                  {question.payload.key_points.map((point) => (
                    <li key={point}>{point}</li>
                  ))}
                </ul>
              )}
              {question.payload.rubric && question.payload.rubric.length > 0 && (
                <ul className="asm-points" aria-label="Rubric">
                  {question.payload.rubric.map((line) => (
                    <li key={line.point}>
                      {line.point} <b>{formatMarks(line.marks)}</b>
                    </li>
                  ))}
                </ul>
              )}
              {(question.feedback || question.payload.explanation) && <p className="asm-feedback">{question.feedback || question.payload.explanation}</p>}
              <Passages question={question} />
            </li>
          );
        })}
      </ol>
    </div>
  );
}
