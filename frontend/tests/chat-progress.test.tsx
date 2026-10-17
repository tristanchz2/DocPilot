import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { apiRequest } from "../src/api/client";
import { ProjectPage } from "../src/pages/ProjectPage/ProjectPage";
import { makeProject, makeUser } from "./helpers";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });
const progress = { id: "tool-1", stage: "retrieval", tool: "search_knowledge", status: "running" };
const reply = { answer: "A hash maps data.", sources: [], answer_path: "agent", model: "m", provider: "p" };
const encode = (event: unknown) => new TextEncoder().encode(JSON.stringify(event) + "\n");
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
  expect(await screen.findByText("Using RAG · search_knowledge")).toBeInTheDocument();
  expect(screen.getByText("In progress")).toBeInTheDocument();
  expect(screen.queryByText(reply.answer)).not.toBeInTheDocument();
  streamController.enqueue(encode({ type: "progress", data: { ...progress, status: "completed" } }));
  streamController.enqueue(encode({ type: "result", data: reply }));
  streamController.close();
  expect(await screen.findByText(reply.answer)).toBeInTheDocument();
  expect(screen.getByText("Agent activity · 1 steps")).toBeInTheDocument();
  expect(screen.queryByText("In progress")).not.toBeInTheDocument();
});
