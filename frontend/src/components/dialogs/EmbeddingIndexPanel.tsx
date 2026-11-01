import React from "react";
import { apiRequest } from "../../api/client";

type IndexStatus = {
  total_chunks: number;
  configured_model_chunks: number;
  reindex_required: boolean;
};

export function EmbeddingIndexPanel({ projectId, documentId }: { projectId: number; documentId: number }) {
  const path = `/api/projects/${projectId}/documents/${documentId}/embedding-index`;
  const [status, setStatus] = React.useState<IndexStatus | null>(null);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [message, setMessage] = React.useState("");

  React.useEffect(() => {
    let cancelled = false;
    setStatus(null);
    setError("");
    setMessage("");
    apiRequest<IndexStatus>(path).then(value => {
      if (!cancelled) setStatus(value);
    }).catch(err => {
      if (!cancelled) setError(err instanceof Error ? err.message : "Unable to check the index.");
    });
    return () => { cancelled = true; };
  }, [path]);

  async function refreshStatus() {
    setError("");
    try {
      setStatus(await apiRequest<IndexStatus>(path));
    } catch (err) {
      setStatus(null);
      setError(`Unable to refresh index status. ${err instanceof Error ? err.message : "Please try again."}`);
    }
  }

  async function rebuild() {
    if (busy) return;
    setBusy(true);
    setError("");
    setMessage("");
    try {
      await apiRequest(path + "/rebuild", { method: "POST" });
      setMessage("Index rebuilt successfully.");
      await refreshStatus();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Unable to rebuild the index. Check its status before retrying.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="embedding-index-panel" aria-label="Search index">
      <strong>Search index</strong>
      <p role="status">
        {busy ? "Rebuilding the index…" : status
          ? status.total_chunks === 0 ? "No chunks to index."
            : status.reindex_required
              ? `${status.configured_model_chunks} of ${status.total_chunks} chunks match your current embedding settings. Rebuild to update the index.`
              : "All chunks match your current embedding settings."
          : error ? "Index status unavailable." : "Checking index…"}
      </p>
      <p>Rebuilding uses your configured embedding model and saved summaries. It may take a few minutes.</p>
      {message && <p role="status">{message}</p>}
      {error && <p role="alert">{error}</p>}
      {!status && error && <button type="button" className="pipeline-retry-btn" disabled={busy} onClick={refreshStatus}>Refresh status</button>}
      <button type="button" className="pipeline-retry-btn" disabled={busy || !status || status.total_chunks === 0} onClick={rebuild}>
        {busy ? "Rebuilding…" : "Rebuild index"}
      </button>
    </section>
  );
}
