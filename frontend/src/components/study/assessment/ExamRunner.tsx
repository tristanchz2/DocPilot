import React from "react";
import type { AskOptions, AssessmentAttempt, AssessmentQuestion } from "../../../types";
import { apiRequest } from "../../../api/client";
import { KIND_LABELS } from "./BlueprintBuilder";

const SAVE_EVERY_MS = 8000;

export function formatClock(seconds: number) {
  const whole = Math.max(0, Math.floor(seconds));
  const minutes = Math.floor(whole / 60);
  const rest = whole % 60;
  return `${minutes}:${String(rest).padStart(2, "0")}`;
}

function wordCount(text: string) {
  return text.trim() ? text.trim().split(/\s+/).length : 0;
}

export function ExamRunner({
  projectId,
  attempt,
  title,
  confirm,
  onSubmitted,
  onError,
}: {
  projectId: number;
  attempt: AssessmentAttempt;
  title: string;
  confirm: (options: AskOptions) => Promise<boolean>;
  onSubmitted: (result: AssessmentAttempt) => void;
  onError: (message: string) => void;
}) {
  const [answers, setAnswers] = React.useState<Record<string, string>>(attempt.answers);
  const [index, setIndex] = React.useState(0);
  const [left, setLeft] = React.useState<number | null>(attempt.deadline ? Math.max(0, (new Date(attempt.deadline).getTime() - Date.now()) / 1000) : null);
  const [submitting, setSubmitting] = React.useState(false);
  const dirty = React.useRef(false);
  const latest = React.useRef(answers);
  const submittingRef = React.useRef(false);
  latest.current = answers;
  const base = `/api/projects/${projectId}/study/assessments/${attempt.assessment_id}/attempts/${attempt.id}`;
  const questions: AssessmentQuestion[] = attempt.questions;
  const question = questions[index];

  const submit = React.useCallback(
    async (auto: boolean) => {
      if (submittingRef.current) return;
      submittingRef.current = true;
      setSubmitting(true);
      try {
        const result = await apiRequest<AssessmentAttempt>(`${base}/submit`, { method: "POST", body: JSON.stringify({ answers: latest.current }) });
        onSubmitted(result);
      } catch (err) {
        submittingRef.current = false;
        setSubmitting(false);
        onError(err instanceof Error ? err.message : auto ? "Time ran out but the answers couldn't be submitted. Try again." : "Couldn't submit the answers.");
      }
    },
    [base, onSubmitted, onError]
  );

  React.useEffect(() => {
    if (!attempt.deadline) return;
    const deadline = new Date(attempt.deadline).getTime();
    const tick = () => {
      const remaining = Math.max(0, (deadline - Date.now()) / 1000);
      setLeft(remaining);
      if (remaining <= 0) submit(true);
    };
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [attempt.deadline, submit]);

  React.useEffect(() => {
    const timer = setInterval(() => {
      if (!dirty.current || submittingRef.current) return;
      dirty.current = false;
      apiRequest(`${base}`, { method: "PATCH", body: JSON.stringify({ answers: latest.current }) }).catch(() => {
        dirty.current = true;
      });
    }, SAVE_EVERY_MS);
    return () => clearInterval(timer);
  }, [base]);

  function setAnswer(value: string) {
    dirty.current = true;
    setAnswers((current) => ({ ...current, [String(question.id)]: value }));
  }

  async function finish() {
    const unanswered = questions.filter((entry) => !(answers[String(entry.id)] ?? "").trim()).length;
    const confirmed = await confirm({
      kicker: "SUBMIT",
      title: unanswered ? `Submit with ${unanswered} unanswered question${unanswered === 1 ? "" : "s"}?` : "Submit your answers?",
      message: "Marking starts straight away. You can't change the answers afterwards.",
      confirmLabel: "Submit",
    });
    if (confirmed) submit(false);
  }

  if (!question) return null;
  const answer = answers[String(question.id)] ?? "";
  const payload = question.payload;
  const warn = left !== null && left <= 300;
  const limit = payload.word_limit ?? null;
  const words = wordCount(answer);

  return (
    <div className="asm-exam" aria-label={`Taking ${title}`}>
      <header className="asm-exam-head">
        <div>
          <strong>{title}</strong>
          <span>
            Question {index + 1} of {questions.length} · {question.marks} mark{question.marks === 1 ? "" : "s"} · {KIND_LABELS[question.kind]}
          </span>
        </div>
        <div className={`asm-timer ${warn ? "warn" : ""}`} role="timer" aria-live={warn ? "polite" : "off"} aria-label="Time left">
          {left === null ? "Untimed" : formatClock(left)}
        </div>
      </header>
      <ol className="asm-nav" aria-label="Questions">
        {questions.map((entry, position) => (
          <li key={entry.id}>
            <button
              type="button"
              className={`${position === index ? "current" : ""} ${(answers[String(entry.id)] ?? "").trim() ? "answered" : ""}`}
              aria-current={position === index ? "step" : undefined}
              aria-label={`Question ${position + 1}${(answers[String(entry.id)] ?? "").trim() ? ", answered" : ""}`}
              onClick={() => setIndex(position)}
            >
              {position + 1}
            </button>
          </li>
        ))}
      </ol>
      <article className="asm-question" aria-label={`Question ${index + 1}`}>
        <p className="asm-question-text">{payload.statement ?? payload.question}</p>
        {question.kind === "mcq" && (
          <div className="asm-options" role="radiogroup" aria-label="Options">
            {(payload.options ?? []).map((option, position) => (
              <label key={position} className={`asm-option ${answer === String(position) ? "picked" : ""}`}>
                <input type="radio" name={`q-${question.id}`} value={position} checked={answer === String(position)} onChange={() => setAnswer(String(position))} />
                <span className="asm-option-letter">{String.fromCharCode(65 + position)}</span>
                <span>{option}</span>
              </label>
            ))}
          </div>
        )}
        {question.kind === "true_false" && (
          <div className="asm-options" role="radiogroup" aria-label="True or false">
            {["true", "false"].map((value) => (
              <label key={value} className={`asm-option ${answer === value ? "picked" : ""}`}>
                <input type="radio" name={`q-${question.id}`} value={value} checked={answer === value} onChange={() => setAnswer(value)} />
                <span className="asm-option-letter">{value === "true" ? "T" : "F"}</span>
                <span>{value === "true" ? "True" : "False"}</span>
              </label>
            ))}
          </div>
        )}
        {(question.kind === "short" || question.kind === "long") && (
          <div className="asm-written">
            <textarea
              value={answer}
              rows={question.kind === "long" ? 10 : 4}
              placeholder={question.kind === "long" ? "Write your answer. Structure it the way you would in the exam." : "Answer in a few sentences."}
              aria-label="Your answer"
              onChange={(event) => setAnswer(event.target.value)}
            />
            <small className={limit && words > limit ? "over" : ""}>
              {words} word{words === 1 ? "" : "s"}
              {limit ? ` · limit ${limit}` : ""}
            </small>
          </div>
        )}
      </article>
      <footer className="asm-exam-foot">
        <button type="button" className="study-secondary" onClick={() => setIndex(index - 1)} disabled={index === 0}>
          Previous
        </button>
        {index < questions.length - 1 ? (
          <button type="button" className="study-generate" onClick={() => setIndex(index + 1)}>
            Next
          </button>
        ) : (
          <button type="button" className="study-generate" onClick={finish} disabled={submitting}>
            {submitting ? "Submitting…" : "Submit"}
          </button>
        )}
        {index < questions.length - 1 && (
          <button type="button" className="asm-submit-early" onClick={finish} disabled={submitting}>
            {submitting ? "Submitting…" : "Submit now"}
          </button>
        )}
      </footer>
    </div>
  );
}
