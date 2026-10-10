import React from "react";
import type { StudySource } from "../../types";

export function sourceLabel(source: StudySource) {
  return `${source.filename} · chunk #${source.chunk_index}`;
}

export function SourceNote({ sources }: { sources: StudySource[] }) {
  const [open, setOpen] = React.useState(false);
  if (!sources.length) return null;

  return (
    <div className="study-sources">
      <button
        type="button"
        aria-expanded={open}
        onClick={(event) => {
          event.stopPropagation();
          setOpen(!open);
        }}
      >
        {open ? "Hide source" : `From ${sources.map(sourceLabel).join(", ")}`}
      </button>
      {open &&
        sources.map((source) => (
          <blockquote className="study-passage" key={source.chunk_id}>
            <small>{sourceLabel(source)}</small>
            {source.content}
          </blockquote>
        ))}
    </div>
  );
}
