import type { AgentProgress } from "../../types";
import { ChatMarkdown } from "./ChatMarkdown";

function fieldLabel(key: string) {
  return ({ query: "Search query", document_ids: "Documents", top_k: "Maximum results",
    chunk_index: "Chunk", document_id: "Document ID", total_chunks: "Total chunks" } as Record<string, string>)[key]
    ?? key.replace(/_/g, " ").replace(/^./, (letter) => letter.toUpperCase());
}

function ActivityValue({ value }: { value: unknown }) {
  if (value === null || value === undefined) return <span>None</span>;
  if (Array.isArray(value)) {
    if (!value.length) return <span>None specified</span>;
    return <div className="agent-value-list">{value.map((item, index) => <div key={index} className="agent-value-item"><ActivityValue value={item} /></div>)}</div>;
  }
  if (typeof value === "object") {
    const record = value as Record<string, unknown>;
    if (typeof record.filename === "string" && typeof record.content === "string") {
      return <details className="agent-source" open>
        <summary><span>{record.filename}</span>{typeof record.chunk_index === "number" && <span>Chunk #{record.chunk_index}</span>}
          {typeof record.score === "number" && <span>Score {record.score.toFixed(4)}</span>}</summary>
        <div className="agent-source-passage"><ChatMarkdown text={record.content} /></div>
      </details>;
    }
    return <dl className="agent-fields">{Object.entries(record).map(([key, item]) =>
      <div key={key}><dt>{fieldLabel(key)}</dt><dd><ActivityValue value={item} /></dd></div>)}</dl>;
  }
  return typeof value === "string" ? <ChatMarkdown text={value} /> : <span>{String(value)}</span>;
}

function ActivityPayload({ text }: { text: string }) {
  let value: unknown = text;
  try { value = JSON.parse(text); } catch { /* Plain-text updates remain readable. */ }
  return <div className="agent-payload"><ActivityValue value={value} /></div>;
}

function label(step: AgentProgress) {
  if (step.stage === "retrieval") return "Using RAG · search_knowledge";
  if (step.stage === "tool") return `Calling ${step.tool}`;
  if (step.stage === "validation") return "Validating sources";
  return "Model · generating response or selecting tools";
}

export function AgentSteps({ steps, live = false }: { steps: AgentProgress[]; live?: boolean }) {
  if (!steps.length) return null;
  const list = <ol className="agent-steps-list">
    {steps.map((step) => <li key={step.id} data-status={step.status}>
      <div className="agent-step-content">
        <span>{label(step)}</span>
        {step.request && <section><h4>Request</h4><ActivityPayload text={step.request} /></section>}
        {step.response && <section><h4>{step.tool ? "Tool result" : "Agent update"}</h4><ActivityPayload text={step.response} /></section>}
      </div>
      <small>{step.status === "running" ? "In progress" : step.status === "completed" ? "Done" : "Failed"}</small>
    </li>)}
  </ol>;
  return live
    ? <div className="agent-steps" role="status" aria-live="polite"><div className="chat-section-label thinking-label">Thinking</div>{list}</div>
    : <details className="agent-steps" open><summary className="thinking-label">Thinking <span className="thinking-count">· {steps.length} {steps.length === 1 ? "step" : "steps"}</span></summary>{list}</details>;
}
