import React from "react";
import type { ConceptChunk, Requirement, RequirementKind, RequirementLink, RequirementLinks, RequirementList } from "../../types";
import { apiRequest } from "../../api/client";
import { CloseSvg, GearSvg, MinusSvg, PlusSvg, SparkSvg } from "../common/Icons";
import { usePanZoom } from "../map/usePanZoom";
import { RELATION_VERBS, RequirementNode, buildRequirementMap, edgePath } from "./requirementLayout";

const KIND_LABELS: Record<RequirementKind, string> = {
  functional: "Functional",
  non_functional: "Non-functional",
  business_rule: "Business rule",
  constraint: "Constraint",
  other: "Other",
};
const KIND_ORDER: RequirementKind[] = ["functional", "non_functional", "business_rule", "constraint", "other"];
const EMPTY_LINKS: RequirementLinks = { links: [], pending: 0, running: false, error: "" };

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
  const [onlyLinked, setOnlyLinked] = React.useState(false);
  const [selected, setSelected] = React.useState<number | null>(null);
  const [hovered, setHovered] = React.useState<number | null>(null);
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

  const layout = React.useMemo(() => buildRequirementMap({ requirements, links: links.links, onlyLinked }), [requirements, links.links, onlyLinked]);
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
    if (loading || fitted.current || !layout.nodes.length) return;
    fitted.current = true;
    fit();
  }, [loading, layout.nodes.length, fit]);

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
  const contradictions = links.links.filter((link) => link.relation === "contradiction").length;
  const duplicates = links.links.filter((link) => link.relation === "duplicate").length;
  const needsSettings = /settings|api key|llm|ollama/i.test(error || links.error);
  const summary = loading
    ? "Loading…"
    : !requirements.length
    ? "No requirements yet"
    : `${requirements.length} requirement${requirements.length === 1 ? "" : "s"} in ${layout.clusters.length} feature${layout.clusters.length === 1 ? "" : "s"} · ${contradictions} contradiction${contradictions === 1 ? "" : "s"} · ${duplicates} duplicate${duplicates === 1 ? "" : "s"}${layout.hidden ? ` · ${layout.hidden} hidden` : ""}`;

  return (
    <section className="project-panel map-panel rmap-panel">
      <div className="map-toolbar">
        <div className="map-summary">
          <strong>Requirement map</strong>
          <span>{summary}</span>
        </div>
        <div className="map-controls">
          <div className="study-tabs" role="tablist" aria-label="Shown requirements">
            <button type="button" role="tab" aria-selected={!onlyLinked} onClick={() => setOnlyLinked(false)}>
              All
            </button>
            <button type="button" role="tab" aria-selected={onlyLinked} onClick={() => setOnlyLinked(true)}>
              Linked
            </button>
          </div>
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
                {layout.clusters.map((cluster) => (
                  <g key={cluster.id}>
                    <rect className="rmap-cluster" x={cluster.x} y={cluster.y} width={cluster.width} height={cluster.height} rx={14} />
                    <foreignObject x={cluster.x} y={cluster.y} width={cluster.width} height={32}>
                      <div className="rmap-cluster-head" title={cluster.label}>
                        <span>{cluster.label}</span>
                        <b>{cluster.count}</b>
                      </div>
                    </foreignObject>
                  </g>
                ))}
                {layout.edges.map((edge) => {
                  const lit = active !== null && (edge.link.source_id === active || edge.link.target_id === active);
                  return (
                    <path
                      key={edge.id}
                      className={`rmap-edge ${edge.link.relation} ${lit ? "lit" : dimming ? "dim" : ""}`}
                      d={edgePath(edge)}
                    />
                  );
                })}
                {layout.nodes.map((node) => {
                  const dim = dimming && node.id !== active && !connected.has(node.id);
                  const own = linksOf.get(node.id) ?? [];
                  const worst = own.find((link) => link.relation === "contradiction") ?? own[0];
                  return (
                    <foreignObject key={node.id} className="map-node" x={node.x} y={node.y} width={node.width} height={node.height}>
                      <button
                        type="button"
                        className={`map-pill requirement ${node.requirement.kind} ${selected === node.id ? "selected" : ""} ${dim ? "dim" : ""}`}
                        aria-label={`${node.requirement.code ? `${node.requirement.code} ` : ""}${node.requirement.title}`}
                        title={node.requirement.text}
                        onClick={() => select(node)}
                        onPointerEnter={() => setHovered(node.id)}
                        onPointerLeave={() => setHovered(null)}
                        onFocus={() => setHovered(node.id)}
                        onBlur={() => setHovered(null)}
                      >
                        {node.requirement.code && <b>{node.requirement.code}</b>}
                        <span>{node.requirement.title}</span>
                        {worst && <i className={`rmap-dot ${worst.relation}`} aria-hidden="true" />}
                      </button>
                    </foreignObject>
                  );
                })}
              </g>
            </svg>
          )}
        </div>
        {!loading && layout.nodes.length > 0 && (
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
        {current && (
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
                  <span className="req-meta-pill">{current.filename}</span>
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
        )}
      </div>
    </section>
  );
}
