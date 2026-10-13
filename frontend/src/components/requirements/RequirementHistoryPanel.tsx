import React from "react";
import type { RequirementVersion, RequirementVersionDetail, VersionLinkChange, VersionRow } from "../../types";
import { apiRequest } from "../../api/client";
import { SparkSvg } from "../common/Icons";
import { KIND_LABELS, RELATION_VERBS } from "./requirementLayout";
import { formatWhen, wordDiff } from "./requirementHistory";

type Mode = "changes" | "requirements";

const SUPERSEDED = "Superseded";

const FIELD_LABELS: Record<string, string> = { text: "wording", kind: "kind", feature: "feature", priority: "priority" };
const DECISIONS: Record<string, string> = {
  keep_source: "kept the first",
  keep_target: "kept the second",
  both: "both apply",
  dismissed: "dismissed",
};

function kindLabel(kind: string): string {
  return KIND_LABELS[kind as keyof typeof KIND_LABELS] ?? kind;
}

function Row({ row, mark }: { row: VersionRow; mark?: string }) {
  return (
    <li className={`rhist-row ${mark ?? ""}`}>
      <span className={`req-kind ${row.kind}`}>{kindLabel(row.kind)}</span>
      {row.code && <code className="req-code">{row.code}</code>}
      <span className="rhist-row-title">{row.title}</span>
      <small>{row.source === "note" ? "note" : row.filename}</small>
      {mark && <em>{mark}</em>}
    </li>
  );
}

function LinkChange({ link, decision }: { link: VersionLinkChange; decision?: boolean }) {
  return (
    <li className={`rhist-link ${link.relation}`}>
      <span className={`req-relation ${link.relation}`}>{RELATION_VERBS[link.relation as keyof typeof RELATION_VERBS] ?? link.relation}</span>
      <b>{link.a}</b> · <b>{link.b}</b>
      {decision && link.resolution && <span className="rhist-decision">{DECISIONS[link.resolution] ?? link.resolution}</span>}
      {(decision ? link.note : link.explanation) && <p>{decision ? link.note : link.explanation}</p>}
    </li>
  );
}

