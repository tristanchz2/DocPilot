import React from "react";
import type { AskOptions, AssessmentAttempt, AssessmentDetail, AssessmentSummary, Blueprint, TemplateParse } from "../../../types";
import { API_URL, apiError, apiRequest } from "../../../api/client";
import { DocumentSvg, GearSvg, PlusSvg, SparkSvg, TrashSvg } from "../../common/Icons";
import { BlueprintBuilder, blankSection } from "./BlueprintBuilder";
import { ExamRunner } from "./ExamRunner";
import { AssessmentResult } from "./AssessmentResult";

type View = { kind: "list" } | { kind: "build"; blueprint: Blueprint; templateName?: string; notes?: string[] } | { kind: "take"; attempt: AssessmentAttempt; title: string } | { kind: "result"; attempt: AssessmentAttempt; title: string };

const STARTER: Blueprint = { title: "", duration_minutes: 30, sections: [blankSection("mcq"), blankSection("short")] };

export function formatWhen(iso: string) {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "";
  const pad = (value: number) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function describe(entry: AssessmentSummary) {
  const parts = [`${entry.question_count} question${entry.question_count === 1 ? "" : "s"}`, `${entry.total_marks} mark${entry.total_marks === 1 ? "" : "s"}`];
  parts.push(entry.duration_minutes ? `${entry.duration_minutes} min` : "untimed");
  if (entry.source === "template" && entry.template_name) parts.push(`from ${entry.template_name}`);
  return parts.join(" · ");
}

export function AssessmentPanel({
  projectId,
  confirm,
  onOpenSettings,
  onViewChange,
}: {
  projectId: number;
  confirm: (options: AskOptions) => Promise<boolean>;
  onOpenSettings?: () => void;
  onViewChange?: (taking: boolean) => void;
}) {
  const [list, setList] = React.useState<AssessmentSummary[]>([]);
  const [loading, setLoading] = React.useState(true);
  const [view, setView] = React.useState<View>({ kind: "list" });
  const [busy, setBusy] = React.useState(false);
  const [error, setError] = React.useState("");
  const [notice, setNotice] = React.useState("");
  const templateInput = React.useRef<HTMLInputElement>(null);
  const base = `/api/projects/${projectId}/study/assessments`;

  const reload = React.useCallback(async () => {
    try {
      setList(await apiRequest<AssessmentSummary[]>(base));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't load the assessments.");
    } finally {
      setLoading(false);
    }
  }, [base]);

  React.useEffect(() => {
    reload();
  }, [reload]);

  React.useEffect(() => {
    onViewChange?.(view.kind === "take");
  }, [view.kind, onViewChange]);

  const generating = list.some((entry) => entry.status === "generating");
  React.useEffect(() => {
    if (!generating) return;
    const timer = setInterval(reload, 2000);
    return () => clearInterval(timer);
  }, [generating, reload]);

  async function generate(blueprint: Blueprint, templateName?: string) {
    setBusy(true);
    setError("");
    try {
      await apiRequest<AssessmentDetail>(base, {
        method: "POST",
        body: JSON.stringify({ blueprint, source: templateName ? "template" : "builder", template_name: templateName ?? "" }),
      });
      setView({ kind: "list" });
      setNotice("Writing the questions from your files. The paper appears below when it's ready.");
      await reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't start the assessment.");
    } finally {
      setBusy(false);
    }
  }

  async function readTemplate(file: File) {
    setBusy(true);
    setError("");
    setNotice("");
    const body = new FormData();
    body.append("file", file);
    try {
      const response = await fetch(`${API_URL}${base}/template`, { method: "POST", credentials: "include", body });
      if (!response.ok) {
        const payload = await response.json().catch(() => null);
        throw new Error(apiError(payload, `Couldn't read ${file.name}.`));
      }
      const parsed: TemplateParse = await response.json();
      setView({ kind: "build", blueprint: parsed.blueprint, templateName: parsed.template_name, notes: parsed.notes });
    } catch (err) {
      setError(err instanceof Error ? err.message : `Couldn't read ${file.name}.`);
    } finally {
      setBusy(false);
      if (templateInput.current) templateInput.current.value = "";
    }
  }

  async function take(entry: AssessmentSummary) {
    setBusy(true);
    setError("");
    try {
      const attempt = await apiRequest<AssessmentAttempt>(`${base}/${entry.id}/attempts`, { method: "POST" });
      setView({ kind: "take", attempt, title: entry.title });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't start the attempt.");
    } finally {
      setBusy(false);
    }
  }

  async function review(entry: AssessmentSummary) {
    if (!entry.latest_attempt) return;
    setBusy(true);
    setError("");
    try {
      const attempt = await apiRequest<AssessmentAttempt>(`${base}/${entry.id}/attempts/${entry.latest_attempt.id}`);
      if (attempt.status === "in_progress") setView({ kind: "take", attempt, title: entry.title });
      else setView({ kind: "result", attempt, title: entry.title });
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't open the attempt.");
    } finally {
      setBusy(false);
    }
  }

  async function markAgain(attempt: AssessmentAttempt, title: string) {
    setBusy(true);
    setError("");
    try {
      const marked = await apiRequest<AssessmentAttempt>(`${base}/${attempt.assessment_id}/attempts/${attempt.id}/mark`, { method: "POST" });
      setView({ kind: "result", attempt: marked, title });
      reload();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't mark the attempt.");
    } finally {
      setBusy(false);
    }
  }

  async function remove(entry: AssessmentSummary) {
    const confirmed = await confirm({
      kicker: "REMOVE",
      title: `Remove “${entry.title}”?`,
      message: "The paper and every attempt at it go with it.",
      confirmLabel: "Remove",
      danger: true,
    });
    if (!confirmed) return;
    try {
      await apiRequest<void>(`${base}/${entry.id}`, { method: "DELETE" });
      setList((current) => current.filter((item) => item.id !== entry.id));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Couldn't remove the assessment.");
    }
  }

  const needsSettings = /settings|api key|llm|ollama|chat model/i.test(error);
  const errorBlock = error && (
    <div className="study-error" role="alert">
      {error}
      {needsSettings && onOpenSettings && (
        <button type="button" className="chat-fix-btn" onClick={onOpenSettings}>
          <GearSvg /> Configure LLM in Settings
        </button>
      )}
    </div>
  );

  if (view.kind === "build") {
    return (
      <div className="study-panel-body">
        {errorBlock}
        <BlueprintBuilder
          key={view.templateName ?? "builder"}
          initial={view.blueprint}
          templateName={view.templateName}
          notes={view.notes}
          busy={busy}
          onGenerate={(blueprint) => generate(blueprint, view.templateName)}
          onCancel={() => setView({ kind: "list" })}
        />
      </div>
    );
  }

  if (view.kind === "take") {
    return (
      <div className="study-panel-body asm-taking">
        {errorBlock}
        <ExamRunner
          projectId={projectId}
          attempt={view.attempt}
          title={view.title}
          confirm={confirm}
          onSubmitted={(result) => {
            setView({ kind: "result", attempt: result, title: view.title });
            reload();
          }}
          onError={setError}
        />
      </div>
    );
  }

  if (view.kind === "result") {
    const entry = list.find((item) => item.id === view.attempt.assessment_id);
    return (
      <div className="study-panel-body">
        {errorBlock}
        <AssessmentResult
          attempt={view.attempt}
          title={view.title}
          marking={busy}
          onMarkAgain={() => markAgain(view.attempt, view.title)}
          onRetake={() => (entry ? take(entry) : setView({ kind: "list" }))}
          onBack={() => setView({ kind: "list" })}
        />
      </div>
    );
  }

  return (
    <div className="study-panel-body">
      {errorBlock}
      {notice && (
        <div className="study-notice" role="status">
          {notice}
        </div>
      )}
      <div className="asm-start" role="group" aria-label="New assessment">
        <button type="button" className="asm-start-card" onClick={() => setView({ kind: "build", blueprint: STARTER })} disabled={busy}>
          <span className="study-function-icon assessment">
            <PlusSvg />
          </span>
          <span>
            <strong>Build a paper</strong>
            <small>Pick question types, counts and marks, and drag the sections into order.</small>
          </span>
        </button>
        <button type="button" className="asm-start-card" onClick={() => templateInput.current?.click()} disabled={busy}>
          <span className="study-function-icon template">
            <DocumentSvg />
          </span>
          <span>
            <strong>{busy ? "Reading the template…" : "Follow a template"}</strong>
            <small>Upload a past paper or template. Its sections, counts and marks become the blueprint.</small>
          </span>
        </button>
        <input
          ref={templateInput}
          className="hidden-file"
          type="file"
          accept=".pdf,.doc,.docx,.ppt,.pptx,.md,.markdown,.txt"
          aria-label="Template file"
          onChange={(event) => {
            const file = event.target.files?.[0];
            if (file) readTemplate(file);
          }}
        />
      </div>
      {loading ? (
        <p className="study-summary">Loading…</p>
      ) : list.length === 0 ? (
        <div className="studio-empty">
          <span>
            <SparkSvg />
          </span>
          <strong>No assessments yet</strong>
          <p>Build a paper or upload a template. Every question is written from your files and kept here so you can take it again later.</p>
        </div>
      ) : (
        <ul className="asm-list" aria-label="Assessments">
          {list.map((entry) => (
            <li key={entry.id} className={`asm-entry ${entry.status}`}>
              <div className="asm-entry-main">
                <strong>{entry.title}</strong>
                <span>
                  {formatWhen(entry.created_at)} · {describe(entry)}
                </span>
                {entry.status === "generating" && (
                  <span className="asm-entry-status">
                    <i className="req-progress-dot" aria-hidden="true" /> Writing the questions…
                  </span>
                )}
                {entry.status === "failed" && <span className="asm-entry-status failed">{entry.error_message || "Generation failed."}</span>}
                {entry.status === "ready" && entry.dropped > 0 && (
                  <span className="asm-entry-status">
                    {entry.dropped} question{entry.dropped === 1 ? " was" : "s were"} dropped because the passages didn't support {entry.dropped === 1 ? "its" : "their"} answers.
                  </span>
                )}
                {entry.latest_attempt && (
                  <span className={`asm-entry-score ${entry.latest_attempt.status}`}>
                    {entry.latest_attempt.status === "marked" && entry.latest_attempt.score !== null
                      ? `Latest: ${entry.latest_attempt.score} / ${entry.latest_attempt.total}`
                      : entry.latest_attempt.status === "submitted"
                      ? "Latest attempt: marking unfinished"
                      : "An attempt is in progress"}
                    {entry.attempts > 1 ? ` · ${entry.attempts} attempts` : ""}
                  </span>
                )}
              </div>
              <div className="asm-entry-actions">
                {entry.status === "ready" && (
                  <button type="button" className="study-generate" onClick={() => take(entry)} disabled={busy}>
                    {entry.latest_attempt?.status === "in_progress" ? "Start again" : entry.attempts ? "Take again" : "Take"}
                  </button>
                )}
                {entry.latest_attempt && (
                  <button type="button" className="study-secondary" onClick={() => review(entry)} disabled={busy}>
                    {entry.latest_attempt.status === "in_progress" ? "Resume" : "Review"}
                  </button>
                )}
                <button type="button" className="asm-entry-delete" onClick={() => remove(entry)} aria-label={`Remove ${entry.title}`} title="Remove">
                  <TrashSvg />
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
