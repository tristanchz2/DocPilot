import React from "react";
import type { Expert } from "../../types";
import { EXPERTS } from "../../experts";
import { PanelHeader } from "../common/PanelHeader";

export function ExpertPlaceholder({ expert }: { expert: Expert }) {
  const profile = EXPERTS[expert];
  return (
    <section className="project-panel studio-panel expert-panel" aria-label={profile.label}>
      <PanelHeader title={profile.label}>
        <span className="expert-status">In development</span>
      </PanelHeader>
      <div className="expert-panel-body">
        <span className={`expert-mark ${expert}`} aria-hidden="true">
          {profile.initial}
        </span>
        <h3>{profile.tagline}</h3>
        <p>{profile.note}</p>
        <ul className="expert-roadmap" aria-label="Planned">
          {profile.coming.map((line) => (
            <li key={line}>{line}</li>
          ))}
        </ul>
      </div>
    </section>
  );
}
