import type { AgentProgress } from "../../types";

const short = (text: string, limit = 140) => {
  text = text.replace(/\s+/g, " ").trim();
  return text.length > limit ? `${text.slice(0, limit)}…` : text;
};
function object(value?: string): Record<string, unknown> {
  try {
    const parsed: unknown = JSON.parse(value ?? "");
    return parsed && typeof parsed === "object" && !Array.isArray(parsed) ? parsed as Record<string, unknown> : {};
  } catch { return {}; }
}
function label(step: AgentProgress) {
  if (step.id === "validate-sources") return "Checking source access and versions";
  if (step.id === "query-expansion") return "Preparing search terms";
  if (step.id.startsWith("retrieval-grade-")) return "Assessing retrieved evidence";
  const verification = /^verification-(\d+)/.exec(step.id);
  if (verification) return `Verifying answer · round ${verification[1]}`;
  const revision = /^revision-(\d+)/.exec(step.id);
  if (revision) return `Improving the answer · Revision ${revision[1]}`;
  if (step.stage === "retrieval") return "Finding relevant sources";
  if (step.tool === "list_documents") return "Checking available documents";
  if (step.stage === "tool") return "Reading supporting material";
  if (step.stage === "validation") return "Checking the answer";
  if (step.response?.startsWith("Requested tools:")) return "Choosing supporting material";
  if (step.response?.startsWith("Evidence gathering complete.")) return "Finishing source lookup";
  return "Preparing the answer";
}

// Only selected public activity metadata is displayed, never arbitrary model/tool output.
function detail(step: AgentProgress) {
  if (step.id === "query-expansion" && step.status !== "failed") {
    if (step.status === "running") return "Finding related English terms using document concepts.";
    const result = object(step.response);
    if (result.outcome === "expanded" && Array.isArray(result.terms)) {
      const terms = result.terms.filter((term): term is string => typeof term === "string").slice(0, 5);
      return `Search terms added: ${terms.map(term => short(term, 80)).join(" · ")}`;
    }
    return "Using your original question for search.";
  }
  if (step.status === "failed") {
    const code = object(step.response).error_code;
    if (code === "evidence_budget") return "The evidence limit was reached. Using earlier sources or requesting fewer passages.";
    if (code === "invalid_tool") return "This tool or its arguments are unavailable. A different approach is needed.";
    if (step.id.startsWith("verification-")) {
      const failures: Record<string, string> = {
        model_budget: "The request budget was exhausted before verification could finish.",
        provider_timeout: "The verification model timed out.",
        provider_connection_error: "The verification model could not be reached.",
        provider_http_error: "The verification provider rejected the request with an HTTP error.",
        provider_error: "The verification provider reported an error.",
        response_truncated: "The verification output reached its token limit before finishing.",
        response_refused: "The verification model declined to return a review.",
        empty_response: "The verification model returned no review text.",
        invalid_response_structure: "The verification model returned an unsupported or malformed response structure.",
        invalid_model_response: "The verification output did not satisfy the required classification format.",
      };
      const message = typeof code === "string" && Object.prototype.hasOwnProperty.call(failures, code) ? failures[code] : "Verification could not finish.";
      return `${message} The answer has not been verified.`;
    }
    return "This step could not finish.";
  }
  if (step.id === "validate-sources") return "Checking document permissions and source versions; this does not assess answer correctness.";
  if (step.id.startsWith("retrieval-grade-")) {
    if (step.status === "running") return "Checking passage relevance and coverage of your question.";
    const report = object(step.response);
    const coverage: Record<string, string> = { sufficient: "Sufficient evidence", partial: "Partial coverage",
      insufficient: "Insufficient evidence", unavailable: "Assessment unavailable" };
    const label = typeof report.coverage === "string" ? coverage[report.coverage] : undefined;
    return label ? `${label}${typeof report.summary === "string" ? `: ${short(report.summary, 240)}` : ""}`
      : "The available evidence has not been approved.";
  }
  if (step.stage === "retrieval" || step.stage === "tool") {
    const request = object(step.request);
    const response = object(step.response);
    const parts: string[] = [];
    if (step.stage === "retrieval" && typeof request.query === "string") parts.push(`Searching: ${short(request.query)}`);
    if (typeof response.returned_count === "number") parts.push(`${response.returned_count} passages found`);
    if (response.budget_limited === true) parts.push("Showing complete passages that fit the evidence limit");
    if (Array.isArray(response.sources)) {
      const names = [...new Set(response.sources.flatMap((source: unknown) => {
        if (source && typeof source === "object" && "filename" in source && typeof source.filename === "string") return [short(source.filename, 60)];
        return [];
      }))];
      if (names.length) parts.push(`Sources: ${names.slice(0, 3).join(", ")}${names.length > 3 ? ", …" : ""}`);
    }
    return parts.join(" · ") || "Looking through project material for relevant evidence.";
  }
  if (step.id.startsWith("verification-")) {
    const match = /^(supported|partially_supported|insufficient|contradicted):\s*(.*)$/s.exec(step.response ?? "");
    const classes: Record<string, string> = { supported: "Supported", partially_supported: "Partially supported", insufficient: "Insufficient evidence", contradicted: "Contradicted" };
    if (match) return `${classes[match[1]]}: ${short(match[2], 180)}`;
    return "Comparing the answer with its sources and checking previous feedback.";
  }
  if (step.id.startsWith("revision-")) return "Revising the answer using verification feedback; it will be checked again.";
  if (step.stage === "validation") return "Checking supporting sources before displaying the answer.";
  if (step.response?.startsWith("Requested tools:")) return "Additional evidence requested; the answer is still being prepared.";
  if (step.response?.startsWith("Evidence gathering complete.")) return "Source lookup is complete. The answer will be written next.";
  return step.status === "completed" ? "Answer prepared for source checking." : "Organizing the evidence into an answer.";
}

export function AgentSteps({ steps, live = false }: { steps: AgentProgress[]; live?: boolean }) {
  if (!steps.length) return null;
  // A revision wrapper already reports the outcome of its nested model calls.
  const wrappers = new Set(steps.filter(step => /^revision-\d+$/.test(step.id)).map(step => step.id));
  const activities = steps.filter(step => {
    const nested = /^(revision-\d+)-model-/.exec(step.id);
    return !nested || !wrappers.has(nested[1]);
  });
  const visible = live ? activities.slice(-5) : activities;
  const list = <ol className="agent-steps-list">{visible.map((step) => <li key={step.id} data-status={step.status}>
    <div className="agent-step-content">
      <span>{label(step)}{live && step.status === "running" ? "..." : ""}</span>
      <p>{detail(step)}</p>
    </div>
    <small>{step.status === "completed" ? "Done" : step.status === "failed" ? "Failed" : live ? "In progress" : "Stopped"}</small>
  </li>)}</ol>;
  if (live) return <div className="agent-steps" role="status" aria-live="polite">
    <div className="chat-section-label thinking-label">Thinking</div>
    {activities.length > 5 && <p>{activities.length - 5} earlier steps · Full activity available when the answer finishes.</p>}
    {list}
  </div>;
  return <details className="agent-steps">
    <summary className="thinking-label">Thinking</summary>
    {list}
  </details>;
}
