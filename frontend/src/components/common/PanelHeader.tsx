import React from "react";

export function PanelHeader({ title, action, children }: { title: string; action?: string; children?: React.ReactNode }) {
  return (
    <header className="panel-header">
      <h2>{title}</h2>
      {children}
      {action && <button aria-label="More actions">{action}</button>}
    </header>
  );
}
