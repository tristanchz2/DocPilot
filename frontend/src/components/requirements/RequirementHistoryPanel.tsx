import React from "react";
import type { RequirementVersion, RequirementVersionDetail, SnapshotRequirement, VersionDiff, VersionLinkChange, VersionRow } from "../../types";
import { apiRequest } from "../../api/client";
import { CloseSvg, SparkSvg } from "../common/Icons";
import { useAskDialog } from "../../hooks/useAskDialog";
import { KIND_LABELS, RELATION_VERBS } from "./requirementLayout";
import { formatWhen, wordDiff } from "./requirementHistory";
import { describeChanges, usePendingChanges, useRequirementsChanged } from "./usePendingChanges";

type Mode = "changes" | "requirements";

const PENDING = 0;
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

function plural(count: number, word: string): string {
  return `${count} ${word}${count === 1 ? "" : "s"}`;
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

function RowSection({ name, rows, mark, note }: { name: string; rows: VersionRow[]; mark: string; note?: string }) {
  if (!rows.length) return null;
  return (
    <section aria-label={name}>
      <h4>
        {name} <b>{rows.length}</b>
      </h4>
      {note && <p className="rhist-note">{note}</p>}
      <ul className="rhist-rows">
        {rows.map((row, index) => (
          <Row key={`${row.filename}-${row.code}-${index}`} row={row} mark={mark} />
        ))}
      </ul>
    </section>
  );
}

function LinkSection({ name, links, decision }: { name: string; links: VersionLinkChange[]; decision?: boolean }) {
  if (!links.length) return null;
  return (
    <section aria-label={name}>
      <h4>
        {name} <b>{links.length}</b>
      </h4>
      <ul className="rhist-links">
        {links.map((link, index) => (
          <LinkChange key={index} link={link} decision={decision} />
        ))}
      </ul>
    </section>
  );
}

function DiffSections({ diff, first }: { diff: VersionDiff; first: boolean }) {
  const hasChanges = Object.values(diff).some((entries) => entries.length > 0);
  if (!hasChanges) return <p className="study-summary">Nothing changed in this version.</p>;
  return (
    <div className="rhist-sections">
      {first && diff.added.length > 0 && <p className="study-summary">First version: {plural(diff.added.length, "requirement")} captured.</p>}
      <RowSection name="Added" rows={diff.added} mark="new" />
      <RowSection name="Removed" rows={diff.removed} mark="removed" />
      {diff.changed.length > 0 && (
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
      <LinkSection name="New relations" links={diff.links_added} />
      <LinkSection name="Decisions" links={diff.decided} decision />
      <RowSection name="Superseded" rows={diff.superseded} mark="superseded" note="Set aside by a decision. Reopen the decision under Conflicts to bring one back." />
      <RowSection name="Reinstated" rows={diff.reinstated} mark="reinstated" />
      <LinkSection name="Reopened" links={diff.reopened} />
      <LinkSection name="Relations removed" links={diff.links_removed} />
    </div>
  );
}

function RowGroups({ rows, diff }: { rows: SnapshotRequirement[]; diff?: VersionDiff }) {
  const changedCodes = new Set((diff?.changed ?? []).map((change) => `${change.filename}|${change.code || change.title}`));
  const addedCodes = new Set((diff?.added ?? []).map((row) => `${row.filename}|${row.code || row.title}`));
  const groups = [
    ...rows
      .reduce((map, row) => {
        const key = row.status === "superseded" ? SUPERSEDED : row.source === "note" ? "Your notes" : row.filename;
        map.set(key, [...(map.get(key) ?? []), row]);
        return map;
      }, new Map<string, SnapshotRequirement[]>())
      .entries(),
  ].sort((a, b) => Number(a[0] === SUPERSEDED) - Number(b[0] === SUPERSEDED));
  return (
    <div className="rhist-sections">
      {groups.map(([name, entries]) => (
        <section key={name} aria-label={name}>
          <h4>
            {name} <b>{entries.length}</b>
          </h4>
          <ul className="rhist-rows">
            {entries.map((row) => {
              const key = `${row.source === "note" ? "" : row.filename}|${row.code || row.title}`;
              const mark = row.status === "superseded" ? "superseded" : addedCodes.has(key) ? "new" : changedCodes.has(key) ? "changed" : undefined;
              return <Row key={row.id} row={row} mark={mark} />;
            })}
          </ul>
        </section>
      ))}
    </div>
  );
}

export function RequirementHistoryPanel({ projectId, title }: { projectId: number; title: string }) {
  const [versions, setVersions] = React.useState<RequirementVersion[]>([]);
  const [selected, setSelected] = React.useState<number | null>(null);
  const [detail, setDetail] = React.useState<RequirementVersionDetail | null>(null);
  const [mode, setMode] = React.useState<Mode>("changes");
  const [loading, setLoading] = React.useState(true);
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const [saved, setSaved] = React.useState<number | null>(null);
  const { pending, commit, discard } = usePendingChanges(projectId);
  const { confirm, promptFor, dialog } = useAskDialog();

  const loadVersions = React.useCallback(
    async (quiet: boolean) => {
      if (!quiet) setLoading(true);
      try {
        setVersions(await apiRequest<RequirementVersion[]>(`/api/projects/${projectId}/requirements/versions`));
      } catch (err) {
        setError(err instanceof Error ? err.message : "Couldn't load the history.");
      } finally {
        if (!quiet) setLoading(false);
      }
    },
    [projectId]
  );

  React.useEffect(() => {
    loadVersions(false);
  }, [loadVersions]);
  useRequirementsChanged(React.useCallback(() => loadVersions(true), [loadVersions]));

  React.useEffect(() => {
    if (saved === null) return;
    const timer = setTimeout(() => setSaved(null), 2400);
    return () => clearTimeout(timer);
  }, [saved]);

  const latest = versions[0];
  const hasPending = Boolean(pending && pending.total > 0);
  const nowCount = hasPending && pending ? pending.requirements.filter((row) => row.status !== "superseded").length : latest?.counts.requirements ?? 0;
  const effective = selected === PENDING && !hasPending ? latest?.id ?? null : selected ?? (hasPending ? PENDING : latest?.id ?? null);

  React.useEffect(() => {
    if (effective === null || effective === PENDING) return;
    let cancelled = false;
    apiRequest<RequirementVersionDetail>(`/api/projects/${projectId}/requirements/versions/${effective}`)
      .then((loaded) => {
        if (!cancelled) setDetail(loaded);
      })
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load that version.");
      });
    return () => {
      cancelled = true;
    };
  }, [projectId, effective]);

  const showingPending = effective === PENDING && hasPending && pending ? pending : null;
  const current = !showingPending && detail && detail.id === effective ? detail : null;
  const nextNumber = (latest?.number ?? 0) + 1;

  async function commitChanges() {
    if (!pending || !pending.total || busy) return;
    const label = await promptFor({
      kicker: "COMMIT",
      title: `Save ${plural(pending.total, "change")} as version ${nextNumber}?`,
      message: `${describeChanges(pending)}. Everything since ${pending.base ? `version ${pending.base.number}` : "the start"} becomes one version.`,
      confirmLabel: "Commit",
      input: { label: "Label (optional)", defaultValue: "" },
    });
    if (label === null) return;
    setBusy(true);
    setError("");
    try {
      const version = await commit(label.trim());
      setSelected(version.id);
      setSaved(version.id);
      setNotice(`Saved as version ${version.number}.`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't commit the changes.");
    } finally {
      setBusy(false);
    }
  }

  async function undoChanges() {
    if (!pending || !pending.total || busy) return;
    const confirmed = await confirm({
      kicker: "UNDO",
      title: `Undo ${plural(pending.total, "uncommitted change")}?`,
      message: `Decisions and notes go back to ${pending.base ? `version ${pending.base.number}` : "the start"}.${pending.has_file_changes ? " Requirements that came from files stay; remove the file to drop them." : ""}`,
      confirmLabel: "Undo changes",
      danger: true,
    });
    if (!confirmed) return;
    setBusy(true);
    setError("");
    try {
      const next = await discard();
      if (next.warnings.length) setError(next.warnings.join(" "));
      else setNotice(next.total ? `Decisions and notes restored. ${plural(next.total, "file change")} still waiting to be committed.` : "Changes undone.");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't undo the changes.");
    } finally {
      setBusy(false);
    }
  }

  const summary = loading
    ? "Loading…"
    : versions.length || hasPending
    ? [
        plural(versions.length, "version"),
        latest || hasPending ? `${plural(nowCount, "requirement")} now` : "",
        hasPending && pending ? `${pending.total} uncommitted` : "",
      ]
        .filter(Boolean)
        .join(" · ")
    : "No versions yet";

  return (
    <section className="project-panel map-panel rhist-panel">
      <div className="map-toolbar">
        <div className="map-summary">
          <strong>History</strong>
          <span>{summary}</span>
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
      {notice && !error && (
        <div className="study-notice map-error" role="status">
          {notice}
          <button type="button" onClick={() => setNotice("")} aria-label="Dismiss">
            <CloseSvg />
          </button>
        </div>
      )}
      <div className="rhist-stage">
        {!loading && !versions.length && !hasPending ? (
          <div className="studio-empty map-empty">
            <span>
              <SparkSvg />
            </span>
            <strong>No history yet</strong>
            <p>The first analysed file becomes version 1. After that, decisions, notes and new files wait as uncommitted changes until you commit them as the next version.</p>
          </div>
        ) : (
          <>
            <aside className="rhist-timeline" aria-label="Versions">
              <ol>
                {hasPending && pending && (
                  <li className={`pending ${effective === PENDING ? "selected" : ""}`}>
                    <button type="button" aria-current={effective === PENDING ? "true" : undefined} onClick={() => setSelected(PENDING)}>
                      <i className="rhist-dot pending" aria-hidden="true" />
                      <span className="rhist-when">Not committed yet</span>
                      <strong>Uncommitted changes</strong>
                      <span className="rhist-chips">
                        {pending.counts.decisions > 0 && <em className="decided">{plural(pending.counts.decisions, "decision")}</em>}
                        {pending.counts.notes > 0 && <em className="notes">{plural(pending.counts.notes, "note")}</em>}
                        {pending.counts.requirements > 0 && <em className="changed">{pending.counts.requirements} from files</em>}
                        {pending.counts.relations > 0 && <em className="links">{plural(pending.counts.relations, "relation")}</em>}
                      </span>
                    </button>
                  </li>
                )}
                {versions.map((version, index) => (
                  <li key={version.id} className={`${version.id === effective ? "selected" : ""} ${index === 0 ? "latest" : ""} ${version.id === saved ? "saved" : ""}`}>
                    <button type="button" aria-current={version.id === effective ? "true" : undefined} onClick={() => setSelected(version.id)}>
                      <i className={`rhist-dot ${version.trigger}`} aria-hidden="true" />
                      <span className="rhist-when">
                        {formatWhen(version.created_at)}
                        {index === 0 && <b>{hasPending ? "latest" : "current"}</b>}
                      </span>
                      <strong>{version.label}</strong>
                      <span className="rhist-chips">
                        {version.counts.added > 0 && <em className="added">+{version.counts.added}</em>}
                        {version.counts.removed > 0 && <em className="removed">−{version.counts.removed}</em>}
                        {version.counts.changed > 0 && <em className="changed">~{version.counts.changed}</em>}
                        {version.counts.links_added > 0 && <em className="links">{plural(version.counts.links_added, "relation")}</em>}
                        {version.counts.decided > 0 && <em className="decided">{plural(version.counts.decided, "decision")}</em>}
                        <em className="total">{version.counts.requirements} in total</em>
                      </span>
                    </button>
                  </li>
                ))}
              </ol>
            </aside>
            <div className="rhist-detail" aria-label={showingPending ? "Uncommitted changes" : current ? `Version ${current.number}` : "Version"}>
              {showingPending ? (
                <>
                  <header className="rhist-head">
                    <h3>
                      Uncommitted changes
                      <span className="rhist-pending-tag">not saved</span>
                    </h3>
                    <p>
                      {describeChanges(showingPending)} · since {showingPending.base ? `version ${showingPending.base.number} (${showingPending.base.label})` : "the start"} · {title}
                    </p>
                  </header>
                  <div className="rhist-actions">
                    <button type="button" className="primary" onClick={commitChanges} disabled={busy}>
                      Commit as version {nextNumber}…
                    </button>
                    <button type="button" onClick={undoChanges} disabled={busy}>
                      Undo changes
                    </button>
                  </div>
                  {mode === "changes" ? <DiffSections diff={showingPending.diff} first={!showingPending.base} /> : <RowGroups rows={showingPending.requirements} diff={showingPending.diff} />}
                </>
              ) : !current ? (
                <p className="study-summary">Loading version…</p>
              ) : (
                <>
                  <header className="rhist-head">
                    <h3>
                      Version {current.number}
                      {latest && current.id === latest.id && <span className="rhist-current">{hasPending ? "latest" : "current"}</span>}
                    </h3>
                    <p>
                      {current.label} · {formatWhen(current.created_at)} · {plural(current.counts.requirements, "requirement")}
                      {current.counts.superseded > 0 ? ` · ${current.counts.superseded} superseded` : ""} · {title}
                    </p>
                  </header>
                  {mode === "changes" ? <DiffSections diff={current.diff} first={current.number === 1} /> : <RowGroups rows={current.requirements} diff={current.diff} />}
                </>
              )}
            </div>
          </>
        )}
      </div>
      {dialog}
    </section>
  );
}
