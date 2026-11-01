import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { expect, it } from "vitest";
import { VerificationAccordion, VerificationNotice } from "../src/pages/ProjectPage/VerificationAccordion";
import type { VerificationReport } from "../src/types";

const report: VerificationReport = {
  status: "unverifiable", summary: "Cost evidence missing.", complete: false,
  completeness_explanation: "Accuracy only.", scope: "Project documents only.",
  termination_reason: "revision_limit", unresolved: ["No cost data."], actions: [], rounds: [],
  claims: [{ claim: "A improves accuracy.", classification: "supported", explanation: "Table supports it.",
    resolution: "", blocking: true, source_conflict: false,
    evidence: [{ document_id: 1, chunk_index: 0, quote: "Accuracy improved." }] }],
};

it.each([
  ["supported", "Supported"], ["partially_supported", "Partially supported"],
  ["insufficient", "Insufficient evidence"], ["contradicted", "Contradicted"],
] as const)("shows single-review classification %s without revision details", async (classification, label) => {
  render(<VerificationAccordion report={{ ...report, classification, termination_reason: "single_review" }} sources={[]} />);
  expect(screen.getByText(label)).toBeVisible();
  expect(screen.getByText(report.summary)).not.toBeVisible();
  await userEvent.click(screen.getByText("Verification"));
  expect(screen.getByText(report.summary)).toBeVisible();
  expect(screen.queryByText("Review and revision history")).not.toBeInTheDocument();
  expect(screen.queryByText("Answer support assessment")).not.toBeInTheDocument();
});

it("shows an unavailable single review without inventing a classification", () => {
  render(<VerificationAccordion report={{ ...report, classification: null, status: "unavailable" }} sources={[]} />);
  expect(screen.getByText("Review unavailable")).toBeVisible();
  expect(screen.queryByText("Insufficient evidence")).not.toBeInTheDocument();
});

it("displays the specific technical failure without implying insufficient evidence", async () => {
  const summary = "The verification model timed out. The answer has not been verified.";
  render(<VerificationAccordion report={{ ...report, classification: null, status: "unavailable",
    termination_reason: "provider_timeout", summary }} sources={[]} />);
  expect(screen.getByText("Review unavailable")).toBeVisible();
  await userEvent.click(screen.getByText("Verification"));
  expect(screen.getByText(summary)).toBeVisible();
  expect(screen.queryByText("Insufficient evidence")).not.toBeInTheDocument();
  expect(screen.queryByText("Supported")).not.toBeInTheDocument();
});

it("keeps actual answer versions and verifier reasons in collapsed history", async () => {
  const reason = "Remove the unsupported guarantee.";
  render(<VerificationAccordion report={{ ...report, classification: "supported", revision_count: 1,
    rounds: [
      { version: 1, origin_agent: "basic", answer: "Old answer", response: "", decision: { ...report, classification: "partially_supported", summary: reason } },
      { version: 2, origin_agent: "basic", answer: "New answer", response: "", decision: { ...report, classification: "supported" } },
    ] }} sources={[]} />);
  await userEvent.click(screen.getByText("Verification"));
  expect(screen.getByText("Old answer")).not.toBeVisible();
  await userEvent.click(screen.getByText("Revision history"));
  await userEvent.click(screen.getByText(/Original answer/));
  expect(screen.getByText("Old answer")).toBeVisible();
  expect(screen.getByText(reason, { exact: false })).toBeVisible();
  await userEvent.click(screen.getByText(/Revision 1/));
  expect(screen.getByText("New answer")).toBeVisible();
});

it("keeps partial support and the exact remaining issue at the revision limit", async () => {
  render(<VerificationAccordion report={{ ...report, classification: "partially_supported",
    revision_count: 3, termination_reason: "revision_limit",
    summary: "The source describes detection, but the answer still claims prevention." }} sources={[]} />);
  expect(screen.getByText("Partially supported")).toBeVisible();
  expect(screen.queryByText("Insufficient evidence")).not.toBeInTheDocument();
  await userEvent.click(screen.getByText("Verification"));
  expect(screen.getByText(/still claims prevention/)).toBeVisible();
  expect(screen.getByText("Revisions completed: 3")).toBeVisible();
  expect(screen.getByText(/Revision limit reached/)).toBeVisible();
});

it("explains when an unchanged revision was rejected", async () => {
  render(<VerificationAccordion report={{ ...report, classification: "partially_supported",
    revision_count: 0, termination_reason: "revision_not_applied" }} sources={[]} />);
  await userEvent.click(screen.getByText("Verification"));
  expect(screen.getByText(/The agent did not change the answer/)).toBeVisible();
  expect(screen.getByText("Partially supported")).toBeVisible();
});

