import React from "react";
import type { ChatSource } from "../../types";

export function SourcesAccordion({ sources }: { sources: ChatSource[] }) {
  const [expanded, setExpanded] = React.useState(false);
  if (!sources || sources.length === 0) return null;

  return (
    <div className="chat-sources-accordion">
      <button
        type="button"
        className="chat-sources-toggle"
        onClick={() => setExpanded(!expanded)}
      >
        <span>📚 {sources.length} Cited Source{sources.length === 1 ? "" : "s"}</span>
        <span className="sources-chevron">{expanded ? "▲" : "▼"}</span>
      </button>
      {expanded && (
        <div className="chat-sources-list">
          {sources.map((s, idx) => (
            <div className="chat-source-item" key={idx}>
              <div className="source-item-header">
                <strong>📄 {s.filename}</strong>
                <span className="source-chunk-tag">
                  Chunk #{s.chunk_index} · Score {s.score}
                </span>
              </div>
              <p className="source-item-content">{s.content}</p>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
