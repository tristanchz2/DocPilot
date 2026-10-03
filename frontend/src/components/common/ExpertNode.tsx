import React from "react";

export function ExpertNode({
  kind,
  title,
  description,
}: {
  kind: "academic" | "requirement" | "enterprise";
  title: string;
  description: string;
}) {
  return (
    <div className={`expert-node expert-${kind}`}>
      <span className="expert-avatar" />
      <div>
        <strong>{title}</strong>
        <p>{description}</p>
      </div>
    </div>
  );
}
