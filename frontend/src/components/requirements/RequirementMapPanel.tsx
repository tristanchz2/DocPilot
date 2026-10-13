import React from "react";
import type { ConceptChunk, Requirement, RequirementKind, RequirementLink, RequirementLinks, RequirementList } from "../../types";
import { apiRequest, downloadFile } from "../../api/client";
import { CloseSvg, GearSvg, MinusSvg, PlusSvg, SparkSvg } from "../common/Icons";
import { usePanZoom } from "../map/usePanZoom";
import { COL_HEAD, KIND_LABELS, KIND_ORDER, RELATION_VERBS, RequirementNode, UNASSIGNED, buildRequirementMap, featureGaps, summariseFeatures } from "./requirementLayout";

const EMPTY_LINKS: RequirementLinks = { links: [], pending: 0, running: false, error: "" };

type Mode = "map" | "matrix";

function describe(link: RequirementLink, from: number, byId: Map<number, Requirement>) {
  const otherId = link.source_id === from ? link.target_id : link.source_id;
  const other = byId.get(otherId);
  const verb = link.relation === "refinement" && link.target_id === from ? "is refined by" : RELATION_VERBS[link.relation];
  return { otherId, other, verb };
}

export function RequirementMapPanel({
  projectId,
  title,
  onOpenSettings,
}: {
  projectId: number;
  title: string;
  onOpenSettings?: () => void;
}) {
  const [requirements, setRequirements] = React.useState<Requirement[]>([]);
  const [links, setLinks] = React.useState<RequirementLinks>(EMPTY_LINKS);
  const [loading, setLoading] = React.useState(true);
  const [error, setError] = React.useState("");
  const [mode, setMode] = React.useState<Mode>("map");
  const [onlyLinked, setOnlyLinked] = React.useState(false);
  const [selected, setSelected] = React.useState<number | null>(null);
  const [hovered, setHovered] = React.useState<number | null>(null);
  const [cell, setCell] = React.useState<{ feature: string; kind: RequirementKind | "conflicts" | "all" } | null>(null);
  const [passages, setPassages] = React.useState<ConceptChunk[] | "loading" | null>(null);
  const canvas = React.useRef<HTMLDivElement>(null);
  const { transform, setTransform, zoomBy, fitTo, dragging, handlers } = usePanZoom(canvas);
  const fitted = React.useRef(false);

  const load = React.useCallback(
    async (quiet: boolean) => {
      if (!quiet) setLoading(true);
      try {
        const [list, found] = await Promise.all([
          apiRequest<RequirementList>(`/api/projects/${projectId}/requirements`),
          apiRequest<RequirementLinks>(`/api/projects/${projectId}/requirements/links`),
        ]);
        setRequirements(list.requirements);
        setLinks(found);
      } catch (err) {
        if (!quiet) setError(err instanceof Error ? err.message : "Couldn't load the requirement map.");
      } finally {
        if (!quiet) setLoading(false);
      }
    },
    [projectId]
  );

  React.useEffect(() => {
    load(false);
  }, [load]);

  React.useEffect(() => {
    if (!links.running) return;
    const timer = setInterval(() => load(true), 2000);
    return () => clearInterval(timer);
  }, [links.running, load]);

  const kept = React.useMemo(() => requirements.filter((requirement) => requirement.status !== "superseded"), [requirements]);
  const layout = React.useMemo(() => buildRequirementMap({ requirements: kept, links: links.links, onlyLinked }), [kept, links.links, onlyLinked]);
  const features = React.useMemo(() => summariseFeatures(kept, links.links), [kept, links.links]);
  const byId = React.useMemo(() => new Map(requirements.map((requirement) => [requirement.id, requirement])), [requirements]);
  const linksOf = React.useMemo(() => {
    const index = new Map<number, RequirementLink[]>();
    for (const link of links.links) {
      index.set(link.source_id, [...(index.get(link.source_id) ?? []), link]);
      index.set(link.target_id, [...(index.get(link.target_id) ?? []), link]);
    }
    return index;
  }, [links.links]);

  const fit = React.useCallback(() => fitTo(layout.width, layout.height), [fitTo, layout.width, layout.height]);
  React.useEffect(() => {
    if (loading || fitted.current || !layout.nodes.length || mode !== "map") return;
    fitted.current = true;
    fit();
  }, [loading, layout.nodes.length, fit, mode]);

  React.useEffect(() => {
    setPassages(null);
  }, [selected]);

  async function check(force: boolean) {
    setError("");
    try {
      setLinks(
        await apiRequest<RequirementLinks>(`/api/projects/${projectId}/requirements/links/analyse`, {
          method: "POST",
          body: JSON.stringify({ force }),
        })
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't check the relations.");
    }
  }

  function select(node: RequirementNode) {
    setSelected(node.id);
    setCell(null);
    const box = canvas.current;
    if (!box) return;
    const drawerWidth = Math.min(400, box.clientWidth - 24) + 40;
    setTransform((current) => {
      const right = current.x + (node.x + node.width) * current.k;
      const limit = box.clientWidth - drawerWidth;
      return right > limit ? { ...current, x: current.x - (right - limit) } : current;
    });
  }

  async function showPassages(requirement: Requirement) {
    setPassages("loading");
    try {
      setPassages(await apiRequest<ConceptChunk[]>(`/api/projects/${projectId}/requirements/${requirement.id}/chunks`));
    } catch (err) {
      setPassages(null);
      setError(err instanceof Error ? err.message : "Couldn't load the passage.");
    }
  }

  const active = hovered ?? selected;
  const activeLinks = active === null ? [] : linksOf.get(active) ?? [];
  const connected = new Set(activeLinks.flatMap((link) => [link.source_id, link.target_id]));
  const dimming = active !== null && activeLinks.length > 0;
  const current = selected === null ? null : byId.get(selected) ?? null;
  const contradictions = links.links.filter((link) => link.relation === "contradiction" && !link.resolution).length;
  const duplicates = links.links.filter((link) => link.relation === "duplicate").length;
  const needsSettings = /settings|api key|llm|ollama/i.test(error || links.error);
  const summary = loading
    ? "Loading…"
    : !requirements.length
    ? "No requirements yet"
    : `${kept.length} requirement${kept.length === 1 ? "" : "s"} in ${features.length} feature${features.length === 1 ? "" : "s"} · ${contradictions} contradiction${contradictions === 1 ? "" : "s"} · ${duplicates} duplicate${duplicates === 1 ? "" : "s"}${requirements.length > kept.length ? ` · ${requirements.length - kept.length} superseded` : ""}${mode === "map" && layout.hidden ? ` · ${layout.hidden} hidden` : ""}`;
  const pickedFeature = cell ? features.find((feature) => feature.label === cell.feature) : null;
  const pickedRequirements = pickedFeature
    ? cell!.kind === "conflicts"
      ? pickedFeature.requirements.filter((requirement) => (linksOf.get(requirement.id) ?? []).some((link) => link.relation === "contradiction"))
      : cell!.kind === "all"
      ? pickedFeature.requirements
      : pickedFeature.requirements.filter((requirement) => requirement.kind === cell!.kind)
    : [];
  const totals = KIND_ORDER.map((kind) => features.reduce((sum, feature) => sum + feature.counts[kind], 0));

  const drawer = current ? (
    <aside className="map-drawer" aria-label={`${current.code ? `${current.code} ` : ""}${current.title}`}>
      <div className="map-drawer-head">
        <div>
          <h3>
            {current.code && <code className="req-code">{current.code}</code>} {current.title}
          </h3>
          <div className="rmap-drawer-tags">
            <span className={`req-kind ${current.kind}`}>{KIND_LABELS[current.kind]}</span>
            {current.feature && <span className="req-meta-pill">{current.feature}</span>}
            {current.priority && <span className="req-meta-pill">{current.priority} priority</span>}
            <span className="req-meta-pill">{current.source === "note" ? "Your note" : current.filename}</span>
          </div>
        </div>
        <button type="button" className="map-drawer-close" onClick={() => setSelected(null)} aria-label="Close">
          <CloseSvg />
        </button>
      </div>
      <div className="map-drawer-body">
        <p className="map-drawer-description">{current.text}</p>
        {(linksOf.get(current.id) ?? []).length > 0 && (
          <ul className="req-relations" aria-label="Relations">
            {(linksOf.get(current.id) ?? []).map((link) => {
              const { otherId, other, verb } = describe(link, current.id, byId);
              return (
                <li key={link.id} className={link.relation}>
                  <button type="button" onClick={() => setSelected(otherId)}>
                    <span className={`req-relation ${link.relation}`}>{verb}</span>{" "}
                    {other ? `${other.code ? `${other.code} ` : ""}${other.title}` : "a removed requirement"}
                  </button>
                  {link.explanation && <span>{link.explanation}</span>}
                </li>
              );
            })}
          </ul>
        )}
        <div className="study-sources">
          {passages === null ? (
            <button type="button" onClick={() => showPassages(current)}>
              Show passage
            </button>
          ) : passages === "loading" ? (
            <p className="study-summary">Loading passage…</p>
          ) : (
            passages.map((chunk) => (
              <p className="study-passage" key={chunk.id}>
                <small>
                  {chunk.filename} · chunk #{chunk.chunk_index}
                </small>
                {chunk.content}
              </p>
            ))
          )}
        </div>
      </div>
    </aside>
  ) : cell && pickedFeature ? (
    <aside className="map-drawer" aria-label={`${pickedFeature.label} · ${cell.kind === "conflicts" ? "Conflicts" : cell.kind === "all" ? "All requirements" : KIND_LABELS[cell.kind]}`}>
      <div className="map-drawer-head">
        <div>
          <h3>{pickedFeature.label}</h3>
          <div className="rmap-drawer-tags">
            {cell.kind === "conflicts" ? (
              <span className="req-relation contradiction">contradictions</span>
            ) : cell.kind === "all" ? (
              <span className="req-meta-pill">{KIND_ORDER.filter((kind) => pickedFeature.counts[kind]).map((kind) => `${pickedFeature.counts[kind]} ${KIND_LABELS[kind].toLowerCase()}`).join(" · ")}</span>
            ) : (
              <span className={`req-kind ${cell.kind}`}>{KIND_LABELS[cell.kind]}</span>
            )}
            <span className="req-meta-pill">{pickedRequirements.length} of {pickedFeature.total}</span>
          </div>
        </div>
        <button type="button" className="map-drawer-close" onClick={() => setCell(null)} aria-label="Close">
          <CloseSvg />
        </button>
      </div>
      <div className="map-drawer-body">
        <ul className="req-list">
          {pickedRequirements.map((requirement) => (
            <li key={requirement.id} className="req-item">
              <button type="button" className="req-row" onClick={() => setSelected(requirement.id)}>
                {requirement.code && <code className="req-code">{requirement.code}</code>}
                <span className="req-title">{requirement.title}</span>
                <span className={`req-kind ${requirement.kind}`}>{KIND_LABELS[requirement.kind]}</span>
              </button>
            </li>
          ))}
        </ul>
      </div>
    </aside>
  ) : null;

  return (
    <section className="project-panel map-panel rmap-panel">
      <div className="map-toolbar">
        <div className="map-summary">
          <strong>{mode === "map" ? "Requirement map" : "Coverage matrix"}</strong>
          <span>{summary}</span>
        </div>
        <div className="map-controls">
          <div className="study-tabs" role="tablist" aria-label="View">
            <button type="button" role="tab" aria-selected={mode === "map"} onClick={() => setMode("map")}>
              Map
            </button>
            <button type="button" role="tab" aria-selected={mode === "matrix"} onClick={() => setMode("matrix")}>
              Matrix
            </button>
          </div>
          {mode === "map" && (
            <div className="study-tabs" role="tablist" aria-label="Shown requirements">
              <button type="button" role="tab" aria-selected={!onlyLinked} onClick={() => setOnlyLinked(false)}>
                All
              </button>
              <button type="button" role="tab" aria-selected={onlyLinked} onClick={() => setOnlyLinked(true)}>
                Linked
              </button>
            </div>
          )}
          <button
            type="button"
            className={`map-organise ${links.running ? "is-busy" : ""}`}
            onClick={() => check(links.pending === 0)}
            disabled={links.running || !requirements.length}
            aria-busy={links.running}
            title="Compare each requirement with the ones most like it"
          >
            {links.running ? "Checking…" : links.pending ? `Check ${links.pending} new` : "Check again"}
          </button>
          <button
            type="button"
            onClick={() =>
              downloadFile(`/api/projects/${projectId}/requirements/export?format=json`, "requirements.json").catch((err) =>
                setError(err instanceof Error ? err.message : "Couldn't export the requirements.")
              )
            }
            disabled={!requirements.length}
          >
            Export JSON
          </button>
          {mode === "map" && (
            <span className="map-zoom" role="group" aria-label="Zoom">
              <button type="button" onClick={() => zoomBy(1 / 1.25)} aria-label="Zoom out">
                <MinusSvg />
              </button>
              <button type="button" onClick={() => zoomBy(1.25)} aria-label="Zoom in">
                <PlusSvg />
              </button>
              <button type="button" onClick={fit}>
                Fit
              </button>
            </span>
          )}
        </div>
      </div>
      {(error || links.error) && (
        <div className="study-error map-error" role="alert">
          {error || `Relations couldn't be checked: ${links.error}`}
          {needsSettings && onOpenSettings && (
            <button type="button" className="chat-fix-btn" onClick={onOpenSettings}>
              <GearSvg /> Configure LLM in Settings
            </button>
          )}
        </div>
      )}
      {!loading && !error && !links.running && links.pending > 0 && (
        <p className="map-note">
          {links.pending} requirement{links.pending === 1 ? " hasn't" : "s haven't"} been compared with the others yet. Check them to find duplicates and contradictions.
        </p>
      )}
      <div className="map-stage">
        {mode === "matrix" ? (
          <div className="rmatrix-stage">
            {!loading && !requirements.length ? (
              <div className="studio-empty map-empty">
                <span>
                  <SparkSvg />
                </span>
                <strong>Nothing to compare yet</strong>
                <p>Upload a URS or SRS and wait for it to finish processing. Its features appear here with the kinds of requirements each one has.</p>
              </div>
            ) : (
              <>
                <table className="rmatrix" aria-label="Requirement coverage by feature">
                  <thead>
                    <tr>
                      <th scope="col">Feature</th>
                      {KIND_ORDER.map((kind) => (
                        <th scope="col" key={kind}>
                          {KIND_LABELS[kind]}
                        </th>
                      ))}
                      <th scope="col">Conflicts</th>
                    </tr>
                  </thead>
                  <tbody>
                    {features.map((feature) => {
                      const gaps = featureGaps(feature);
                      return (
                        <tr key={feature.label}>
                          <th scope="row">
                            <span className="rmatrix-head">
                              <span className="rmatrix-feature">{feature.label}</span>
                              <small>{feature.total}</small>
                              {gaps.length > 0 && <em title={gaps.join(" ")}>gap</em>}
                            </span>
                          </th>
                          {KIND_ORDER.map((kind) => {
                            const count = feature.counts[kind];
                            const gap = count === 0 && (kind === "non_functional" || kind === "functional") && feature.counts.functional + feature.counts.non_functional > 0;
                            return (
                              <td key={kind} className={count ? "" : gap ? "gap" : "zero"}>
                                {count ? (
                                  <button
                                    type="button"
                                    aria-label={`${feature.label}: ${count} ${KIND_LABELS[kind].toLowerCase()}`}
                                    onClick={() => {
                                      setSelected(null);
                                      setCell({ feature: feature.label, kind });
                                    }}
                                  >
                                    {count}
                                  </button>
                                ) : (
                                  <span aria-label={`${feature.label}: no ${KIND_LABELS[kind].toLowerCase()}`}>–</span>
                                )}
                              </td>
                            );
                          })}
                          <td className={feature.conflicts ? "conflict" : "zero"}>
                            {feature.conflicts ? (
                              <button
                                type="button"
                                aria-label={`${feature.label}: ${feature.conflicts} contradiction${feature.conflicts === 1 ? "" : "s"}`}
                                onClick={() => {
                                  setSelected(null);
                                  setCell({ feature: feature.label, kind: "conflicts" });
                                }}
                              >
                                {feature.conflicts}
                              </button>
                            ) : (
                              <span>–</span>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                  <tfoot>
                    <tr>
                      <th scope="row">All features</th>
                      {totals.map((count, index) => (
                        <td key={KIND_ORDER[index]}>{count}</td>
                      ))}
                      <td>{contradictions}</td>
                    </tr>
                  </tfoot>
                </table>
                <p className="rmatrix-note">
                  Dashed cells mark a feature that has functional requirements without a non-functional one, or the other way round. Click a count to list those requirements.
                </p>
              </>
            )}
          </div>
        ) : (
          <div ref={canvas} className={`map-canvas ${dragging ? "dragging" : ""}`} {...handlers}>
            {!loading && !layout.nodes.length ? (
              <div className="studio-empty map-empty">
                <span>
                  <SparkSvg />
                </span>
                <strong>{requirements.length ? "No linked requirements" : "Nothing to map yet"}</strong>
                <p>
                  {requirements.length
                    ? "None of the requirements duplicate, refine or contradict another. Show all to see them by feature."
                    : "Upload a URS or SRS and wait for it to finish processing. Its requirements appear here grouped by feature."}
                </p>
              </div>
            ) : (
              <svg className="map-svg" role="img" aria-label={`Requirement map of ${title}`}>
                <g transform={`translate(${transform.x} ${transform.y}) scale(${transform.k})`}>
                  {layout.columns.map((column) => (
                    <g key={column.id} className={`rboard-col ${column.label === UNASSIGNED ? "unassigned" : ""}`}>
                      <rect className="rboard-col-box" x={column.x} y={column.y} width={column.width} height={column.height} rx={14} />
                      <foreignObject x={column.x} y={column.y} width={column.width} height={COL_HEAD}>
                        <button
                          type="button"
                          className="rboard-head"
                          aria-label={`${column.label}, ${column.count} requirement${column.count === 1 ? "" : "s"}`}
                          onClick={() => {
                            setSelected(null);
                            setCell({ feature: column.label, kind: "all" });
                          }}
                        >
                          <span>{column.label}</span>
                          <b>{column.count}</b>
                        </button>
                      </foreignObject>
                    </g>
                  ))}
                  {layout.edges.map((edge) => {
                    const lit = active !== null && (edge.link.source_id === active || edge.link.target_id === active);
                    return <path key={edge.id} className={`rmap-edge ${edge.link.relation} ${edge.route} ${edge.link.resolution ? "resolved" : ""} ${lit ? "lit" : dimming ? "dim" : ""}`} d={edge.path} />;
                  })}
                  {layout.nodes.map((node) => {
                    const dim = dimming && node.id !== active && !connected.has(node.id);
                    const own = linksOf.get(node.id) ?? [];
                    const worst = own.find((link) => link.relation === "contradiction" && !link.resolution) ?? own.find((link) => !link.resolution);
                    return (
                      <foreignObject key={node.id} className="map-node" x={node.x} y={node.y} width={node.width} height={node.height}>
                        <button
                          type="button"
                          className={`rboard-row ${node.requirement.kind} ${selected === node.id ? "selected" : ""} ${dim ? "dim" : ""} ${worst ? `has-${worst.relation}` : ""}`}
                          aria-label={`${node.requirement.code ? `${node.requirement.code} ` : ""}${node.requirement.title}`}
                          title={node.requirement.text}
                          onClick={() => select(node)}
                          onPointerEnter={() => setHovered(node.id)}
                          onPointerLeave={() => setHovered(null)}
                          onFocus={() => setHovered(node.id)}
                          onBlur={() => setHovered(null)}
                        >
                          <i aria-hidden="true" />
                          {node.requirement.code ? <b>{node.requirement.code}</b> : node.requirement.source === "note" ? <b>note</b> : null}
                          <span>{node.requirement.title}</span>
                        </button>
                      </foreignObject>
                    );
                  })}
                </g>
              </svg>
            )}
          </div>
        )}
        {mode === "map" && !loading && layout.nodes.length > 0 && (
          <div className="map-legend" aria-label="Legend">
            {KIND_ORDER.map((kind) => (
              <span key={kind} className="map-legend-item">
                <i className={`map-swatch ${kind}`} />
                {KIND_LABELS[kind]}
              </span>
            ))}
            <span className="map-legend-item">
              <i className="map-swatch edge contradiction" />
              Contradiction
            </span>
            <span className="map-legend-item">
              <i className="map-swatch edge duplicate" />
              Duplicate
            </span>
            <span className="map-legend-item">
              <i className="map-swatch edge refinement" />
              Refinement
            </span>
          </div>
        )}
        {drawer}
      </div>
    </section>
  );
}
