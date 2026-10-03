import React from "react";

export function PanelHeader({ title, action }: { title: string; action?: string }) {
  return (
    <header className="panel-header">
      <h2>{title}</h2>
      {action && <button aria-label="More actions">{action}</button>}
    </header>
  );
}
