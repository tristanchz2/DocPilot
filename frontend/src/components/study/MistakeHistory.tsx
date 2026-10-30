import React from "react";
import { apiRequest } from "../../api/client";

type Status = "not_reviewed" | "in_progress" | "reviewed";
type Mistake = { source: "flashcard" | "quiz" | "assessment"; attempt_id: number; question_id: number;
  concept_name: string; payload: Record<string, unknown>; response: Record<string, unknown>;
  marking: null | { awarded: number; total: number; feedback?: string }; created_at: string;
  review_status: Status; reviewed_updated_at: string | null };
type Page = { items: Mistake[]; next_offset: number | null };
const label = { flashcard: "Flashcard", quiz: "Quiz", assessment: "Assessment" };
const key = (row: Mistake) => `${row.source}/${row.attempt_id}/${row.question_id}`;
function displayAnswer(row: Mistake) {
  if (row.source === "flashcard") return String(row.response.rating ?? "");
  const value = row.response.selected ?? row.response.answer;
  const options = row.payload.options;
  if (Array.isArray(options) && value !== "" && value != null && Number.isInteger(Number(value)))
    return String(options[Number(value)] ?? value);
  return typeof value === "boolean" ? String(value) : String(value ?? "No answer");
}
export function MistakeHistory({ projectId, onReview, reviewBusy = false }: {
  projectId: number; onReview?: (prompt?: string) => void; reviewBusy?: boolean;
}) {
  const [page, setPage] = React.useState<Page | null>(null);
  const [source, setSource] = React.useState("all");
  const [offset, setOffset] = React.useState(0);
  const [error, setError] = React.useState("");
  const [retry, setRetry] = React.useState(0);
  const [saving, setSaving] = React.useState(false);
  const pending = React.useRef(false);
  React.useEffect(() => {
    const controller = new AbortController(); setPage(null); setError("");
    apiRequest<Page>(`/api/projects/${projectId}/study/mistakes?source=${source}&offset=${offset}&limit=20`, { signal: controller.signal })
      .then(result => { if (!controller.signal.aborted) setPage(result); })
      .catch(err => { if (!controller.signal.aborted) setError(err.message); });
    return () => controller.abort();
  }, [projectId, source, offset, retry]);
  async function update(row: Mistake, status: Status, start = false) {
    if (pending.current) return;
    pending.current = true; setSaving(true); setError("");
    try {
      const updated = await apiRequest<Mistake>(`/api/projects/${projectId}/study/mistakes/${key(row)}`, {
        method: "PATCH", body: JSON.stringify({ status }),
      });
      setPage(old => old ? { ...old, items: old.items.map(item => key(item) === key(row) ? updated : item) } : old);
      if (start) onReview?.(`Help me review this saved mistake: source=${row.source}, attempt_id=${row.attempt_id}, question_id=${row.question_id}. Use list_mistakes with those exact IDs, verify against course sources, diagnose cautiously and guide me one question at a time. Do not mark it reviewed automatically.`);
    } catch (err) { setError(err instanceof Error ? err.message : "Could not save status."); }
    finally { pending.current = false; setSaving(false); }
  }
  return <div className="study-panel-body">
    <p className="study-summary">Each missed attempt has its own review status. Flashcard Again/Hard ratings and graded Assessment answers below full marks are included. Ungraded answers are excluded.</p>
    <label>Source <select aria-label="Mistake source" value={source} disabled={saving} onChange={event => { setSource(event.target.value); setOffset(0); }}>
      <option value="all">All sources</option><option value="flashcard">Flashcards</option><option value="quiz">Quiz</option><option value="assessment">Assessment</option>
    </select></label>
    {error && <div role="alert">{error} <button onClick={() => setRetry(value => value + 1)}>Retry</button></div>}
    {!page && !error && <p role="status">Loading mistakes&hellip;</p>}
    {page && !page.items.length && <p>No recorded mistakes for this source yet.</p>}
    <div className="study-review-history">{page?.items.map(row => <article key={key(row)}>
      <strong>{label[row.source]} &middot; {row.concept_name}</strong>
      <time dateTime={row.created_at}>{new Date(row.created_at).toLocaleString()}</time>
      <p>{String(row.payload.question ?? row.payload.statement ?? row.payload.front ?? "Question")}</p>
      <p>{row.source === "flashcard" ? "Self-rating" : "Your answer"}: {displayAnswer(row)}</p>
      {row.marking && <p>Score: {row.marking.awarded} / {row.marking.total}</p>}
      <details><summary>Answer / explanation</summary>
        <p>{String(row.payload.back ?? (Array.isArray(row.payload.options) ? row.payload.options[Number(row.payload.answer)] : row.payload.answer) ?? row.payload.model_answer ?? "See feedback")}</p>
        <p>{String(row.marking?.feedback ?? row.payload.explanation ?? "")}</p>
      </details>
      <label>Review status <select aria-label={`Review status ${key(row)}`} value={row.review_status} disabled={saving}
        onChange={event => void update(row, event.target.value as Status)}>
        <option value="not_reviewed">Not reviewed</option><option value="in_progress">In progress</option><option value="reviewed">Reviewed</option>
      </select></label>
      {row.reviewed_updated_at && <small>Updated: {new Date(row.reviewed_updated_at).toLocaleString()}</small>}
      {onReview && <button type="button" disabled={saving || reviewBusy} onClick={() => void update(row, "in_progress", true)}>Review this mistake</button>}
    </article>)}</div>
    <div className="study-actions">
      {offset > 0 && <button disabled={saving} onClick={() => setOffset(value => Math.max(0, value - 20))}>Previous page</button>}
      {page?.next_offset != null && <button disabled={saving} onClick={() => setOffset(page.next_offset!)}>Next page</button>}
    </div>
  </div>;
}