export function RequirementHistoryPanel({ projectId, title }: { projectId: number; title: string }) {
  const [versions, setVersions] = React.useState<RequirementVersion[]>([]);
  const [selected, setSelected] = React.useState<number | null>(null);
  const [detail, setDetail] = React.useState<RequirementVersionDetail | null>(null);
  const [mode, setMode] = React.useState<Mode>("changes");
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    apiRequest<RequirementVersion[]>(`/api/projects/${projectId}/requirements/versions`)
      .then((loaded) => {
        if (cancelled) return;
        setVersions(loaded);
        setSelected((current) => current ?? loaded[0]?.id ?? null);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load the history.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [projectId]);

  React.useEffect(() => {
    if (selected === null) return;
    let cancelled = false;
    apiRequest<RequirementVersionDetail>(`/api/projects/${projectId}/requirements/versions/${selected}`)
      .then((loaded) => {
        if (!cancelled) setDetail(loaded);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load that version.");
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, selected]);

  const latest = versions[0];
  const current = detail && detail.id === selected ? detail : null;
  const diff = current?.diff;
  const changedCodes = new Set((diff?.changed ?? []).map((change) => `${change.filename}|${change.code || change.title}`));
  const addedCodes = new Set((diff?.added ?? []).map((row) => `${row.filename}|${row.code || row.title}`));
  const groups = current
    ? [...current.requirements.reduce((map, row) => {
        const key = row.status === "superseded" ? SUPERSEDED : row.source === "note" ? "Your notes" : row.filename;
        map.set(key, [...(map.get(key) ?? []), row]);
        return map;
      }, new Map<string, RequirementVersionDetail["requirements"]>()).entries()].sort((a, b) => Number(a[0] === SUPERSEDED) - Number(b[0] === SUPERSEDED))
    : [];
  const hasChanges = diff ? Object.values(diff).some((entries) => entries.length > 0) : false;

  return (
    <section className="project-panel map-panel rhist-panel">
      <div className="map-toolbar">
        <div className="map-summary">
          <strong>History</strong>
          <span>
            {loading ? "Loading…" : versions.length ? `${versions.length} version${versions.length === 1 ? "" : "s"} · ${latest.counts.requirements} requirement${latest.counts.requirements === 1 ? "" : "s"} now` : "No versions yet"}
          </span>
        </div>
        <div className="map-controls">
          <div className="study-tabs" role="tablist" aria-label="Version view">
            <button type="button" role="tab" aria-selected={mode === "changes"} onClick={() => setMode("changes")}>
              Changes
            </button>
            <button type="button" role="tab" aria-selected={mode === "requirements"} onClick={() => setMode("requirements")}>
              Requirements
            </button>
          </div>
        </div>
      </div>
      {error && (
        <div className="study-error map-error" role="alert">
          {error}
        </div>
      )}
      <div className="rhist-stage">
        {!loading && !versions.length ? (
          <div className="studio-empty map-empty">
            <span>
              <SparkSvg />
            </span>
            <strong>No history yet</strong>
            <p>Every change to the requirement set — a file analysed or removed, a note, a decision — becomes a version here, with what it changed.</p>
          </div>
        ) : (
          <>
            <aside className="rhist-timeline" aria-label="Versions">
              <ol>
                {versions.map((version, index) => (
                  <li key={version.id} className={`${version.id === selected ? "selected" : ""} ${index === 0 ? "latest" : ""}`}>
                    <button type="button" aria-current={version.id === selected ? "true" : undefined} onClick={() => setSelected(version.id)}>
                      <i className={`rhist-dot ${version.trigger}`} aria-hidden="true" />
                      <span className="rhist-when">
                        {formatWhen(version.created_at)}
                        {index === 0 && <b>current</b>}
                      </span>
                      <strong>{version.label}</strong>
                      <span className="rhist-chips">
                        {version.counts.added > 0 && <em className="added">+{version.counts.added}</em>}
                        {version.counts.removed > 0 && <em className="removed">−{version.counts.removed}</em>}
                        {version.counts.changed > 0 && <em className="changed">~{version.counts.changed}</em>}
                        {version.counts.links_added > 0 && <em className="links">{version.counts.links_added} relation{version.counts.links_added === 1 ? "" : "s"}</em>}
                        {version.counts.decided > 0 && <em className="decided">{version.counts.decided} decision{version.counts.decided === 1 ? "" : "s"}</em>}
                        <em className="total">{version.counts.requirements} in total</em>
                      </span>
                    </button>
                  </li>
                ))}
              </ol>
            </aside>
            <div className="rhist-detail" aria-label={current ? `Version ${current.number}` : "Version"}>
              {!current ? (
                <p className="study-summary">Loading version…</p>
              ) : (
                <>
                  <header className="rhist-head">
                    <h3>
                      Version {current.number}
                      {latest && current.id === latest.id && <span className="rhist-current">current</span>}
                    </h3>
                    <p>
                      {current.label} · {formatWhen(current.created_at)} · {current.counts.requirements} requirement{current.counts.requirements === 1 ? "" : "s"}
                      {current.counts.superseded > 0 ? ` · ${current.counts.superseded} superseded` : ""} · {title}
                    </p>
                  </header>
                  {mode === "changes" ? (
                    !hasChanges ? (
                      <p className="study-summary">Nothing changed in this version.</p>
                    ) : (
                      <div className="rhist-sections">
                        {current.number === 1 && diff && diff.added.length > 0 && (
                          <p className="study-summary">First version: {diff.added.length} requirement{diff.added.length === 1 ? "" : "s"} captured.</p>
                        )}
                        {diff && diff.added.length > 0 && (
                          <section aria-label="Added">
                            <h4>
                              Added <b>{diff.added.length}</b>
                            </h4>
                            <ul className="rhist-rows">
                              {diff.added.map((row, index) => (
                                <Row key={`${row.filename}-${row.code}-${index}`} row={row} mark="new" />
                              ))}
                            </ul>
                          </section>
                        )}
                        {diff && diff.removed.length > 0 && (
                          <section aria-label="Removed">
                            <h4>
                              Removed <b>{diff.removed.length}</b>
                            </h4>
                            <ul className="rhist-rows">
                              {diff.removed.map((row, index) => (
                                <Row key={`${row.filename}-${row.code}-${index}`} row={row} mark="removed" />
                              ))}
                            </ul>
                          </section>
                        )}
                        {diff && diff.changed.length > 0 && (
                          <section aria-label="Changed">
                            <h4>
                              Changed <b>{diff.changed.length}</b>
                            </h4>
                            <ul className="rhist-changes">
                              {diff.changed.map((change, index) => (
                                <li key={`${change.filename}-${change.code}-${index}`}>
                                  <div className="rhist-change-head">
                                    {change.code && <code className="req-code">{change.code}</code>}
                                    <strong>{change.title}</strong>
                                    <small>
                                      {change.filename} · {change.fields.map((field) => FIELD_LABELS[field] ?? field).join(", ")}
                                    </small>
                                  </div>
                                  {change.fields.includes("text") && (
                                    <p className="rhist-diff">
                                      {wordDiff(change.before.text, change.after.text).map((token, position) =>
                                        token.kind === "same" ? (
                                          <React.Fragment key={position}>{token.text}</React.Fragment>
                                        ) : token.kind === "added" ? (
                                          <ins key={position}>{token.text}</ins>
                                        ) : (
                                          <del key={position}>{token.text}</del>
                                        )
                                      )}
                                    </p>
                                  )}
                                  {change.fields
                                    .filter((field) => field !== "text")
                                    .map((field) => (
                                      <p className="rhist-field" key={field}>
                                        <span>{FIELD_LABELS[field] ?? field}</span>
                                        <del>{field === "kind" ? kindLabel(change.before[field]) : change.before[field] || "—"}</del>
                                        <ins>{field === "kind" ? kindLabel(change.after[field]) : change.after[field] || "—"}</ins>
                                      </p>
                                    ))}
                                </li>
                              ))}
                            </ul>
                          </section>
                        )}
                        {diff && diff.links_added.length > 0 && (
                          <section aria-label="New relations">
                            <h4>
                              New relations <b>{diff.links_added.length}</b>
                            </h4>
                            <ul className="rhist-links">
                              {diff.links_added.map((link, index) => (
                                <LinkChange key={index} link={link} />
                              ))}
                            </ul>
                          </section>
                        )}
                        {diff && diff.decided.length > 0 && (
                          <section aria-label="Decisions">
                            <h4>
                              Decisions <b>{diff.decided.length}</b>
                            </h4>
                            <ul className="rhist-links">
                              {diff.decided.map((link, index) => (
                                <LinkChange key={index} link={link} decision />
                              ))}
                            </ul>
                          </section>
                        )}
                        {diff && diff.superseded.length > 0 && (
                          <section aria-label="Superseded">
                            <h4>
                              Superseded <b>{diff.superseded.length}</b>
                            </h4>
                            <p className="rhist-note">Set aside by a decision. Reopen the decision under Conflicts to bring one back.</p>
                            <ul className="rhist-rows">
                              {diff.superseded.map((row, index) => (
                                <Row key={`${row.filename}-${row.code}-${index}`} row={row} mark="superseded" />
                              ))}
                            </ul>
                          </section>
                        )}
                        {diff && diff.reinstated.length > 0 && (
                          <section aria-label="Reinstated">
                            <h4>
                              Reinstated <b>{diff.reinstated.length}</b>
                            </h4>
                            <ul className="rhist-rows">
                              {diff.reinstated.map((row, index) => (
                                <Row key={`${row.filename}-${row.code}-${index}`} row={row} mark="reinstated" />
                              ))}
                            </ul>
                          </section>
                        )}
                        {diff && diff.reopened.length > 0 && (
                          <section aria-label="Reopened">
                            <h4>
                              Reopened <b>{diff.reopened.length}</b>
                            </h4>
                            <ul className="rhist-links">
                              {diff.reopened.map((link, index) => (
                                <LinkChange key={index} link={link} />
                              ))}
                            </ul>
                          </section>
                        )}
                        {diff && diff.links_removed.length > 0 && (
                          <section aria-label="Relations removed">
                            <h4>
                              Relations removed <b>{diff.links_removed.length}</b>
                            </h4>
                            <ul className="rhist-links">
                              {diff.links_removed.map((link, index) => (
                                <LinkChange key={index} link={link} />
                              ))}
                            </ul>
                          </section>
                        )}
                      </div>
                    )
                  ) : (
                    <div className="rhist-sections">
                      {groups.map(([name, rows]) => (
                        <section key={name} aria-label={name}>
                          <h4>
                            {name} <b>{rows.length}</b>
                          </h4>
                          <ul className="rhist-rows">
                            {rows.map((row) => {
                              const key = `${row.source === "note" ? "" : row.filename}|${row.code || row.title}`;
                              const mark = row.status === "superseded" ? "superseded" : addedCodes.has(key) ? "new" : changedCodes.has(key) ? "changed" : undefined;
                              return <Row key={row.id} row={row} mark={mark} />;
                            })}
                          </ul>
                        </section>
                      ))}
                    </div>
                  )}
                </>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
}
