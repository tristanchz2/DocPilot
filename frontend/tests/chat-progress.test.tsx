import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "../src/api/client";
import { ProjectPage } from "../src/pages/ProjectPage/ProjectPage";
import { AgentSteps } from "../src/pages/ProjectPage/AgentSteps";
import { makeProject, makeUser } from "./helpers";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const progress = { id: "tool-1", stage: "retrieval", tool: "search_knowledge", status: "running", request: '{"query":"what is hash"}' };
const reply = { answer: "A hash maps data.", sources: [], answer_path: "agent", model: "m", provider: "p",
  verification: { status: "unverifiable", summary: "More evidence is needed.", claims: [], complete: false,
    completeness_explanation: "Limited coverage.", unresolved: [], scope: "Project documents.",
    termination_reason: "decision", rounds: [], actions: [] } };
const encode = (event: unknown) => new TextEncoder().encode(JSON.stringify(event) + "\n");

it.each([
  ["provider_timeout", "The verification model timed out."],
  ["provider_http_error", "The verification provider rejected the request with an HTTP error."],
  ["response_truncated", "The verification output reached its token limit before finishing."],
  ["empty_response", "The verification model returned no review text."],
  ["invalid_response_structure", "The verification model returned an unsupported or malformed response structure."],
  ["invalid_model_response", "The verification output did not satisfy the required classification format."],
  ["__proto__", "Verification could not finish."],
])("explains verification failure %s without claiming a successful review", (code, message) => {
  render(<AgentSteps live steps={[
    { id: "verification-1", stage: "validation", status: "failed",
      response: JSON.stringify({ error_code: code, error: "private provider detail" }) },
    { id: "validate-sources", stage: "validation", status: "completed" },
  ]} />);
  expect(screen.getByText(`${message} The answer has not been verified.`)).toBeVisible();
  expect(screen.getByText("Checking source access and versions")).toBeVisible();
  expect(screen.getByText(/this does not assess answer correctness/)).toBeVisible();
  expect(screen.queryByText("Checking the answer")).not.toBeInTheDocument();
  expect(screen.queryByText(/private provider detail/)).not.toBeInTheDocument();
});

function response(body: ReadableStream<Uint8Array>) {
  return { ok: true, status: 200, headers: new Headers({ "content-type": "application/x-ndjson" }), body };
}

it("parses fragmented progress and returns the original answer payload", async () => {
  const bytes = encode({ type: "progress", data: progress });
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(new ReadableStream({ start(controller) {
    controller.enqueue(bytes.slice(0, 7));
    controller.enqueue(bytes.slice(7));
    controller.enqueue(encode({ type: "result", data: reply }));
    controller.close();
  } }))));
  const observed = vi.fn();
  expect(await apiRequest("/api/projects/1/chat", { method: "POST", body: "{}" }, observed)).toEqual(reply);
  expect(observed).toHaveBeenCalledWith(progress);
});

it.each(["error", "truncated"])("rejects a %s stream without claiming completion", async (kind) => {
  vi.stubGlobal("fetch", vi.fn().mockResolvedValue(response(new ReadableStream({ start(controller) {
    controller.enqueue(encode({ type: "progress", data: progress }));
    if (kind === "error") controller.enqueue(encode({ type: "error", detail: "Retrieval unavailable" }));
    controller.close();
  } }))));
  await expect(apiRequest("/api/projects/1/chat", {}, vi.fn())).rejects.toThrow(
    kind === "error" ? "Retrieval unavailable" : "before the answer completed");
});

it("shows live RAG activity before an answer and retains completed steps", async () => {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  let streamController!: ReadableStreamDefaultController<Uint8Array>;
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(url.endsWith("/chat")
    ? response(new ReadableStream({ start(controller) { streamController = controller; } }))
    : { ok: true, status: 200, json: async () => [] })));
  render(<ProjectPage user={makeUser()} project={makeProject()} onBack={() => undefined} onProjectUpdated={() => undefined} />);
  await userEvent.type(screen.getByPlaceholderText("Ask your expert team..."), "what is hash{Enter}");
  await waitFor(() => expect(streamController).toBeDefined());
  streamController.enqueue(encode({ type: "progress", data: progress }));
  expect(await screen.findByText("Finding relevant sources...")).toBeVisible();
  expect(screen.queryByText("Search query")).not.toBeInTheDocument();
  expect(screen.queryByText(reply.answer)).not.toBeInTheDocument();
  streamController.enqueue(encode({ type: "progress", data: { ...progress, status: "completed", response: "Retrieved lesson.md, Chunk #0: Hash functions map inputs to fixed-size values." } }));
  streamController.enqueue(encode({ type: "result", data: reply }));
  streamController.close();
  expect(await screen.findByText(reply.answer)).toBeInTheDocument();
  expect(screen.getByText("Thinking")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Answer" })).toBeVisible();
  expect(screen.getByText("Verification")).toBeVisible();
  const notice = screen.getByRole("complementary", { name: "Answer verification status" });
  expect(within(notice).getByText("Insufficient evidence")).toBeVisible();
  expect(screen.getByRole("region", { name: "Answer" })).toContainElement(notice);
  expect(notice.compareDocumentPosition(screen.getByText(reply.answer)) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(screen.getByText("Verification").closest("details")?.open).toBe(false);
  expect(screen.queryByText("In progress")).not.toBeInTheDocument();
  expect(screen.getByText("Thinking").closest("details")?.open).toBe(false);
  expect(screen.queryByText(/Retrieved lesson.md/)).not.toBeInTheDocument();
  await userEvent.click(screen.getByText("Thinking"));
  expect(screen.getByText("Finding relevant sources")).toBeVisible();
  expect(screen.getByText("Explore related knowledge")).toBeVisible();
});

