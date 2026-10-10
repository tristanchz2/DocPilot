import React from "react";
import type { Concept, ConceptProgress, ConceptTopic, ConceptTree, DocumentResponse } from "../../types";
import { apiRequest } from "../../api/client";
import { GearSvg, MinusSvg, PlusSvg, SparkSvg } from "../common/Icons";
import { ConceptDrawer } from "./ConceptDrawer";
import { MASTERY_BANDS, MapMode, MapNode, buildMindMap, linkPath, masteryLabel } from "./layout";

const MIN_ZOOM = 0.3;
const MAX_ZOOM = 2.5;
const STAGGER_CAP_MS = 600;

type Tooltip = { node: MapNode; left: number; top: number };

const MODES: { mode: MapMode; label: string }[] = [
  { mode: "topic", label: "By topic" },
  { mode: "file", label: "By file" },
];

export function MindMapPanel({
  projectId,
  title,
  onOpenSettings,
}: {
  projectId: number;
  title: string;
  onOpenSettings?: () => void;
}) {
  const [concepts, setConcepts] = React.useState<Concept[]>([]);
  const [topics, setTopics] = React.useState<ConceptTopic[]>([]);
  const [documents, setDocuments] = React.useState<DocumentResponse[]>([]);
  const [progress, setProgress] = React.useState<ConceptProgress[]>([]);
  const [mode, setMode] = React.useState<MapMode | null>(null);
  const [loading, setLoading] = React.useState(true);
  const [organising, setOrganising] = React.useState(false);
  const [error, setError] = React.useState("");
  const [collapsed, setCollapsed] = React.useState<Set<string>>(new Set());
  const [selected, setSelected] = React.useState<number | null>(null);
  const [tooltip, setTooltip] = React.useState<Tooltip | null>(null);
  const [transform, setTransform] = React.useState({ x: 0, y: 0, k: 1 });
  const canvas = React.useRef<HTMLDivElement>(null);
  const drag = React.useRef<{ x: number; y: number; startX: number; startY: number; moved: boolean } | null>(null);
  const fitted = React.useRef(false);

  const load = React.useCallback(async () => {
    const [loadedConcepts, loadedTopics, loadedDocuments, loadedProgress] = await Promise.all([
      apiRequest<Concept[]>(`/api/projects/${projectId}/concepts`),
      apiRequest<ConceptTopic[]>(`/api/projects/${projectId}/concepts/topics`),
      apiRequest<DocumentResponse[]>(`/api/projects/${projectId}/documents`),
      apiRequest<ConceptProgress[]>(`/api/projects/${projectId}/study/progress`),
    ]);
    setConcepts(loadedConcepts);
    setTopics(loadedTopics);
    setDocuments(loadedDocuments);
    setProgress(loadedProgress);
    setMode((current) => current ?? (loadedTopics.length ? "topic" : "file"));
  }, [projectId]);

  React.useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setError("");
    load()
      .catch((err) => {
        if (!cancelled) setError(err instanceof Error ? err.message : "Couldn't load the concept map.");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [load]);

  const refreshProgress = React.useCallback(async () => {
    try {
      setProgress(await apiRequest<ConceptProgress[]>(`/api/projects/${projectId}/study/progress`));
    } catch {
      return;
    }
  }, [projectId]);

  const activeMode: MapMode = mode ?? (topics.length ? "topic" : "file");
  const layout = React.useMemo(
    () => buildMindMap({ title, mode: activeMode, concepts, documents, topics, progress, collapsed }),
    [title, activeMode, concepts, documents, topics, progress, collapsed]
  );

  const fit = React.useCallback(() => {
    const box = canvas.current;
    if (!box) return;
    const k = Math.min(1, (box.clientWidth - 32) / layout.width, (box.clientHeight - 32) / layout.height);
    const scale = Math.max(MIN_ZOOM, k || 1);
    setTransform({
      x: Math.max(16, (box.clientWidth - layout.width * scale) / 2),
      y: Math.max(16, (box.clientHeight - layout.height * scale) / 2),
      k: scale,
    });
  }, [layout.width, layout.height]);

  React.useEffect(() => {
    if (loading || fitted.current || !concepts.length) return;
    fitted.current = true;
    fit();
  }, [loading, concepts.length, fit]);

  const zoomAt = React.useCallback((clientX: number, clientY: number, factor: number) => {
    const box = canvas.current?.getBoundingClientRect();
    if (!box) return;
    setTransform((current) => {
      const k = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, current.k * factor));
      const px = clientX - box.left;
      const py = clientY - box.top;
      return { x: px - (px - current.x) * (k / current.k), y: py - (py - current.y) * (k / current.k), k };
    });
  }, []);

  React.useEffect(() => {
    const box = canvas.current;
    if (!box) return;
    function onWheel(event: WheelEvent) {
      event.preventDefault();
      zoomAt(event.clientX, event.clientY, Math.exp(-event.deltaY * 0.0015));
    }
    box.addEventListener("wheel", onWheel, { passive: false });
    return () => box.removeEventListener("wheel", onWheel);
  }, [zoomAt]);

  function zoomBy(factor: number) {
    const box = canvas.current?.getBoundingClientRect();
    if (!box) return;
    zoomAt(box.left + box.width / 2, box.top + box.height / 2, factor);
  }

  function startDrag(event: React.PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || (event.target as HTMLElement).closest("button")) return;
    drag.current = { x: transform.x, y: transform.y, startX: event.clientX, startY: event.clientY, moved: false };
    event.currentTarget.setPointerCapture(event.pointerId);
  }

  function moveDrag(event: React.PointerEvent<HTMLDivElement>) {
    const state = drag.current;
    if (!state) return;
    const dx = event.clientX - state.startX;
    const dy = event.clientY - state.startY;
    if (Math.abs(dx) + Math.abs(dy) > 3) state.moved = true;
    setTransform((current) => ({ ...current, x: state.x + dx, y: state.y + dy }));
  }

  function endDrag(event: React.PointerEvent<HTMLDivElement>) {
    drag.current = null;
    if (event.currentTarget.hasPointerCapture?.(event.pointerId)) event.currentTarget.releasePointerCapture(event.pointerId);
  }

  function toggle(nodeId: string) {
    setCollapsed((current) => {
      const next = new Set(current);
      if (next.has(nodeId)) next.delete(nodeId);
      else next.add(nodeId);
      return next;
    });
  }

  function switchMode(next: MapMode) {
    setMode(next);
    setCollapsed(new Set());
    setSelected(null);
    fitted.current = false;
  }

  const groupIds = layout.nodes.filter((node) => node.kind === "group").map((node) => node.id);
  const allCollapsed = groupIds.length > 0 && groupIds.every((id) => collapsed.has(id));

  function setAll(collapse: boolean) {
    setCollapsed(collapse ? new Set(groupIds) : new Set());
  }

  async function organise() {
    setOrganising(true);
    setError("");
    try {
      const tree = await apiRequest<ConceptTree>(`/api/projects/${projectId}/concepts/organise`, { method: "POST" });
      setTopics(tree.topics);
      setConcepts(tree.concepts);
      switchMode("topic");
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't organise the map.");
    } finally {
      setOrganising(false);
    }
  }

  function select(node: MapNode) {
    setSelected(node.concept?.id ?? null);
    const box = canvas.current;
    if (!box) return;
    const drawerWidth = Math.min(400, box.clientWidth - 24) + 40;
    setTransform((current) => {
      const right = current.x + (node.x + node.width) * current.k;
      const limit = box.clientWidth - drawerWidth;
      return right > limit ? { ...current, x: current.x - (right - limit) } : current;
    });
  }

  function showTooltip(node: MapNode, element: HTMLElement) {
    const box = canvas.current?.getBoundingClientRect();
    const rect = element.getBoundingClientRect();
    if (!box) return;
    setTooltip({ node, left: rect.left - box.left + rect.width / 2, top: rect.top - box.top - 8 });
  }

  const selectedConcept = concepts.find((concept) => concept.id === selected) ?? null;
  const practised = progress.filter((row) => row.attempts > 0).length;
  const fileCount = new Set(concepts.flatMap((concept) => concept.document_ids)).size;
  const needsSettings = /settings|api key|llm|ollama/i.test(error);
  const summary = loading
    ? "Loading…"
    : !concepts.length
    ? "No concepts yet"
    : activeMode === "topic"
    ? `${concepts.length} concept${concepts.length === 1 ? "" : "s"} in ${topics.length} topic${topics.length === 1 ? "" : "s"} · ${practised} practised${layout.unsorted ? ` · ${layout.unsorted} unsorted` : ""}`
    : `${concepts.length} concept${concepts.length === 1 ? "" : "s"} across ${fileCount} file${fileCount === 1 ? "" : "s"} · ${practised} practised`;

  return (
    <section className="project-panel map-panel">
      <div className="map-toolbar">
        <div className="map-summary">
          <strong>Concept map</strong>
          <span>{summary}</span>
        </div>
        <div className="map-controls">
          <div className="study-tabs" role="tablist" aria-label="Map structure">
            {MODES.map((entry) => (
              <button type="button" role="tab" key={entry.mode} aria-selected={activeMode === entry.mode} onClick={() => switchMode(entry.mode)}>
                {entry.label}
              </button>
            ))}
          </div>
          <button
            type="button"
            className={`map-organise ${organising ? "is-busy" : ""}`}
            onClick={organise}
            disabled={organising || !concepts.length}
            aria-busy={organising}
            title="Ask the model to group the concepts into topics"
          >
            {organising ? "Organising…" : topics.length ? "Organise again" : "Organise"}
          </button>
          <button type="button" onClick={() => setAll(!allCollapsed)} disabled={!groupIds.length}>
            {allCollapsed ? "Expand all" : "Collapse all"}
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
      {error && (
        <div className="study-error map-error" role="alert">
          {error}
          {needsSettings && onOpenSettings && (
            <button type="button" className="chat-fix-btn" onClick={onOpenSettings}>
              <GearSvg /> Configure LLM in Settings
            </button>
          )}
        </div>
      )}
      {!loading && !error && activeMode === "topic" && concepts.length > 0 && !topics.length && (
        <p className="map-note">The concepts haven't been grouped into topics yet. Organise the map, or switch to the file view.</p>
      )}
      <div className="map-stage">
        <div
          ref={canvas}
          className={`map-canvas ${drag.current ? "dragging" : ""}`}
          onPointerDown={startDrag}
          onPointerMove={moveDrag}
          onPointerUp={endDrag}
          onPointerCancel={endDrag}
        >
          {!loading && !concepts.length ? (
            <div className="studio-empty map-empty">
              <span><SparkSvg /></span>
              <strong>Nothing to map yet</strong>
              <p>Upload a file and wait for it to finish processing. Its concepts will appear here, grouped by topic.</p>
            </div>
          ) : (
            <svg className="map-svg" role="img" aria-label={`Concept map of ${title}`}>
              <g transform={`translate(${transform.x} ${transform.y}) scale(${transform.k})`}>
                {layout.links.map((link) => (
                  <path
                    key={link.id}
                    className={`map-link ${link.kind}`}
                    d={linkPath(link)}
                    style={{ animationDelay: `${Math.min(STAGGER_CAP_MS, link.to.depth * 120 + link.to.order * 10)}ms` }}
                  />
                ))}
                {layout.nodes.map((node) => (
                  <foreignObject
                    key={node.id}
                    className="map-node"
                    x={node.x}
                    y={node.y}
                    width={node.width}
                    height={node.height}
                    style={{ animationDelay: `${Math.min(STAGGER_CAP_MS, node.depth * 120 + Math.max(0, node.order) * 10)}ms` }}
                  >
                    {node.kind === "root" ? (
                      <div className="map-pill root" title={node.label}>
                        <span>{node.label}</span>
                        <b>{node.count}</b>
                      </div>
                    ) : node.kind === "group" ? (
                      <button
                        type="button"
                        className={`map-pill group ${node.collapsed ? "collapsed" : ""} ${node.id === "unsorted" ? "unsorted" : ""}`}
                        aria-expanded={!node.collapsed}
                        aria-label={`${node.label}, ${node.count} concept${node.count === 1 ? "" : "s"}`}
                        title={node.label}
                        onClick={() => toggle(node.id)}
                      >
                        <span>{node.label}</span>
                        <b>{node.count}</b>
                      </button>
                    ) : (
                      <div className="map-concept-row">
                        <button
                          type="button"
                          className={`map-pill concept ${node.band} ${selected === node.concept?.id ? "selected" : ""}`}
                          aria-label={`${node.label}: ${masteryLabel(node.band)}`}
                          onClick={() => select(node)}
                          onPointerEnter={(event) => showTooltip(node, event.currentTarget)}
                          onPointerLeave={() => setTooltip(null)}
                          onFocus={(event) => showTooltip(node, event.currentTarget)}
                          onBlur={() => setTooltip(null)}
                        >
                          <span>{node.label}</span>
                          <b>{node.progress?.mastery === null || node.progress?.mastery === undefined ? "—" : `${Math.round(node.progress.mastery * 100)}%`}</b>
                        </button>
                        {node.hasChildren && (
                          <button
                            type="button"
                            className="map-toggle"
                            aria-expanded={!node.collapsed}
                            aria-label={`${node.collapsed ? "Expand" : "Collapse"} ${node.label}`}
                            onClick={() => toggle(node.id)}
                          >
                            {node.collapsed ? node.count : <MinusSvg />}
                          </button>
                        )}
                      </div>
                    )}
                  </foreignObject>
                ))}
              </g>
            </svg>
          )}
          {tooltip && tooltip.node.concept && (
            <div className="map-tooltip" role="tooltip" style={{ left: tooltip.left, top: tooltip.top }}>
              <strong>
                {tooltip.node.progress?.mastery === null || tooltip.node.progress?.mastery === undefined
                  ? "Not practised yet"
                  : `${Math.round(tooltip.node.progress.mastery * 100)}% · ${masteryLabel(tooltip.node.band)}`}
              </strong>
              <span>{tooltip.node.label}</span>
              {tooltip.node.progress && tooltip.node.progress.attempts > 0 && (
                <small>
                  {tooltip.node.progress.correct} of {tooltip.node.progress.attempts} answers right
                </small>
              )}
              <small>
                In {documents.filter((document) => tooltip.node.concept?.document_ids.includes(document.id)).map((document) => document.filename).join(", ")}
              </small>
            </div>
          )}
        </div>
        {!loading && concepts.length > 0 && (
          <div className="map-legend" aria-label="Legend">
            {MASTERY_BANDS.map((entry) => (
              <span key={entry.band} className="map-legend-item" title={entry.hint}>
                <i className={`map-swatch ${entry.band}`} />
                {entry.label}
              </span>
            ))}
            {activeMode === "file" && (
              <span className="map-legend-item">
                <i className="map-swatch shared" />
                Also in another file
              </span>
            )}
          </div>
        )}
        {selectedConcept && (
          <ConceptDrawer
            key={selectedConcept.id}
            projectId={projectId}
            concept={selectedConcept}
            progress={progress.find((row) => row.concept_id === selectedConcept.id)}
            documents={documents}
            onClose={() => setSelected(null)}
            onActivity={refreshProgress}
            onOpenSettings={onOpenSettings}
          />
        )}
      </div>
    </section>
  );
}