it("shows status while collapsed and expands evidence on demand", async () => {
  const { container } = render(<VerificationAccordion report={report} sources={[
    { document_id: 1, filename: "study.md", chunk_index: 0, content: "Accuracy improved. More context.", score: null },
  ]} />);
  const panel = container.querySelector("details")!;
  expect(panel.open).toBe(false);
  expect(screen.getByText("Insufficient evidence")).toBeVisible();
  await userEvent.click(screen.getByText("Verification"));
  expect(panel.open).toBe(true);
  expect(screen.getByText("Cost evidence missing.")).toBeVisible();
  await userEvent.click(screen.getByText(/study.md/));
  expect(screen.getByText("Accuracy improved. More context.")).toBeVisible();
  await userEvent.click(screen.getByText("Verification"));
  expect(panel.open).toBe(false);
});

it("does not invent verification for legacy answers", () => {
  const { container } = render(<VerificationAccordion sources={[]} />);
  expect(container).toBeEmptyDOMElement();
});

it("distinguishes a technical verification failure from insufficient evidence", () => {
  render(<VerificationAccordion report={{ ...report, termination_reason: "invalid_model_response", evidence_sufficiency: "undetermined" }} sources={[]} />);
  expect(screen.getByText("Review unavailable")).toBeVisible();
  expect(screen.queryByText("Insufficient evidence")).not.toBeInTheDocument();
});

it("retains partial support in a passing report", async () => {
  render(<VerificationAccordion report={{ ...report, status: "pass", complete: true,
    claims: [{ ...report.claims[0], classification: "partially_supported", blocking: false }] }} sources={[]} />);
  await userEvent.click(screen.getByText("Verification"));
  expect(screen.getByText("partially supported")).toBeVisible();
  expect(screen.getByText("Supported / Partial")).toBeVisible();
  expect(screen.queryByText(/Task completeness|Verification incomplete/)).not.toBeInTheDocument();
});

it("shows the question and never labels technical history as insufficient evidence", async () => {
  render(<VerificationAccordion report={{ ...report, query: "What is a digital signature?",
    status: "unavailable", evidence_sufficiency: "undetermined", termination_reason: "invalid_model_response",
    rounds: [{ version: 1, origin_agent: "academic", answer: "Draft", response: "",
      decision: { ...report, status: "unavailable", evidence_sufficiency: "undetermined" } }],
    actions: [{ version: 1, tool: "read_answer_evidence", arguments: {}, outcome: "Returned 2 records." }],
  }} sources={[]} />);
  await userEvent.click(screen.getByText("Verification"));
  expect(screen.getByText("What is a digital signature?")).toBeVisible();
  expect(screen.queryByText(/Insufficient evidence/)).not.toBeInTheDocument();
  expect(screen.queryByText("{}")).not.toBeInTheDocument();
  expect(screen.getByText(/No arguments required/)).toBeVisible();
});


it.each([
  ["insufficient", "Insufficient evidence", "entire project"],
  ["partially_supported", "Only partly supported", "remaining issues"],
  ["contradicted", "Answer conflicts with evidence", "retained below"],
] as const)("shows %s beside the answer without opening details", (classification, title, explanation) => {
  render(<VerificationNotice report={{ ...report, classification }} />);
  expect(screen.getByRole("complementary", { name: "Answer verification status" })).toBeVisible();
  expect(screen.getByText(title)).toBeVisible();
  expect(screen.getByText(new RegExp(explanation))).toBeVisible();
});

it("keeps review outages distinct from missing evidence in the answer notice", () => {
  render(<VerificationNotice report={{ ...report, classification: null, status: "unavailable",
    termination_reason: "provider_timeout" }} />);
  expect(screen.getByText("Verification unavailable")).toBeVisible();
  expect(screen.getByText(/has not been verified/)).toBeVisible();
  expect(screen.queryByText("Insufficient evidence")).not.toBeInTheDocument();
});

it("does not turn a supported account of source conflict into an answer warning", () => {
  const { container } = render(<VerificationNotice report={{ ...report, status: "pass", classification: "supported",
    summary: "The answer faithfully reports two conflicting sources." }} />);
  expect(container).toBeEmptyDOMElement();
});

it("does not infer verification for an answer without a report", () => {
  const { container } = render(<VerificationNotice />);
  expect(container).toBeEmptyDOMElement();
});

it("keeps a failed revision's known contradiction visible", () => {
  render(<VerificationNotice report={{ ...report, classification: "contradicted", status: "failed",
    termination_reason: "revision_unavailable" }} />);
  expect(screen.getByText("Answer conflicts with evidence")).toBeVisible();
  expect(screen.queryByText("Verification unavailable")).not.toBeInTheDocument();
});

it("handles legacy provider failures consistently in the notice and details", () => {
  render(<><VerificationNotice report={{ ...report, termination_reason: "provider_timeout" }} />
    <VerificationAccordion report={{ ...report, termination_reason: "provider_timeout" }} sources={[]} /></>);
  expect(screen.getByText("Verification unavailable")).toBeVisible();
  expect(screen.getByText("Review unavailable")).toBeVisible();
  expect(screen.queryByText("Insufficient evidence")).not.toBeInTheDocument();
});
