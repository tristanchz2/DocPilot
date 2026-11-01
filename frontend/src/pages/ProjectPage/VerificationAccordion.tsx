import React from "react";
import type { ChatSource, VerificationReport } from "../../types";

const labels = {
  pass: "Supported", needs_revision: "Revision needed", unverifiable: "Insufficient evidence",
  disputed: "Unresolved disagreement", failed: "Verification failed", unavailable: "Review unavailable",
};

function reviewUnavailable(report: VerificationReport) {
  if (report.status === "unavailable" || report.classification === null) return true;
  if (report.classification !== undefined) return false;
  return ["invalid_model_response", "invalid_report", "model_budget", "tool_budget", "revision_unavailable",
    "provider_timeout", "provider_connection_error", "provider_http_error", "provider_error",
    "response_truncated", "response_refused", "empty_response", "invalid_response_structure"].includes(report.termination_reason)
    || (report.status === "unverifiable" && report.evidence_sufficiency === "undetermined");
}

export function VerificationNotice({ report }: { report?: VerificationReport | null }) {
  if (!report) return null;
  let title: string;
  let message: string;
  let tone = "caution";
  if (reviewUnavailable(report)) {
    title = "Verification unavailable";
    message = "This answer has not been verified. A review failure does not mean the documents lack evidence.";
    tone = "neutral";
  } else if (report.classification === "contradicted" || (report.classification === undefined && report.status === "failed")) {
    title = "Answer conflicts with evidence";
    message = "The review found claims that contradict the supplied sources. The answer is retained below; check the verification details and source passages before using it.";
    tone = "danger";
  } else if (report.classification === "partially_supported" || (report.classification === undefined &&
    (report.status === "needs_revision" || report.claims.some(claim => claim.classification === "partially_supported")))) {
    title = "Only partly supported";
    message = "Some claims still need correction or supporting evidence. Review the remaining issues before using this answer.";
  } else if (report.classification === "insufficient" || (report.classification === undefined && report.status === "unverifiable")) {
    title = "Insufficient evidence";
    message = "The retrieved passages do not establish the answer. This does not prove that the entire project has no answer; try a more specific question or provide the missing material.";
  } else if (report.classification === undefined && report.status === "disputed") {
    title = "Unresolved source disagreement";
    message = "The sources disagree. Check both accounts and any explicit replacement rule before choosing one.";
  } else {
    return null;
  }
  return <aside className={`verification-notice verification-notice-${tone}`} aria-label="Answer verification status">
    <strong>{title}</strong>
    <p>{message}</p>
  </aside>;
}

