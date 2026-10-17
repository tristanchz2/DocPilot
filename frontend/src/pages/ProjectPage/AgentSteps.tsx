import type { AgentProgress } from "../../types";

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
      <span>{label(step)}</span>
      <small>{step.status === "running" ? "In progress" : step.status === "completed" ? "Done" : "Failed"}</small>
    </li>)}
  </ol>;
  return live
    ? <div className="agent-steps" role="status" aria-live="polite">{list}</div>
    : <details className="agent-steps"><summary>Agent activity · {steps.length} steps</summary>{list}</details>;
}
