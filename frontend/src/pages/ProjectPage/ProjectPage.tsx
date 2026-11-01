import React from "react";
import type {
  User,
  Expert,
  Project,
  ProjectView,
  ProjectSource,
  DocumentCategory,
  DocumentResponse,
  ChatMessage,
  ChatAnswerPath,
  ChatSource,
  AgentProgress,
  DocumentUploadResponse,
  RequirementRef,
  ChartSpec,
  TableSummary,
  VerificationReport,
} from "../../types";
import { API_URL, apiRequest, apiError } from "../../api/client";
import { PanelHeader } from "../../components/common/PanelHeader";
import { ChatSvg, FolderSvg, GearSvg, MapSvg, ArrowLeftSvg, CloseSvg, SparkSvg } from "../../components/common/Icons";
import { MindMapPanel } from "../../components/map/MindMapPanel";
import { ExpertPlaceholder } from "../../components/experts/ExpertPlaceholder";
import { EXPERTS } from "../../experts";
import { useAskDialog } from "../../hooks/useAskDialog";
import { SettingsDialog } from "../../components/dialogs/SettingsDialog";
import { ChunkViewerDialog } from "../../components/dialogs/ChunkViewerDialog";
import { StudyPanel } from "../../components/study/StudyPanel";
import { RequirementPanel } from "../../components/requirements/RequirementPanel";
import { FrPanel } from "../../components/requirements/FrPanel";
import { ChartCard } from "../../components/charts/ChartCard";
import { SourcesAccordion } from "./SourcesAccordion";
import { VerificationAccordion, VerificationNotice } from "./VerificationAccordion";
import { ChatMarkdown } from "./ChatMarkdown";
import { KnowledgeExpansion } from "./KnowledgeExpansion";
import { AgentSteps } from "./AgentSteps";

const MAX_UPLOAD_MB = 50;
const MAX_UPLOAD_BYTES = MAX_UPLOAD_MB * 1024 * 1024;

const CHART_PATTERN = /\b(chart|plot|graph|visuali[sz]e|visuali[sz]ation|diagram)\b|图表|柱状图|折线图|画.{0,3}图|作图|做.{0,2}图|可视化/i;

const STAGE_LABELS: Record<string, string> = {
  preprocessing: "Preprocessing...",
  chunking: "Chunking...",
  summary: "Summarizing...",
  embedding: "Embedding vectors...",
  concepts: "Extracting concepts...",
  requirements: "Extracting requirements...",
  completed: "Ready",
};

// A requirement project has two upload channels: a requirements document (a URS/SRS that
// may state functional requirements) and a supporting document (policy, interface, API
// description) that must not.
const CATEGORY_LABELS: Record<DocumentCategory, string> = {
  requirements: "Requirement documents",
  supporting: "Supporting documents",
};

function mapDocumentToSource(d: DocumentResponse, existing?: ProjectSource): ProjectSource {
  const sizeKb = Math.max(1, Math.round(d.file_size / 1024));
  let meta: string;
  if (d.status === "failed") {
    meta = `${sizeKb} KB · Failed`;
  } else if (d.status === "processing") {
    meta = `${sizeKb} KB · ${STAGE_LABELS[d.processing_stage || "preprocessing"] || "Processing..."}`;
  } else {
    meta = `${sizeKb} KB · ${d.total_chunks} chunk${d.total_chunks === 1 ? "" : "s"}`;
  }

  return {
    id: d.id,
    name: d.filename,
    meta,
    total_chunks: d.total_chunks,
    status: d.status,
    processing_stage: d.processing_stage,
    error_message: d.error_message,
    summary: d.summary,
    category: d.category ?? "requirements",
    content: existing?.content,
    file: existing?.file,
  };
}

