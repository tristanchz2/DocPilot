import React from "react";
import type { Concept, ConceptChunk, ConceptProgress, DocumentResponse, StudySource } from "../../types";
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
  useEscapeKey(onClose);

  React.useEffect(() => {
    let cancelled = false;
    setSources(null);
    setError("");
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
    return () => {
      cancelled = true;
    };
  }, [projectId, concept.id]);

  const band = masteryBand(progress?.mastery);
  const files = documents.filter((document) => concept.document_ids.includes(document.id)).map((document) => document.filename);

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
        <StudyPanel projectId={projectId} conceptId={concept.id} embedded onActivity={onActivity} onOpenSettings={onOpenSettings} />
      </div>
    </aside>
  );
}