it("shows concise stages without retrieved passages or tool payloads", async () => {
  render(<AgentSteps steps={[{ id: "tool-1", stage: "retrieval", status: "completed", tool: "search_knowledge",
    response: JSON.stringify({ sources: [{ filename: "hash.md", chunk_index: 2, score: 0.032266,
      content: "## Hash functions\n\nA **fixed-size** output.\n\n- Deterministic\n- Fast" }] }) }]} />);
  await userEvent.click(screen.getByText("Thinking"));
  expect(screen.getByText("Finding relevant sources")).toBeVisible();
  expect(screen.getByText("Sources: hash.md")).toBeVisible();
  expect(screen.queryByText("Score 0.0323")).not.toBeInTheDocument();
  expect(screen.queryByRole("heading", { name: "Hash functions" })).not.toBeInTheDocument();
});

it("distinguishes tool decisions from answers and explains evidence limits safely", () => {
  render(<AgentSteps live steps={[
    { id: "model-1", stage: "model", status: "completed", response: "Requested tools: search_knowledge" },
    { id: "model-2", stage: "model", status: "completed", response: "Evidence gathering complete. Preparing the final answer." },
    { id: "tool-2", stage: "retrieval", status: "failed",
      response: JSON.stringify({ error_code: "evidence_budget", error: "private provider payload" }) },
  ]} />);
  expect(screen.getByText("Choosing supporting material")).toBeVisible();
  expect(screen.getByText("Additional evidence requested; the answer is still being prepared.")).toBeVisible();
  expect(screen.getByText("Finishing source lookup")).toBeVisible();
  expect(screen.getByText("Source lookup is complete. The answer will be written next.")).toBeVisible();
  expect(screen.queryByText("Answer prepared for source checking.")).not.toBeInTheDocument();
  expect(screen.getByText(/The evidence limit was reached/)).toBeVisible();
  expect(screen.queryByText(/private provider payload/)).not.toBeInTheDocument();
});

it("shows one revision activity for its wrapper and nested model calls", () => {
  render(<AgentSteps live steps={[
    { id: "revision-1-model-1", stage: "model", status: "failed" },
    { id: "revision-1", stage: "validation", status: "failed" },
  ]} />);
  expect(screen.getAllByText("Improving the answer · Revision 1")).toHaveLength(1);
  expect(screen.getAllByText("Failed")).toHaveLength(1);
});

it("shows query expansion separately from answer generation", () => {
  const view = render(<AgentSteps live steps={[
    { id: "query-expansion", stage: "model", status: "running" },
  ]} />);
  expect(screen.getByText("Preparing search terms...")).toBeVisible();
  view.rerender(<AgentSteps live steps={[
    { id: "query-expansion", stage: "model", status: "completed",
      response: JSON.stringify({ outcome: "expanded", terms: ["object relational mapping"], private: "hidden prompt" }) },
  ]} />);
  expect(screen.getByText("Search terms added: object relational mapping")).toBeVisible();
  expect(screen.queryByText("Answer prepared for source checking.")).not.toBeInTheDocument();
  expect(screen.queryByText(/hidden prompt/)).not.toBeInTheDocument();
});

it.each(["fallback", "unchanged"])("shows original-question retrieval after expansion %s", (outcome) => {
  render(<AgentSteps live steps={[
    { id: "query-expansion", stage: "model", status: "completed", response: JSON.stringify({ outcome }) },
  ]} />);
  expect(screen.getByText("Using your original question for search.")).toBeVisible();
  expect(screen.queryByText("Failed")).not.toBeInTheDocument();
});

it.each([
  ["sufficient", "Sufficient evidence"], ["partial", "Partial coverage"],
  ["insufficient", "Insufficient evidence"], ["unavailable", "Assessment unavailable"],
])("shows retrieval grading %s separately from answer verification", (coverage, label) => {
  render(<AgentSteps live steps={[
    { id: "retrieval-grade-1", stage: "validation", status: "completed",
      response: JSON.stringify({ coverage, summary: "Evidence assessment.", private: "hidden passages" }) },
  ]} />);
  expect(screen.getByText("Assessing retrieved evidence")).toBeVisible();
  expect(screen.getByText(`${label}: Evidence assessment.`)).toBeVisible();
  expect(screen.queryByText(/hidden passages/)).not.toBeInTheDocument();
  expect(screen.queryByText(/Verifying answer/)).not.toBeInTheDocument();
});