export function VerificationAccordion({ report, sources }: { report?: VerificationReport | null; sources: ChatSource[] }) {
  if (!report) return null;
  if (report.classification !== undefined) {
    const classificationLabels = {
      supported: "Supported", partially_supported: "Partially supported",
      insufficient: "Insufficient evidence", contradicted: "Contradicted",
    };
    return <details className={`chat-verification verification-${report.status}`}>
      <summary><strong>Verification</strong><span>{!reviewUnavailable(report) && report.classification
        ? classificationLabels[report.classification] : "Review unavailable"}</span></summary>
      <div className="verification-body">
        <p>{report.summary}</p>
        {Boolean(report.revision_count) && <p>Revisions completed: {report.revision_count}</p>}
        {report.termination_reason === "revision_limit" && <p>Revision limit reached. The result above describes the remaining issues.</p>}
        {report.termination_reason === "revision_budget" && <p>The revision budget was exhausted. This result applies to the last reviewed answer.</p>}
        {report.termination_reason === "revision_unavailable" && <p>The next revision could not be completed. This result applies to the last reviewed answer.</p>}
        {report.termination_reason === "revision_not_applied" && <p>The agent did not change the answer. The revision was rejected; the issues above remain unresolved.</p>}
        {report.rounds.length > 1 && <details className="verification-history">
          <summary>Revision history</summary>
          {report.rounds.map((round, index) => <details key={round.version}>
            <summary>{index === 0 ? "Original answer" : `Revision ${index}`} · {round.decision.classification
              ? classificationLabels[round.decision.classification] : "Review unavailable"}</summary>
            <p><strong>Verification reason:</strong> {round.decision.summary}</p>
            {round.response && <p className="verification-passage">{round.response}</p>}
            <p className="verification-passage">{round.answer}</p>
          </details>)}
        </details>}
      </div>
    </details>;
  }
  const technicalFailure = reviewUnavailable(report);
  const statusLabel = technicalFailure ? "Review unavailable" : report.status === "pass"
    ? (report.claims.some(c => c.classification === "partially_supported") ? "Supported / Partial" : "Supported")
    : labels[report.status];
  return <details className={`chat-verification verification-${report.status}`}>
    <summary><strong>Verification</strong><span>{statusLabel}</span></summary>
    <div className="verification-body">
      <p>{report.summary}</p>
      {report.query && <section aria-label="Verified question"><h4>Question</h4><p>{report.query}</p></section>}
      <h4>Verification scope</h4><p>{report.scope}</p>
      <h4>Answer support assessment</h4>
      {report.claims.length === 0 && <p>{report.evidence_sufficiency === "insufficient"
        ? "The query cannot be answered reliably from the available evidence. See the missing information below."
        : "No claim-level assessment is available."}</p>}
      <ol className="verification-claims">{report.claims.map((claim, index) => <li key={index}>
        <p><strong>{claim.claim}</strong></p>
        <span className="verification-tag">{claim.classification === "unsupported" ? "insufficient" : claim.classification.replaceAll("_", " ")}</span>
        {claim.source_conflict && <span className="verification-tag">Source conflict</span>}
        <p>{claim.explanation}</p>
        {claim.resolution && <p>Resolution: {claim.resolution}</p>}
        {claim.evidence.map((ref, i) => {
          const source = sources.find(s => s.document_id === ref.document_id && s.chunk_index === ref.chunk_index);
          return <details className="verification-evidence" key={i}>
            <summary>{source?.filename ?? `Document ${ref.document_id}`} · Chunk #{ref.chunk_index}</summary>
            <blockquote>{ref.quote}</blockquote>
            {source && <p className="verification-passage">{source.content}</p>}
          </details>;
        })}
      </li>)}</ol>
      <h4>Evidence checks performed</h4>
      {report.actions.length ? <ul>{report.actions.map((action, i) => <li key={i}>
        Version {action.version} · {action.tool}
        {Object.keys(action.arguments).length ? <pre>{JSON.stringify(action.arguments, null, 2)}</pre>
          : <p>No arguments required; reads evidence already collected for the question.</p>}
        <p>{action.outcome}</p>
      </li>)}</ul> : <p>No additional evidence tool calls were recorded.</p>}
      <h4>Review and revision history</h4>
      {report.rounds.map(round => <details key={round.version} className="verification-history">
        <summary>Version {round.version} · {round.origin_agent} · {round.decision.status === "unverifiable" && round.decision.evidence_sufficiency === "undetermined" ? "Review unavailable" : labels[round.decision.status]}</summary>
        <p>{round.decision.summary}</p>
        <ul>{round.decision.claims.filter(c => c.classification !== "supported" || c.source_conflict)
          .map((c, i) => <li key={i}>{c.claim}: {c.explanation} {c.resolution}</li>)}</ul>
        {round.response && <p>Agent response: {round.response}</p>}
        <details><summary>Answer at this version</summary><p className="verification-passage">{round.answer}</p></details>
      </details>)}
      <h4>Unresolved items</h4>
      {report.unresolved.length ? <ul>{report.unresolved.map((item, i) => <li key={i}>{item}</li>)}</ul> : <p>None reported.</p>}
      <p><strong>Termination:</strong> {report.termination_reason.replaceAll("_", " ")}</p>
    </div>
  </details>;
}