export function ProjectPage({
  user,
  project,
  initialView = "chat",
  onViewChange,
  onBack,
  onProjectUpdated,
}: {
  user: User;
  project: Project;
  initialView?: ProjectView;
  onViewChange?: (view: ProjectView) => void;
  onBack: () => void;
  onProjectUpdated: (project: Project) => void;
}) {
  const [title, setTitle] = React.useState(project.title);
  const [activeView, setActiveView] = React.useState<ProjectView>(initialView);
  const [expert, setExpert] = React.useState<Expert>(project.expert);
  const [focusRequirement, setFocusRequirement] = React.useState<{ id: number; nonce: number } | null>(null);
  const [tables, setTables] = React.useState<TableSummary[]>([]);
  const [sources, setSources] = React.useState<ProjectSource[]>([]);
  const [sourcesLoading, setSourcesLoading] = React.useState(false);
  const [sourceError, setSourceError] = React.useState("");
  const [sourceQuery, setSourceQuery] = React.useState("");
  const [message, setMessage] = React.useState("");
  const [messages, setMessages] = React.useState<ChatMessage[]>([]);
  const [isChatGenerating, setIsChatGenerating] = React.useState(false);
  const [agentSteps, setAgentSteps] = React.useState<AgentProgress[]>([]);
  const [showSettings, setShowSettings] = React.useState(false);
  const { askChoices, dialog: askDialog } = useAskDialog();
  const [panelWidths, setPanelWidths] = React.useState({ right: 420 });
  const [activeChunkFile, setActiveChunkFile] = React.useState<ProjectSource | null>(null);
  const [retryingIds, setRetryingIds] = React.useState<number[]>([]);
  const fileInput = React.useRef<HTMLInputElement>(null);
  const supportingInput = React.useRef<HTMLInputElement>(null);
  const projectGrid = React.useRef<HTMLDivElement>(null);
  const chatContentRef = React.useRef<HTMLDivElement>(null);
  const messagesEndRef = React.useRef<HTMLDivElement>(null);
  const textareaRef = React.useRef<HTMLTextAreaElement>(null);
  const savedTitle = React.useRef(project.title);
  const chatAbort = React.useRef<AbortController | null>(null);
  React.useEffect(() => () => {
    chatAbort.current?.abort();
    chatAbort.current = null;
  }, [project.id]);

  React.useEffect(() => {
    if (messages.length > 0 || isChatGenerating) {
      messagesEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [messages, isChatGenerating]);

  React.useEffect(() => {
    function handleResize() {
      setPanelWidths((current) => ({
        right: clampPanelWidth(current.right),
      }));
    }
    window.addEventListener("resize", handleResize);
    return () => window.removeEventListener("resize", handleResize);
  }, []);

  const filteredSources = sources.filter((source) =>
    source.name.toLowerCase().includes(sourceQuery.toLowerCase())
  );
  const isRequirement = expert === "requirement";

  const loadDocuments = React.useCallback(async () => {
    if (project.id === 0) return;
    setSourcesLoading(true);
    setSourceError("");
    try {
      const docs = await apiRequest<DocumentResponse[]>(`/api/projects/${project.id}/documents`);
      setSources((current) =>
        docs.map((d) => mapDocumentToSource(d, current.find((s) => s.id === d.id)))
      );
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : "Failed to load files.");
    } finally {
      setSourcesLoading(false);
    }
  }, [project.id]);

  React.useEffect(() => {
    loadDocuments();
  }, [loadDocuments]);

  // Background polling for any files currently in processing state
  React.useEffect(() => {
    const hasProcessing = sources.some((s) => s.status === "processing");
    if (!hasProcessing || project.id === 0) return;

    const timer = setInterval(async () => {
      try {
        const docs = await apiRequest<DocumentResponse[]>(`/api/projects/${project.id}/documents`);
        setSources((current) => {
          const optimistic = current.filter((s) => s.id < 0);
          const mapped = docs.map((d) => mapDocumentToSource(d, current.find((s) => s.id === d.id)));
          return [...mapped, ...optimistic];
        });
      } catch {
        // ignore polling errors
      }
    }, 1500);

    return () => clearInterval(timer);
  }, [sources, project.id]);

  React.useEffect(() => {
    setActiveView(initialView);
  }, [initialView]);

  React.useEffect(() => {
    setExpert(project.expert);
  }, [project.id, project.expert]);

  const readyCount = sources.filter((source) => source.status === "ready").length;
  React.useEffect(() => {
    if (project.id === 0) return;
    let cancelled = false;
    apiRequest<TableSummary[]>(`/api/projects/${project.id}/tables`)
      .then((loaded) => {
        if (!cancelled) setTables(loaded);
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, [project.id, readyCount]);

  function switchView(view: ProjectView) {
    setActiveView(view);
    onViewChange?.(view);
  }

  React.useEffect(() => {
    setTitle(project.title);
    savedTitle.current = project.title;
  }, [project.id, project.title]);

  async function saveProjectTitle() {
    const normalizedTitle = title.trim();
    if (!normalizedTitle) {
      setTitle(project.title);
      return;
    }
    if (normalizedTitle === savedTitle.current) return;
    const previousTitle = savedTitle.current;
    savedTitle.current = normalizedTitle;
    if (project.id === 0) {
      onProjectUpdated({ ...project, title: normalizedTitle, updated_at: new Date().toISOString() });
      return;
    }
    try {
      const updated = await apiRequest<Project>(`/api/projects/${project.id}`, {
        method: "PATCH",
        body: JSON.stringify({ title: normalizedTitle }),
      });
      setTitle(updated.title);
      savedTitle.current = updated.title;
      onProjectUpdated(updated);
    } catch {
      savedTitle.current = previousTitle;
      setTitle(previousTitle);
    }
  }

  async function returnToProjects() {
    await saveProjectTitle();
    onBack();
  }

  async function addFiles(files: FileList | null, category: DocumentCategory = "requirements") {
    if (!files?.length) return;
    const fileList = Array.from(files);
    if (fileInput.current) fileInput.current.value = "";
    if (supportingInput.current) supportingInput.current.value = "";
    const tooLarge = fileList.filter((file) => file.size > MAX_UPLOAD_BYTES);
    const accepted = fileList.filter((file) => file.size <= MAX_UPLOAD_BYTES);
    setSourceError(
      tooLarge.length
        ? `Files must be ${MAX_UPLOAD_MB} MB or smaller. Not uploaded: ${tooLarge.map((file) => file.name).join(", ")}.`
        : ""
    );
    if (!accepted.length) return;
    if (project.id === 0) {
      const incoming: ProjectSource[] = [];
      for (let i = 0; i < accepted.length; i++) {
        const file = accepted[i];
        let content: string | undefined = undefined;
        if (file.name.toLowerCase().endsWith(".md") || file.name.toLowerCase().endsWith(".markdown")) {
          try {
            content = await file.text();
          } catch {
            // ignore
          }
        }
        incoming.push({
          id: Date.now() + i,
          name: file.name,
          meta: `${Math.max(1, Math.round(file.size / 1024))} KB · Local file`,
          category,
          content,
          file,
        });
      }
      setSources((current) => [...current, ...incoming]);
      return;
    }

    // 1. Immediately create optimistic cards on screen without freezing
    const optimisticList = accepted.map((file, i) => ({
      tempId: -1 * (Date.now() + i),
      file,
    }));

    setSources((current) => [
      ...current,
      ...optimisticList.map(({ tempId, file }) => ({
        id: tempId,
        name: file.name,
        meta: `${Math.max(1, Math.round(file.size / 1024))} KB · Uploading...`,
        status: "processing",
        total_chunks: 0,
        category,
        file,
      })),
    ]);

    // 2. Upload each file in parallel without blocking UI
    for (const { tempId, file } of optimisticList) {
      const formData = new FormData();
      formData.append("file", file);
      if (isRequirement) formData.append("category", category);
      fetch(`${API_URL}/api/projects/${project.id}/documents`, {
        method: "POST",
        credentials: "include",
        body: formData,
      })
        .then(async (res) => {
          if (!res.ok) {
            const errPayload = await res.json().catch(() => null);
            throw new Error(apiError(errPayload, `Failed to upload ${file.name}`));
          }
          const data: DocumentUploadResponse = await res.json();
          setSources((current) =>
            current.map((s) =>
              s.id === tempId
                ? {
                    id: data.document.id,
                    name: data.document.filename,
                    meta: `${Math.max(1, Math.round(data.document.file_size / 1024))} KB · Processing...`,
                    status: data.document.status,
                    total_chunks: data.document.total_chunks,
                    category: data.document.category ?? category,
                  }
                : s
            )
          );
        })
        .catch((err) => {
          setSourceError(err instanceof Error ? err.message : `Failed to upload ${file.name}`);
          setSources((current) => current.filter((s) => s.id !== tempId));
        });
    }
  }

  async function retrySource(source: ProjectSource) {
    setRetryingIds((current) => [...current, source.id]);
    setSourceError("");
    try {
      const doc = await apiRequest<DocumentResponse>(
        `/api/projects/${project.id}/documents/${source.id}/retry`,
        { method: "POST" }
      );
      const updated = mapDocumentToSource(doc, source);
      setSources((current) => current.map((item) => (item.id === doc.id ? updated : item)));
      setActiveChunkFile((current) => (current?.id === doc.id ? updated : current));
    } catch (err) {
      setSourceError(err instanceof Error ? err.message : `Failed to retry ${source.name}.`);
    } finally {
      setRetryingIds((current) => current.filter((id) => id !== source.id));
    }
  }

  async function removeSource(source: ProjectSource) {
    const answer = await askChoices({
      kicker: "REMOVE SOURCE",
      title: `Remove “${source.name}”?`,
      message: "The file and its vectors are permanently removed. Tick what should go with it — anything left unticked stays in the project, still marked with the file it came from.",
      confirmLabel: "Remove",
      danger: true,
      checks: isRequirement
        ? [
            { id: "rules", label: "Also delete the rules it produced", hint: "NFRs, business rules and constraints leave the rule pool." },
            { id: "frs", label: "Also delete the FRs it produced", hint: "Confirm or keep the FRs first if you still want them." },
          ]
        : [],
    });
    if (answer === null) return;
    if (project.id !== 0 && source.id > 0) {
      try {
        const query = new URLSearchParams();
        if (answer.includes("rules")) query.set("delete_rules", "true");
        if (answer.includes("frs")) query.set("delete_frs", "true");
        const suffix = query.toString();
        await apiRequest<void>(`/api/projects/${project.id}/documents/${source.id}${suffix ? `?${suffix}` : ""}`, { method: "DELETE" });
      } catch (err) {
        setSourceError(err instanceof Error ? err.message : "Failed to remove document.");
        return;
      }
    }
    setSources((current) => current.filter((item) => item.id !== source.id));
  }

  async function sendMessage(requestedPrompt?: string) {
    const prompt = (requestedPrompt ?? message).trim();
    if (!prompt || isChatGenerating || chatAbort.current) return;

    const userMsgId = Date.now();
    const assistantMsgId = userMsgId + 1;

    setMessages((current) => [
      ...current,
      { id: userMsgId, role: "user", text: prompt },
    ]);
    if (requestedPrompt === undefined) setMessage("");
    if (requestedPrompt === undefined && textareaRef.current) {
      textareaRef.current.style.height = "auto";
    }
    setIsChatGenerating(true);
    setAgentSteps([]);
    let steps: AgentProgress[] = [];
    const controller = new AbortController();
    chatAbort.current = controller;

    try {
      const historyPayload = messages.slice(-6).map((m) => ({
        role: m.role,
        content: m.text,
      }));

      if (CHART_PATTERN.test(prompt)) {
        try {
          const chart = await apiRequest<ChartSpec>(`/api/projects/${project.id}/charts`, {
            method: "POST",
            signal: controller.signal,
            body: JSON.stringify({ question: prompt }),
          });
          if (controller.signal.aborted) return;
          setMessages((current) => [...current, { id: assistantMsgId, role: "assistant", text: chart.title, chart, sources: [] }]);
          return;
        } catch (err) {
          if (controller.signal.aborted) return;
          if ((err as { status?: number }).status !== 404) throw err;
        }
      }

      type Reply = {
        answer: string;
        sources: ChatSource[];
        requirements?: RequirementRef[];
        answer_path?: ChatAnswerPath | null;
        verification?: VerificationReport | null;
        model: string;
        provider: string;
      };
      const res = await apiRequest<Reply>(`/api/projects/${project.id}/chat`, {
        method: "POST",
        signal: controller.signal,
        body: JSON.stringify({
          query: prompt,
          history: historyPayload,
          top_k: 5,
          mode: "hybrid",
        }),
      }, (event) => {
        if (controller.signal.aborted || chatAbort.current !== controller) return;
        steps = [...steps.filter((step) => step.id !== event.id), event];
        setAgentSteps(steps);
      });

      if (controller.signal.aborted) return;
      const assistantMsg: ChatMessage = {
        id: assistantMsgId,
        role: "assistant",
        text: res.answer,
        query: prompt,
        sources: res.sources,
        requirements: res.requirements,
        answer_path: res.answer_path,
        verification: res.verification,
        steps,
      };

      setMessages((current) => [...current, assistantMsg]);
    } catch (err) {
      if (controller.signal.aborted) return;
      const errMsg = err instanceof Error ? err.message : "Failed to generate answer.";
      const errorMsg: ChatMessage = {
        id: assistantMsgId,
        role: "assistant",
        text: errMsg,
        isError: true,
        steps: steps.map((step) => step.status === "running" ? { ...step, status: "failed" } : step),
      };
      setMessages((current) => [...current, errorMsg]);
    } finally {
      if (chatAbort.current === controller) {
        chatAbort.current = null;
        setIsChatGenerating(false);
      }
    }
  }

  function clampPanelWidth(proposed: number) {
    const minimum = 420;
    const availableWidth = projectGrid.current?.clientWidth ?? 1200;
    // Left navigation is 56px, panel-resizer is 12px, grid padding is 24px, minimum chat panel is 360px
    const maximum = Math.max(minimum, availableWidth - 56 - 12 - 24 - 360);
    return Math.min(maximum, Math.max(minimum, proposed));
  }

  function startResize(event: React.PointerEvent<HTMLDivElement>) {
    if (event.button !== 0) return;
    event.preventDefault();
    const startX = event.clientX;
    const startingWidths = panelWidths;
    document.body.classList.add("is-resizing-panels");

    function movePanel(moveEvent: PointerEvent) {
      const distance = moveEvent.clientX - startX;
      const proposed = startingWidths.right - distance;
      setPanelWidths({ right: clampPanelWidth(proposed) });
    }

    function finishResize() {
      document.body.classList.remove("is-resizing-panels");
      window.removeEventListener("pointermove", movePanel);
      window.removeEventListener("pointerup", finishResize);
      window.removeEventListener("pointercancel", finishResize);
    }

    window.addEventListener("pointermove", movePanel);
    window.addEventListener("pointerup", finishResize);
    window.addEventListener("pointercancel", finishResize);
  }

  function resizeWithKeyboard(event: React.KeyboardEvent<HTMLDivElement>) {
    if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") return;
    event.preventDefault();
    const direction = event.key === "ArrowRight" ? 1 : -1;
    const delta = direction * -20;
    setPanelWidths((current) => ({ right: clampPanelWidth(current.right + delta) }));
  }

  function renderCard(source: ProjectSource) {
    return (
      <div
        className="fs-card clickable"
        key={source.id}
        role="button"
        tabIndex={0}
        aria-label={`View chunks for ${source.name}`}
        onClick={() => setActiveChunkFile(source)}
        onKeyDown={(e) => {
          if (e.target !== e.currentTarget) return;
          if (e.key === "Enter" || e.key === " ") {
            e.preventDefault();
            setActiveChunkFile(source);
          }
        }}
      >
        <div className="fs-card-top">
          <span className="fs-card-ext">
            {source.name.includes(".") ? source.name.split(".").pop()?.toUpperCase() : "FILE"}
          </span>
          <button
            type="button"
            className="fs-card-del"
            onClick={(e) => {
              e.stopPropagation();
              removeSource(source);
            }}
            aria-label={`Delete ${source.name}`}
            title="Delete file"
          >
            <CloseSvg />
          </button>
        </div>
        <div className="fs-card-name" title={source.name}>
          {source.name}
        </div>
        <div className="fs-card-meta">
          {source.status === "failed" ? (
            <span className="fs-card-failed">
              <span className="fs-status-pill failed">
                <span className="fs-status-dot failed" /> Failed
              </span>
              <button
                type="button"
                className="fs-card-retry"
                onClick={(e) => {
                  e.stopPropagation();
                  retrySource(source);
                }}
                disabled={retryingIds.includes(source.id)}
                aria-label={`Retry ${source.name}`}
                title="Process this file again"
              >
                {retryingIds.includes(source.id) ? "Retrying…" : "Retry"}
              </button>
            </span>
          ) : source.status === "processing" ? (
            <span className="fs-status-pill processing">
              <span className="fs-status-dot" />{" "}
              {source.processing_stage === "chunking"
                ? "Chunking..."
                : source.processing_stage === "summary"
                ? "Summarizing..."
                : source.processing_stage === "embedding"
                ? "Embedding..."
                : source.processing_stage === "concepts"
                ? "Extracting concepts..."
                : source.processing_stage === "requirements"
                ? "Extracting requirements..."
                : "Preprocessing..."}
            </span>
          ) : (
            source.meta
          )}
        </div>
      </div>
    );
  }

  function renderGroup(category: DocumentCategory) {
    const group = filteredSources.filter((source) => (source.category ?? "requirements") === category);
    return (
      <section
        className="fs-list"
        aria-label={CATEGORY_LABELS[category]}
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          e.stopPropagation();
          addFiles(e.dataTransfer.files, category);
        }}
      >
        <h3 className="fs-list-title">
          {CATEGORY_LABELS[category]} <b>{group.length}</b>
        </h3>
        {category === "supporting" && (
          <p className="fs-list-note">
            Policies, business rules and API descriptions. They feed matching, but a supporting document never defines functional requirements.
          </p>
        )}
        {group.length ? (
          <div className="fs-grid">{group.map(renderCard)}</div>
        ) : (
          <p className="fs-list-note">{`No ${CATEGORY_LABELS[category].toLowerCase()} yet.`}</p>
        )}
      </section>
    );
  }

  return (
    <main className="project-page">
      <header className="project-topbar">
        <div className="project-identity">
          <button
            className="project-back"
            onMouseDown={(event) => event.preventDefault()}
            onClick={returnToProjects}
            aria-label="Back to projects"
          >
            <span aria-hidden="true"><ArrowLeftSvg /></span>
            <b>Back</b>
          </button>
          <input
            aria-label="Project title"
            value={title}
            onChange={(event) => setTitle(event.target.value)}
            onBlur={saveProjectTitle}
            onKeyDown={(event) => {
              if (event.key === "Enter") event.currentTarget.blur();
            }}
          />
        </div>
        <div className="project-topbar-actions">
          <button
            className="project-settings-btn"
            onClick={() => setShowSettings(true)}
            aria-label="Model Settings"
            title="Model Settings"
          >
            Settings
          </button>
          <strong className="project-user-name">{user.username}</strong>
        </div>
      </header>

      <div
        ref={projectGrid}
        className={`project-grid view-${activeView} mode-${expert} ${expert === "basic" ? "no-right-panel" : ""}`}
        style={{
          "--right-panel-width": `${panelWidths.right}px`,
        } as React.CSSProperties}
      >
        {/* Left Navigation: LLM & File System */}
        <section className="project-panel kb-nav-panel">
          <div className="kb-mode-badge-wrap" title={`Mode: ${EXPERTS[expert]?.label ?? expert}`}>
            <span className={`kb-expert ${expert} active readonly`} aria-label={`Mode: ${EXPERTS[expert]?.label ?? expert}`}>
              {EXPERTS[expert]?.initial}
            </span>
          </div>
          <div className="kb-nav-divider" aria-hidden="true" />
          <div className="kb-nav-buttons" role="tablist" aria-label="Views">
            <button
              type="button"
              role="tab"
              aria-label="LLM"
              aria-selected={activeView === "chat"}
              className={`kb-btn ${activeView === "chat" ? "active" : ""}`}
              onClick={() => switchView("chat")}
              title="LLM"
            >
              <ChatSvg className="kb-btn-svg" />
            </button>
            <button
              type="button"
              role="tab"
              aria-label="File System"
              aria-selected={activeView === "files"}
              className={`kb-btn ${activeView === "files" ? "active" : ""}`}
              onClick={() => switchView("files")}
              title="File System"
            >
              <FolderSvg className="kb-btn-svg" />
            </button>
            {expert === "academic" && (
              <button
                type="button"
                role="tab"
                aria-label="Mind Map"
                aria-selected={activeView === "map"}
                className={`kb-btn ${activeView === "map" ? "active" : ""}`}
                onClick={() => switchView("map")}
                title="Mind Map"
              >
                <MapSvg className="kb-btn-svg" />
              </button>
            )}
            {expert === "requirement" && (
              <button
                type="button"
                role="tab"
                aria-label="Functional requirements"
                aria-selected={activeView === "frs"}
                className={`kb-btn ${activeView === "frs" ? "active" : ""}`}
                onClick={() => switchView("frs")}
                title="Functional requirements"
              >
                <SparkSvg className="kb-btn-svg" />
              </button>
            )}
          </div>
        </section>

        {activeView === "frs" ? (
          <FrPanel projectId={project.id} title={title} />
        ) : activeView === "map" && expert === "academic" ? (
          <MindMapPanel projectId={project.id} title={title} onOpenSettings={() => setShowSettings(true)} />
        ) : activeView === "chat" ? (
          <>
            <section className="project-panel chat-panel">
              <PanelHeader title="Chat">
                <span className={`expert-chip ${expert}`}>
                  <i aria-hidden="true">{EXPERTS[expert]?.initial}</i>
                  {EXPERTS[expert]?.label} Mode
                </span>
              </PanelHeader>
              <div
                ref={chatContentRef}
                className={`chat-content ${messages.length ? "has-messages" : ""}`}
              >
                {messages.length ? (
                  <div className="message-list">
                    {messages.map((item) => (
                      <article
                        className={`chat-message ${item.role} ${item.isError ? "error" : ""}`}
                        key={item.id}
                      >
                        <span className={item.role === "assistant" ? `chat-avatar ${expert}` : "chat-avatar user"}>
                          {item.role === "assistant" ? EXPERTS[expert].initial : user.username.charAt(0).toUpperCase()}
                        </span>
                        <div className="chat-message-body">
                          <AgentSteps steps={item.steps ?? []} />
                          {item.chart
                            ? <ChartCard chart={item.chart} />
                            : item.role === "assistant" && !item.isError
                              ? <section className="chat-answer" aria-label="Answer">
                                  <div className="chat-section-label answer-label">Answer</div>
                                  <VerificationNotice report={item.verification} />
                                  <ChatMarkdown text={item.text} />
                                </section>
                              : <p>{item.text}</p>}
                          {item.isError && /LLM not configured|No LLM settings|(?:configure|add|enter).*Settings|API key.*missing|not configured/i.test(item.text) && (
                            <button
                              type="button"
                              className="chat-fix-btn"
                              onClick={() => setShowSettings(true)}
                            >
                              <GearSvg /> Configure LLM in Settings
                            </button>
                          )}
                          {!item.isError && item.role === "assistant" && (
                            <VerificationAccordion report={item.verification} sources={item.sources ?? []} />
                          )}
                          {!item.isError && (
                            <SourcesAccordion sources={item.sources ?? []} answerPath={item.answer_path} />
                          )}
                          {!item.isError && item.requirements && item.requirements.length > 0 && (
                            <ul className="chat-reqs" aria-label="Requirements used">
                              {item.requirements.map((ref) => (
                                <li key={ref.id}>
                                  <button
                                    type="button"
                                    className={`chat-req ${ref.kind}`}
                                    title={ref.filename}
                                    onClick={() => setFocusRequirement({ id: ref.id, nonce: Date.now() })}
                                  >
                                    <code>{ref.code || `#${ref.id}`}</code> {ref.title}
                                  </button>
                                </li>
                              ))}
                            </ul>
                          )}
                          {item.role === "assistant" && !item.isError && item.query && (
                            <KnowledgeExpansion projectId={project.id} query={item.query} answer={item.text} />
                          )}
                        </div>
                      </article>
                    ))}
                    {isChatGenerating && (
                      <article className="chat-message assistant generating">
                        <span className={`chat-avatar ${expert}`}>{EXPERTS[expert].initial}</span>
                        <div className="chat-message-body">
                          <div className="chat-generating-indicator">
                            <span className="generating-pulse" />
                            <span>{agentSteps.length ? "Agent is working…" : "Waiting for response…"}</span>
                          </div>
                          <AgentSteps steps={agentSteps} live />
                        </div>
                      </article>
                    )}
                    <div ref={messagesEndRef} style={{ height: "1px", width: "100%", flexShrink: 0 }} />
                  </div>
                ) : (
                  <div className="project-intro">
                    <h1>{title}</h1>
                    <p>
                      {sources.length} source{sources.length === 1 ? "" : "s"} · {EXPERTS[expert]?.label} Mode
                    </p>
                    <p className="intro-lead">{EXPERTS[expert].intro}</p>
                    <div className="intro-suggestions" aria-label="Suggested questions">
                      {[
                        ...(tables.length ? [`Chart ${tables[0].title || `the table in ${tables[0].filename}`}`] : []),
                        ...EXPERTS[expert].suggestions(sources[0]?.name),
                      ].map((suggestion) => (
                        <button
                          type="button"
                          key={suggestion}
                          onClick={() => {
                            setMessage(suggestion);
                            textareaRef.current?.focus();
                          }}
                        >
                          {suggestion}
                        </button>
                      ))}
                    </div>
                  </div>
                )}
              </div>
              <div className="chat-composer">
                <textarea
                  ref={textareaRef}
                  rows={1}
                  value={message}
                  disabled={isChatGenerating}
                  onChange={(event) => {
                    setMessage(event.target.value);
                    event.target.style.height = "auto";
                    event.target.style.height = `${Math.min(event.target.scrollHeight, 120)}px`;
                  }}
                  onKeyDown={(event) => {
                    if (event.key === "Enter" && !event.shiftKey) {
                      event.preventDefault();
                      sendMessage();
                    }
                  }}
                  placeholder={
                    isChatGenerating ? "AI is generating response..." : "Ask your expert team..."
                  }
                />
                <div className="composer-meta">
                  <span>
                    {sources.length} source{sources.length === 1 ? "" : "s"}
                  </span>
                  <span>·</span>
                  <span>Hybrid retrieval</span>
                </div>
                <button
                  onClick={() => void sendMessage()}
                  disabled={!message.trim() || isChatGenerating}
                  aria-label="Send message"
                >
                  {isChatGenerating ? "…" : "↑"}
                </button>
              </div>
            </section>

            {expert !== "basic" && (
              <>
                <div
                  className="panel-resizer"
                  role="separator"
                  aria-label="Resize study panel"
                  aria-orientation="vertical"
                  aria-valuemin={420}
                  aria-valuenow={panelWidths.right}
                  tabIndex={0}
                  onPointerDown={(event) => startResize(event)}
                  onKeyDown={(event) => resizeWithKeyboard(event)}
                >
                  <span />
                </div>

                {expert === "academic" ? (
                  <StudyPanel
                    projectId={project.id}
                    sourceRevision={sources.map(source => `${source.id}:${source.status}:${source.processing_stage}`).join("|")}
                    onOpenSettings={() => setShowSettings(true)}
                    reviewBusy={isChatGenerating}
                    onReviewMistakes={(prompt) => {
                      switchView("chat");
                      void sendMessage(prompt ?? "Help me review my saved Flashcard, Quiz and Assessment mistakes in this project. Check my actual attempts, including later correct answers, and use the course sources to diagnose one likely difficulty. Ask a diagnostic question if needed, then help me practise one question at a time without revealing the answer first. If there are no saved mistakes, tell me rather than inventing any.");
                    }}
                  />
                ) : expert === "requirement" ? (
                  <RequirementPanel
                    projectId={project.id}
                    refreshKey={sources.filter((source) => source.status === "ready").length}
                    focus={focusRequirement}
                    onOpenSettings={() => setShowSettings(true)}
                    onOpenFrs={() => switchView("frs")}
                  />
                ) : (
                  <ExpertPlaceholder expert={expert} />
                )}
              </>
            )}
          </>
        ) : (
          <section className="project-panel files-panel">
            <div className="fs-toolbar">
              <div className="fs-toolbar-lead">
                <button
                  type="button"
                  className="fs-add-btn"
                  onClick={() => fileInput.current?.click()}
                >
                  {isRequirement ? "Add requirement files" : "Add files"}
                </button>
                {isRequirement && (
                  <button
                    type="button"
                    className="fs-add-btn fs-add-btn-alt"
                    onClick={() => supportingInput.current?.click()}
                  >
                    Add supporting files
                  </button>
                )}
                {isRequirement && (
                  <span className="fs-toolbar-hint">
                    Remove a file when you are done with it. Its FRs and rules stay until you ask for them to go.
                  </span>
                )}
              </div>
              <div className="fs-filter">
                <input
                  type="text"
                  value={sourceQuery}
                  onChange={(e) => setSourceQuery(e.target.value)}
                  placeholder="Filter..."
                  aria-label="Filter files"
                />
                {sourceQuery && (
                  <button
                    type="button"
                    className="fs-filter-clear"
                    onClick={() => setSourceQuery("")}
                    aria-label="Clear filter"
                  >
                    <CloseSvg />
                  </button>
                )}
              </div>
            </div>
            {sourceError && (
              <div
                style={{
                  color: "#d9383a",
                  fontSize: "0.82rem",
                  padding: "6px 12px",
                  background: "#fef2f2",
                  borderRadius: "8px",
                  margin: "6px 0",
                }}
              >
                {sourceError}
              </div>
            )}

            <div
              className="fs-body"
              onDragOver={(e) => {
                e.preventDefault();
              }}
              onDrop={(e) => {
                e.preventDefault();
                addFiles(e.dataTransfer.files, "requirements");
              }}
            >
              {sourcesLoading ? (
                <div className="fs-empty">
                  <p>Loading files from storage...</p>
                </div>
              ) : isRequirement ? (
                sources.length ? (
                  filteredSources.length ? (
                    <>
                      {renderGroup("requirements")}
                      {renderGroup("supporting")}
                    </>
                  ) : (
                    <div className="fs-empty">
                      <p>No files match “{sourceQuery}”</p>
                    </div>
                  )
                ) : (
                  <div className="fs-empty">
                    <p>No activated documents yet. Add files to start.</p>
                    <p className="fs-empty-hint">
                      Upload the user requirement document (URS/SRS) as a requirement document — its requirements become
                      version 1. Supporting documents (policy, interface, API) feed matching without defining requirements.
                    </p>
                  </div>
                )
              ) : filteredSources.length ? (
                <section className="fs-list" aria-label="Activated documents">
                  <h3 className="fs-list-title">
                    Activated documents <b>{filteredSources.length}</b>
                  </h3>
                  <div className="fs-grid">{filteredSources.map(renderCard)}</div>
                </section>
              ) : (
                <div className="fs-empty">
                  {sources.length ? (
                    <p>No files match “{sourceQuery}”</p>
                  ) : (
                    <p>No activated documents yet. Add files to start.</p>
                  )}
                </div>
              )}
            </div>
          </section>
        )}
      </div>

      {showSettings && <SettingsDialog onClose={() => setShowSettings(false)} />}
      {activeChunkFile && (
        <ChunkViewerDialog
          file={activeChunkFile}
          projectId={project.id}
          onClose={() => setActiveChunkFile(null)}
          onOpenSettings={() => setShowSettings(true)}
          onRetry={() => retrySource(activeChunkFile)}
          retrying={retryingIds.includes(activeChunkFile.id)}
        />
      )}
      {askDialog}
      <input
        ref={fileInput}
        className="hidden-file"
        type="file"
        multiple
        accept=".pdf,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.md,.markdown,.txt"
        onChange={(event) => addFiles(event.target.files, "requirements")}
      />
      <input
        ref={supportingInput}
        className="hidden-file"
        type="file"
        multiple
        accept=".pdf,.doc,.docx,.ppt,.pptx,.xls,.xlsx,.md,.markdown,.txt"
        onChange={(event) => addFiles(event.target.files, "supporting")}
      />
    </main>
  );
}
