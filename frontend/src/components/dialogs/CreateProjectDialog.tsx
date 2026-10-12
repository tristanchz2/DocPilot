import React from "react";
import type { Expert } from "../../types";
import { EXPERT_ORDER, EXPERTS } from "../../experts";
import { useEscapeKey } from "../../hooks/useEscapeKey";

export function CreateProjectDialog({
  onClose,
  onCreate,
}: {
  onClose: () => void;
  onCreate: (title: string, expert: Expert) => Promise<void>;
}) {
  const [title, setTitle] = React.useState("");
  const [mode, setMode] = React.useState<Expert>("basic");
  const [error, setError] = React.useState("");
  const [loading, setLoading] = React.useState(false);

  useEscapeKey(onClose);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError("");
    setLoading(true);
    try {
      await onCreate(title.trim() || "Untitled project", mode);
      onClose();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to create knowledge base.");
      setLoading(false);
    }
  }

  return (
    <div className="dialog-backdrop" role="presentation" onMouseDown={onClose}>
      <section
        className="profile-dialog create-project-dialog"
        role="dialog"
        aria-modal="true"
        aria-labelledby="create-project-dialog-title"
        onMouseDown={(e) => e.stopPropagation()}
      >
        <button className="dialog-close" onClick={onClose} aria-label="Close">
          {"\u00d7"}
        </button>
        <div className="dialog-header-wrap">
          <p className="dialog-kicker">KNOWLEDGE BASE</p>
          <h2 id="create-project-dialog-title">Create Knowledge Base</h2>
          <p className="dialog-subtitle">
            Organize documents into dedicated workspaces with specialized AI modes.
          </p>
        </div>

        <form onSubmit={handleSubmit}>
          {error && (
            <p className="form-error" role="alert">
              {error}
            </p>
          )}

          <div className="form-field">
            <label htmlFor="create-project-title">Name</label>
            <input
              id="create-project-title"
              type="text"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              placeholder="e.g. Course Notes, Project SRS..."
              autoFocus
              maxLength={200}
            />
          </div>

          <div className="form-field">
            <label id="mode-selection-label">Select Mode</label>
            <div className="mode-selection-grid" role="radiogroup" aria-labelledby="mode-selection-label">
              {EXPERT_ORDER.map((key) => {
                const profile = EXPERTS[key];
                const isSelected = mode === key;
                return (
                  <div
                    key={key}
                    role="radio"
                    aria-checked={isSelected}
                    tabIndex={0}
                    className={`mode-card ${key} ${isSelected ? "selected" : ""}`}
                    onClick={() => setMode(key)}
                    onKeyDown={(e) => {
                      if (e.key === " " || e.key === "Enter") {
                        e.preventDefault();
                        setMode(key);
                      }
                    }}
                  >
                    <div className="mode-card-header">
                      <div className="mode-card-header-left">
                        <span className={`mode-card-icon ${key}`}>
                          {profile.initial}
                        </span>
                        <strong className="mode-card-title">{profile.label}</strong>
                      </div>
                      <div
                        className={`mode-card-radio-indicator ${isSelected ? "checked" : ""}`}
                        aria-hidden="true"
                      >
                        {isSelected && (
                          <svg viewBox="0 0 16 16" fill="currentColor">
                            <path d="M13.78 4.22a.75.75 0 0 1 0 1.06l-7.25 7.25a.75.75 0 0 1-1.06 0L2.22 9.28a.751.751 0 0 1 .018-1.042.751.751 0 0 1 1.042-.018L6 10.94l6.72-6.72a.75.75 0 0 1 1.06 0Z" />
                          </svg>
                        )}
                      </div>
                    </div>
                    <p className="mode-card-desc">{profile.tagline}</p>
                  </div>
                );
              })}
            </div>
            <div className="mode-immutable-hint">
              <svg viewBox="0 0 16 16" fill="currentColor" width="13" height="13" aria-hidden="true">
                <path d="M8 1a7 7 0 1 0 0 14A7 7 0 0 0 8 1Zm0 3.5a1 1 0 1 1 0 2 1 1 0 0 1 0-2ZM7 8a1 1 0 0 1 2 0v3.5a1 1 0 1 1-2 0V8Z" />
              </svg>
              <span>Mode is permanent once created and cannot be changed later.</span>
            </div>
          </div>

          <div className="modal-actions-footer">
            <button type="button" className="btn-cancel" onClick={onClose} disabled={loading}>
              Cancel
            </button>
            <button type="submit" className="modal-save-btn" disabled={loading}>
              {loading ? "Creating..." : "Create Knowledge Base"}
            </button>
          </div>
        </form>
      </section>
    </div>
  );
}
