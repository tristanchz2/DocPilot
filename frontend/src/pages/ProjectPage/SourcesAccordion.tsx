import React from "react";
import type { ChatAnswerPath, ChatSource } from "../../types";
import { ChevronSvg, DocumentSvg } from "../../components/common/Icons";

export function SourcesAccordion({ sources, answerPath }: { sources: ChatSource[]; answerPath?: ChatAnswerPath | null }) {
  const [expanded, setExpanded] = React.useState(false);
  const fulltext = answerPath === "fulltext_direct" || answerPath === "fulltext_hierarchical";
  if ((!sources || sources.length === 0) && !fulltext) return null;

  return (
    <div className="chat-sources">
      {fulltext && (
        <div className="chat-sources-note">
          <DocumentSvg />
          Answered based on the full document.
        </div>
      )}
      {sources?.length > 0 && <>
      <button type="button" className="chat-sources-toggle" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
        <DocumentSvg />
        {sources.length} source{sources.length === 1 ? "" : "s"}
        <ChevronSvg direction="down" />
      </button>
      {expanded && (
        <ul className="chat-sources-list">
          {sources.map((source, index) => (
            <li key={index}>
              <div className="source-item-header">
                <strong>{source.filename}</strong>
                <span className="source-chunk-tag">
                  Chunk #{source.chunk_index}
                  {typeof source.score === "number" ? ` · retrieval score ${source.score.toFixed(4)}` : " · not retrieval-scored"}
                </span>
              </div>
              <p className="source-item-content">{source.content}</p>
            </li>
          ))}
        </ul>
      )}
      </>}
    </div>
  );
}
