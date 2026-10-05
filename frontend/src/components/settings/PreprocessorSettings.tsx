import React from "react";
import type { PreprocessorFileType, PreprocessorSettings as PreprocessorSettingsData } from "../../types";
import { apiRequest } from "../../api/client";

type Notice = { kind: "saved" | "error"; text: string };

function badgeText(fileType: PreprocessorFileType) {
  if (fileType.id === "markdown") return "MD";
  return fileType.extensions.map((extension) => extension.replace(/^\./, "").toUpperCase()).join("/");
}

function selectedTool(fileType: PreprocessorFileType) {
  return fileType.tools.find((tool) => tool.id === fileType.selected_tool);
}

export function PreprocessorSettings() {
  const [fileTypes, setFileTypes] = React.useState<PreprocessorFileType[] | null>(null);
  const [loadError, setLoadError] = React.useState("");
  const [activeId, setActiveId] = React.useState<string | null>(null);
  const [savingTool, setSavingTool] = React.useState<string | null>(null);
  const [notice, setNotice] = React.useState<Notice | null>(null);

  React.useEffect(() => {
    apiRequest<PreprocessorSettingsData>("/api/settings/preprocessors")
      .then((settings) => setFileTypes(settings.file_types))
      .catch((err) => setLoadError(err instanceof Error ? err.message : "Unable to load pre-processor settings."));
  }, []);

  const active = fileTypes?.find((fileType) => fileType.id === activeId) ?? null;

  function selectFileType(id: string) {
    setActiveId(id);
    setNotice(null);
  }

  async function chooseTool(fileType: PreprocessorFileType, toolId: string) {
    if (toolId === fileType.selected_tool || savingTool) return;
    setSavingTool(toolId);
    setNotice(null);
    try {
      await apiRequest(`/api/settings/preprocessors/${fileType.id}`, {
        method: "PATCH",
        body: JSON.stringify({ tool: toolId }),
      });
      setFileTypes((current) =>
        current ? current.map((item) => (item.id === fileType.id ? { ...item, selected_tool: toolId } : item)) : current
      );
      const label = fileType.tools.find((tool) => tool.id === toolId)?.label ?? toolId;
      setNotice({ kind: "saved", text: `${fileType.label} files you upload from now on will use ${label}.` });
    } catch (err) {
      setNotice({ kind: "error", text: err instanceof Error ? err.message : "Unable to save this choice." });
    } finally {
      setSavingTool(null);
    }
  }

  return (
    <div className="preprocessor-settings">
      <div className="modal-tab-header">
        <h3>File Pre-processor</h3>
        <p>
          Choose how each type of file is turned into Markdown before it is chunked. Changes apply to files you upload
          from now on.
        </p>
      </div>

      {loadError ? (
        <p className="pp-notice error" role="alert">
          {loadError}
        </p>
      ) : !fileTypes ? (
        <div className="settings-loading">Loading pre-processors...</div>
      ) : (
        <>
          <div className="pp-type-grid">
            {fileTypes.map((fileType) => {
              const tool = selectedTool(fileType);
              const notReady = tool !== undefined && !tool.available;
              return (
                <button
                  key={fileType.id}
                  type="button"
                  className={`pp-type-card ${fileType.id === activeId ? "active" : ""}`}
                  aria-pressed={fileType.id === activeId}
                  onClick={() => selectFileType(fileType.id)}
                >
                  <span className={`pp-type-badge pp-badge-${fileType.id}`} aria-hidden="true">
                    {badgeText(fileType)}
                  </span>
                  <span className="pp-type-name">{fileType.label}</span>
                  <span className="pp-type-ext">{fileType.extensions.join(" ")}</span>
                  <span className={`pp-type-tool ${notReady ? "warn" : ""}`}>
                    {tool?.label ?? fileType.selected_tool}
                    {notReady && <span className="pp-type-chip">Not ready</span>}
                  </span>
                </button>
              );
            })}
          </div>

          {active ? (
            <section className="pp-tools" aria-label={`${active.label} pre-processors`}>
              <h4>Pre-processor for {active.label} files</h4>
              <div className="pp-tool-list" role="radiogroup" aria-label={`Pre-processor for ${active.label} files`}>
                {active.tools.map((tool) => {
                  const selected = tool.id === active.selected_tool;
                  return (
                    <button
                      key={tool.id}
                      type="button"
                      role="radio"
                      aria-checked={selected}
                      className={`pp-tool ${selected ? "selected" : ""}`}
                      disabled={savingTool !== null}
                      onClick={() => chooseTool(active, tool.id)}
                    >
                      <span className="pp-tool-check" aria-hidden="true" />
                      <span className="pp-tool-body">
                        <span className="pp-tool-name">
                          {tool.label}
                          {tool.id === active.default_tool && <span className="pp-tag">Default</span>}
                          {savingTool === tool.id && <span className="pp-saving">Saving...</span>}
                        </span>
                        <span className="pp-tool-desc">{tool.description}</span>
                        {!tool.available && (
                          <span className="pp-tool-warning">{tool.status_message || "Not available right now."}</span>
                        )}
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          ) : (
            <p className="pp-hint">Select a file type to see the tools that can process it.</p>
          )}

          {notice && (
            <p className={`pp-notice ${notice.kind}`} role={notice.kind === "error" ? "alert" : "status"}>
              {notice.text}
            </p>
          )}
        </>
      )}
    </div>
  );
}
