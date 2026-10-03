import React from "react";

export function AgentCard({
  index,
  title,
  description,
  symbol,
}: {
  index: string;
  title: string;
  description: string;
  symbol: string;
}) {
  return (
    <article className="agent-card">
      <span className="agent-symbol">
        {symbol}
        <i />
      </span>
      <div>
        <span className="agent-index">{index}</span>
        <h3>{title}</h3>
        <p>{description}</p>
      </div>
      <span className="agent-arrow" aria-hidden="true">
        {"\u2197"}
      </span>
    </article>
  );
}
