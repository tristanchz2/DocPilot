import React from "react";
import type { Concept, ConceptChunk, ConceptProgress, ConceptReview, DocumentResponse, StudySource } from "../../types";
import { apiRequest } from "../../api/client";
import { CloseSvg } from "../common/Icons";
import { useEscapeKey } from "../../hooks/useEscapeKey";
import { SourceNote } from "../study/SourceNote";
import { StudyPanel } from "../study/StudyPanel";
import { masteryBand, masteryLabel } from "./layout";

export function ConceptDrawer({
  projectId,
  concept,
  progress,
  documents,
  onClose,
  onActivity,
  onOpenSettings,
}: {
  projectId: number;
  concept: Concept;
  progress?: ConceptProgress;
  documents: DocumentResponse[];
  onClose: () => void;
  onActivity?: () => void;
  onOpenSettings?: () => void;
}) {
  const [sources, setSources] = React.useState<StudySource[] | null>(null);
  const [error, setError] = React.useState("");
  const [review, setReview] = React.useState<ConceptReview | null>(null);
  const [reviewing, setReviewing] = React.useState(false);
  const [reviewError, setReviewError] = React.useState("");
  useEscapeKey(onClose);

  React.useEffect(() => {
    let cancelled = false;
    setSources(null);
    setError("");
    setReview(null);
    setReviewError("");
    apiRequest<ConceptChunk[]>(`/api/projects/${projectId}/concepts/${concept.id}/chunks`)
      .then((chunks) => {
        if (cancelled) return;
        setSources(
          chunks.map((chunk) => ({
            chunk_id: chunk.id,
            document_id: chunk.document_id,
            filename: chunk.filename,
            chunk_index: chunk.chunk_index,
            content: chunk.content,
          }))
        );
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load the passages.");
      });
    apiRequest<ConceptReview>(`/api/projects/${projectId}/study/concepts/${concept.id}/review`)
      .then((loaded) => {
        if (!cancelled) setReview(loaded);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [projectId, concept.id]);

  async function explain() {
    setReviewing(true);
    setReviewError("");
    try {
      setReview(
        await apiRequest<ConceptReview>(`/api/projects/${projectId}/study/concepts/${concept.id}/review`, {
          method: "POST",
          body: JSON.stringify({ force: Boolean(review) }),
        })
      );
    } catch (err) {
      setReviewError(err instanceof Error ? err.message : "Couldn't explain the mistakes.");
    } finally {
      setReviewing(false);
    }
  }

  const band = masteryBand(progress?.mastery);
  const files = documents.filter((document) => concept.document_ids.includes(document.id)).map((document) => document.filename);
  const wrong = progress ? progress.attempts - progress.correct : 0;
  const stale = review !== null && progress !== undefined && review.based_on !== progress.attempts;

  return (
    <aside className="map-drawer" role="dialog" aria-modal="false" aria-labelledby="map-drawer-title">
      <header className="map-drawer-head">
        <div>
          <h3 id="map-drawer-title">{concept.name}</h3>
          <div className="map-drawer-meta">
            <span className={`map-mastery ${band}`}>
              {masteryLabel(band)}
              {progress?.mastery !== null && progress?.mastery !== undefined && <b>{Math.round(progress.mastery * 100)}%</b>}
            </span>
            <span>
              {progress?.attempts
                ? `${progress.correct} of ${progress.attempts} answer${progress.attempts === 1 ? "" : "s"} right`
                : "No answers yet"}
            </span>
          </div>
        </div>
        <button type="button" className="map-drawer-close" onClick={onClose} aria-label="Close">
          <CloseSvg />
        </button>
      </header>
      <div className="map-drawer-body">
        {concept.description && <p className="map-drawer-description">{concept.description}</p>}
        <p className="map-drawer-files">
          Appears in {files.join(", ")} · {concept.chunk_count} passage{concept.chunk_count === 1 ? "" : "s"}
        </p>
        {error && <div className="study-error" role="alert">{error}</div>}
        {sources && sources.length > 0 && <SourceNote sources={sources} />}
        {(wrong > 0 || review) && (
          <section className="map-review" aria-label="Where you go wrong">
            <div className="map-review-head">
              <h4>Where you go wrong</h4>
              <button type="button" className="study-secondary" onClick={explain} disabled={reviewing || wrong === 0}>
                {reviewing ? "Thinking…" : review ? (stale ? "Update the explanation" : "Explain again") : "Explain my mistakes"}
              </button>
            </div>
            {review ? (
              review.text
                .split(/\n+/)
                .filter((paragraph) => paragraph.trim())
                .map((paragraph, index) => <p key={index}>{paragraph}</p>)
            ) : (
              <p className="map-review-hint">
                {wrong} wrong answer{wrong === 1 ? "" : "s"} so far. Ask for the pattern behind them, checked against the passages.
              </p>
            )}
            {stale && <p className="map-review-hint">Based on {review?.based_on} answers; you have {progress?.attempts} now.</p>}
            {reviewError && <div className="study-error" role="alert">{reviewError}</div>}
          </section>
        )}
        <StudyPanel projectId={projectId} conceptId={concept.id} embedded onActivity={onActivity} onOpenSettings={onOpenSettings} />
      </div>
    </aside>
  );
}