it("shows selected live results, review feedback and revision number", () => {
  render(<AgentSteps live steps={[
    { id: "tool-1", stage: "retrieval", status: "completed", request: '{"query":"hash","private":"hidden prompt"}',
      response: JSON.stringify({ returned_count: 3, sources: [{ filename: "lesson.md", content: "hidden passage" }] }) },
    { id: "verification-0", stage: "validation", status: "completed", response: "partially_supported: The example needs evidence." },
    { id: "revision-1", stage: "validation", status: "running" },
  ]} />);
  expect(screen.getByText("Searching: hash · 3 passages found · Sources: lesson.md")).toBeVisible();
  expect(screen.getByText("Partially supported: The example needs evidence.")).toBeVisible();
  expect(screen.getByText("Improving the answer · Revision 1...")).toBeVisible();
  expect(screen.queryByText(/hidden/)).not.toBeInTheDocument();
});

it("limits live activity to five steps and retains all summaries after completion", async () => {
  const steps = Array.from({ length: 7 }, (_, i) => ({ id: `revision-${i + 1}`, stage: "validation" as const, status: "completed" as const }));
  const view = render(<AgentSteps live steps={steps} />);
  expect(screen.getAllByRole("listitem")).toHaveLength(5);
  expect(screen.queryByText("Improving the answer · Revision 1")).not.toBeInTheDocument();
  view.rerender(<AgentSteps steps={steps} />);
  expect(screen.getByText("Thinking").closest("details")?.open).toBe(false);
  await userEvent.click(screen.getByText("Thinking"));
  expect(screen.getAllByRole("listitem")).toHaveLength(7);
});

it("displays the final revised answer rather than the draft in progress events", async () => {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const draft = "Old draft with an unsupported guarantee.";
  const finalAnswer = "Corrected answer from the final server result.";
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(url.endsWith("/chat")
    ? response(new ReadableStream({ start(controller) {
      controller.enqueue(encode({ type: "progress", data: { ...progress, status: "completed", response: draft } }));
      controller.enqueue(encode({ type: "result", data: { ...reply, answer: finalAnswer } }));
      controller.close();
    } })) : { ok: true, status: 200, json: async () => [] })));
  render(<ProjectPage user={makeUser()} project={makeProject()} onBack={() => undefined} onProjectUpdated={() => undefined} />);
  await userEvent.type(screen.getByPlaceholderText("Ask your expert team..."), "Explain this{Enter}");
  const answer = await screen.findByRole("region", { name: "Answer" });
  expect(within(answer).getByText(finalAnswer)).toBeVisible();
  expect(within(answer).queryByText(draft)).not.toBeInTheDocument();
});

it.each([
  ["Agent tool-call budget exhausted.", false],
  ["Agent reached its reasoning-round limit. Narrow the request.", false],
  ["LLM not configured: No LLM settings found.", true],
  ["Configure the chat API key in Settings.", true],
])("shows settings only for configuration errors: %s", async (detail, showSettings) => {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve(url.endsWith("/chat")
    ? response(new ReadableStream({ start(controller) {
      controller.enqueue(encode({ type: "error", detail }));
      controller.close();
    } })) : { ok: true, status: 200, json: async () => [] })));
  render(<ProjectPage user={makeUser()} project={makeProject()} onBack={() => undefined} onProjectUpdated={() => undefined} />);
  await userEvent.type(screen.getByPlaceholderText("Ask your expert team..."), "Check contradictions{Enter}");
  expect(await screen.findByText(detail)).toBeVisible();
  const settings = screen.queryByRole("button", { name: "Configure LLM in Settings" });
  if (showSettings) expect(settings).toBeVisible();
  else expect(settings).not.toBeInTheDocument();
});

it("starts mistake review from Study once and preserves the chat draft", async () => {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  let controller!: ReadableStreamDefaultController<Uint8Array>;
  const requests: { url: string; body: string }[] = [];
  vi.stubGlobal("fetch", vi.fn((url: string, options?: RequestInit) => {
    if (url.endsWith("/chat")) {
      requests.push({ url, body: String(options?.body) });
      return Promise.resolve(response(new ReadableStream({ start(stream) { controller = stream; } })));
    }
    return Promise.resolve({ ok: true, status: 200, json: async () => [] });
  }));
  render(<ProjectPage user={makeUser()} project={makeProject()} onBack={() => undefined} onProjectUpdated={() => undefined} />);
  const review = await screen.findByRole("button", { name: "Review mistakes" });
  const input = screen.getByPlaceholderText("Ask your expert team...");
  await userEvent.type(input, "My unfinished question");
  await userEvent.click(review);
  await waitFor(() => expect(requests).toHaveLength(1));
  expect(requests[0].url).toContain("/api/projects/1/chat");
  expect(JSON.parse(requests[0].body).query).toContain("Flashcard, Quiz and Assessment mistakes");
  expect(input).toHaveValue("My unfinished question");
  expect(review).toBeDisabled();
  await userEvent.click(review);
  expect(requests).toHaveLength(1);
  controller.enqueue(encode({ type: "result", data: reply }));
  controller.close();
  expect(await screen.findByText(reply.answer)).toBeVisible();
  await waitFor(() => expect(review).toBeEnabled());
});
