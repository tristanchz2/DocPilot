import React from "react";
import type {
  ProjectSource,
  ChunkResponse,
  DocumentResponse,
  DocumentChunkResponse,
} from "../../types";
import { apiRequest } from "../../api/client";
import { EmbeddingIndexPanel } from "./EmbeddingIndexPanel";
import { useEscapeKey } from "../../hooks/useEscapeKey";
import { GearSvg, CloseSvg, CheckSvg, LoaderSvg, AlertSvg } from "../common/Icons";

const STAGES = [
  { key: "preprocessing", label: "Preprocessing", desc: "Format & Markdown Conversion" },
  { key: "chunking", label: "Chunking", desc: "Adaptive Splitting" },
  { key: "summary", label: "Summary", desc: "LLM Document Summary" },
  { key: "embedding", label: "Embedding", desc: "Vector Generation" },
  { key: "analysis", label: "Analysis", desc: "Concept or Requirement Extraction" },
];

const STAGE_ORDER: Record<string, number> = {
  preprocessing: 0,
  chunking: 1,
  summary: 2,
  embedding: 3,
  concepts: 4,
  requirements: 4,
  completed: 5,
};

export function ChunkViewerDialog({
  file,
  projectId,
  onClose,
  onOpenSettings,
  onRetry,
  retrying = false,
}: {
  file: ProjectSource;
  projectId?: number;
  onClose: () => void;
  onOpenSettings?: () => void;
  onRetry?: () => void;
  retrying?: boolean;
}) {
  const isMd =
    file.name.toLowerCase().endsWith(".md") ||
    file.name.toLowerCase().endsWith(".markdown") ||
    file.name.toLowerCase().endsWith(".txt");
  const [docStatus, setDocStatus] = React.useState<string>(
    file.status || (file.id < 0 ? "processing" : "ready")
  );
  const [currentStage, setCurrentStage] = React.useState<string>(
    file.processing_stage || "preprocessing"
  );
  const [errorMsg, setErrorMsg] = React.useState<string>(file.error_message || "");
  const [isProcessing, setIsProcessing] = React.useState(
    docStatus === "processing" || file.id < 0
  );
  const [unsupported, setUnsupported] = React.useState(!projectId && !isMd);
  const [loading, setLoading] = React.useState(
    !isProcessing && docStatus !== "failed" && (Boolean(projectId) || isMd)
  );
  const [error, setError] = React.useState(
    docStatus === "failed" ? file.error_message || "Document processing failed." : ""
  );
  const [chunkResult, setChunkResult] = React.useState<ChunkResponse | null>(null);
  const [savedDocumentId, setSavedDocumentId] = React.useState<number | null>(null);

  useEscapeKey(onClose);

  React.useEffect(() => {
    setSavedDocumentId(null);
    let cancelled = false;
    let pollTimer: ReturnType<typeof setTimeout> | null = null;

    async function fallbackChunking() {
      if (cancelled) return;
      if (!isMd) {
        setIsProcessing(false);
        setLoading(false);
        setUnsupported(true);
        return;
      }
      setIsProcessing(false);
      setLoading(true);
      setError("");
      try {
        let content = file.content;
        if (!content && file.file) {
          content = await file.file.text();
        }
        if (!content) {
          content = `# ${file.name}\n\nDocument content for ${file.name}.`;
        }
        const data = await apiRequest<ChunkResponse>("/api/chunking", {
          method: "POST",
          body: JSON.stringify({
            filename: file.name,
            content,
            chunk_size: 512,
          }),
        });
        if (!cancelled) {
          setChunkResult(data);
        }
      } catch (err) {
        if (!cancelled) {
          setError(err instanceof Error ? err.message : "Failed to generate chunks.");
        }
      } finally {
        if (!cancelled) {
          setLoading(false);
        }
      }
    }

    async function checkAndLoad() {
      if (!projectId || projectId === 0) {
        await fallbackChunking();
        return;
      }

      let docId = file.id;
      if (docId < 0) {
        setIsProcessing(true);
        setDocStatus("processing");
        try {
          const docs = await apiRequest<DocumentResponse[]>(`/api/projects/${projectId}/documents`);
          const found = docs.find((d) => d.filename === file.name);
          if (found) {
            docId = found.id;
          } else {
            if (!cancelled) {
              pollTimer = setTimeout(checkAndLoad, 1000);
            }
            return;
          }
        } catch {
          if (!cancelled) {
            pollTimer = setTimeout(checkAndLoad, 1200);
          }
          return;
        }
      }

      try {
        const doc = await apiRequest<DocumentResponse>(`/api/projects/${projectId}/documents/${docId}`);
        if (cancelled) return;

        if (doc.status === "processing") {
          setIsProcessing(true);
          setDocStatus("processing");
          setCurrentStage(doc.processing_stage || "preprocessing");
          setErrorMsg("");
          setError("");
          pollTimer = setTimeout(checkAndLoad, 1000);
          return;
        }

        if (doc.status === "failed") {
          setIsProcessing(false);
          setLoading(false);
          setDocStatus("failed");
          setCurrentStage(doc.processing_stage || "preprocessing");
          setErrorMsg(doc.error_message || "Document processing failed.");
          setError(doc.error_message || "Document processing failed.");
          return;
        }

        // Ready! Load saved chunks from backend
        setIsProcessing(false);
        setDocStatus("ready");
        setCurrentStage("completed");
        setErrorMsg("");
        setError("");
        setLoading(true);
        const savedChunks = await apiRequest<DocumentChunkResponse[]>(
          `/api/projects/${projectId}/documents/${docId}/chunks`
        );
        if (cancelled) return;

        setChunkResult({
          success: true,
          filename: file.name,
          total_chunks: savedChunks.length,
          total_characters: savedChunks.reduce((acc, c) => acc + c.content.length, 0),
          chunks: savedChunks.map((c) => ({
            index: c.chunk_index,
            text: c.content,
            token_count: c.token_count,
            start_index: 0,
            end_index: c.content.length,
          })),
        });
        setSavedDocumentId(docId);
        setLoading(false);
      } catch (err) {
        if (cancelled) return;
        setIsProcessing(false);
        setLoading(false);
        setError(err instanceof Error ? err.message : "Couldn't load the chunks for this file.");
      }
    }

    checkAndLoad();

    return () => {
      cancelled = true;
      if (pollTimer) clearTimeout(pollTimer);
    };
  }, [file, isMd, projectId]);

  return (
    <div
      className="dialog-backdrop"
      role="presentation"
      onMouseDown={onClose}
      onClick={onClose}
    >
      <section
        className="chunk-viewer-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="chunk-dialog-title"
        onMouseDown={(e) => e.stopPropagation()}
        onClick={(e) => e.stopPropagation()}
      >
        <header className="chunk-viewer-header">
          <div className="chunk-viewer-meta">
            <h2 id="chunk-dialog-title" title={file.name}>
              {file.name}
            </h2>
            <small>
              {docStatus === "failed" ? (
                <span className="fs-status-pill failed" style={{ marginLeft: 0 }}>
                  <span className="fs-status-dot failed" /> Failed at {STAGES[STAGE_ORDER[currentStage] ?? 0]?.label}
                </span>
              ) : isProcessing ? (
                <span className="fs-status-pill processing" style={{ marginLeft: 0 }}>
                  <span className="fs-status-dot" />{" "}
                  {currentStage === "chunking"
                    ? "Chunking..."
                    : currentStage === "summary"
                    ? "Summarizing..."
                    : currentStage === "embedding"
                    ? "Embedding vectors..."
                    : currentStage === "concepts"
                    ? "Extracting concepts..."
                    : currentStage === "requirements"
                    ? "Extracting requirements..."
                    : "Preprocessing..."}
                </span>
              ) : (
                file.meta
              )}
            </small>
          </div>
          <button className="dialog-close" onClick={onClose} aria-label="Close">
            <CloseSvg />
          </button>
        </header>

        <div className="chunk-viewer-body">
          {projectId && savedDocumentId && docStatus === "ready" && !loading && !error ? (
            <EmbeddingIndexPanel key={`${projectId}:${savedDocumentId}`} projectId={projectId} documentId={savedDocumentId} />
          ) : null}
          {isProcessing || docStatus === "failed" ? (
            <div className="chunk-processing-state" role="status">
              <h3>{docStatus === "failed" ? "Processing Failed" : "Processing Document..."}</h3>
              <p>
                {docStatus === "failed"
                  ? "An error occurred while processing this file. See details below:"
                  : "We are processing your file through the multi-stage knowledge pipeline."}
              </p>

              <div className="pipeline-stepper-box">
                <div className="pipeline-stepper">
                  {STAGES.map((st, idx) => {
                    const currentIndex = STAGE_ORDER[currentStage] ?? 0;
                    const isFailed = docStatus === "failed" && idx === currentIndex;
                    const isCompleted = docStatus === "ready" || idx < currentIndex;
                    const isActive = docStatus === "processing" && idx === currentIndex;

                    const circleClass = isFailed
                      ? "failed"
                      : isCompleted
                      ? "completed"
                      : isActive
                      ? "active"
                      : "pending";

                    const connectorClass =
                      docStatus === "ready" || idx <= currentIndex ? "completed" : "pending";

                    return (
                      <div className="pipeline-step-item" key={st.key}>
                        {idx > 0 && <div className={`pipeline-step-connector ${connectorClass}`} />}
                        <div className={`pipeline-step-circle ${circleClass}`}>
                          {isFailed ? <CloseSvg /> : isCompleted ? <CheckSvg /> : isActive ? <LoaderSvg /> : idx + 1}
                        </div>
                        <div className={`pipeline-step-label ${circleClass}`}>{st.label}</div>
                        <div className="pipeline-step-desc">{st.desc}</div>
                      </div>
                    );
                  })}
                </div>

                {docStatus === "failed" && (
                  <div className="pipeline-alert-failed" role="alert">
                    <div className="pipeline-alert-title">
                      <AlertSvg />
                      <span>Failed at {STAGES[STAGE_ORDER[currentStage] ?? 0]?.label || "Preprocessing"} stage</span>
                    </div>
                    <p className="pipeline-alert-msg">{errorMsg || error || "Document processing failed."}</p>
                    <div className="pipeline-alert-actions">
                      {onRetry && (
                        <button
                          type="button"
                          className="pipeline-retry-btn"
                          onClick={onRetry}
                          disabled={retrying}
                        >
                          {retrying ? "Retrying…" : "Retry"}
                        </button>
                      )}
                      {onOpenSettings &&
                        (currentStage === "summary" ||
                          errorMsg.includes("LLM") ||
                          errorMsg.includes("API Key") ||
                          errorMsg.includes("Ollama")) && (
                          <button
                            type="button"
                            className="pipeline-settings-btn"
                            onClick={() => {
                              onClose();
                              onOpenSettings();
                            }}
                          >
                            <GearSvg /> Configure LLM in Settings
                          </button>
                        )}
                    </div>
                  </div>
                )}
              </div>

              {docStatus === "processing" && (
                <div className="chunk-processing-badge">
                  <span className="chunk-badge-dot" />
                  <span>
                    Current Stage: {STAGES[STAGE_ORDER[currentStage] ?? 0]?.label} —{" "}
                    {STAGES[STAGE_ORDER[currentStage] ?? 0]?.desc}
                  </span>
                </div>
              )}
            </div>
          ) : unsupported ? (
            <div className="chunk-error-banner" role="alert">
              <div className="chunk-error-icon"><AlertSvg /></div>
              <div className="chunk-error-text">
                <h3>Unsupported File Format</h3>
                <p>
                  Preview projects can only chunk <strong>Markdown (.md)</strong> and text (.txt) files.
                </p>
                <p className="chunk-error-sub">
                  “{file.name}” is not a Markdown file. Upload it to a saved project to convert it first.
                </p>
                <button type="button" className="chunk-close-btn" onClick={onClose}>
                  Close
                </button>
              </div>
            </div>
          ) : loading ? (
            <div className="chunk-loading" role="status">
              <div className="chunk-spinner" />
              <p>Analyzing document structure and splitting chunks...</p>
            </div>
          ) : error ? (
            <div className="chunk-error-banner" role="alert">
              <div className="chunk-error-icon"><AlertSvg /></div>
              <div className="chunk-error-text">
                <h3>Chunking Failed</h3>
                <p>{error}</p>
                <button type="button" className="chunk-close-btn" onClick={onClose}>
                  Close
                </button>
              </div>
            </div>
          ) : chunkResult ? (
            chunkResult.chunks.length === 0 ? (
              <div className="chunk-empty">No text chunks were generated for this file.</div>
            ) : (
              <div className="chunk-direct-list">
                {chunkResult.chunks.map((chunk, index) => (
                  <div className="chunk-direct-item" key={chunk.index ?? index}>
                    <div className="chunk-direct-label">Chunk #{index + 1}</div>
                    <pre className="chunk-direct-text">{chunk.text}</pre>
                  </div>
                ))}
              </div>
            )
          ) : null}
        </div>

        <footer className="chunk-viewer-footer">
          <button type="button" className="chunk-footer-close-btn" onClick={onClose}>
            Close
          </button>
        </footer>
      </section>
    </div>
  );
}
