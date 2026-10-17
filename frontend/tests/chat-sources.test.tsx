import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/pages/ProjectPage/ProjectPage";
import { SourcesAccordion } from "../src/pages/ProjectPage/SourcesAccordion";
import { makeProject, makeUser } from "./helpers";

const sources = [0, 1].map((chunk_index) => ({
  document_id: 7, filename: "a.md", chunk_index, content: `Evidence ${chunk_index}`, score: 0.25,
}));
const fullDocumentLabel = "Answered based on the full document.";

afterEach(() => { vi.unstubAllGlobals(); vi.restoreAllMocks(); });

it.each([
  { name: "Top-K", answer_path: "rag", full: false },
  { name: "LangGraph agent", answer_path: "agent", full: false },
  { name: "legacy response", answer_path: undefined, full: false },
  { name: "direct full document", answer_path: "fulltext_direct", full: true },
  { name: "hierarchical full document", answer_path: "fulltext_hierarchical", full: true },
  { name: "clarification", answer_path: null, full: false, empty: true },
  { name: "budget refusal", answer_path: null, full: false, empty: true },
  { name: "failure", answer_path: undefined, full: false, error: true },
])("renders sources correctly for $name", async ({ answer_path, full, empty, error }) => {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  vi.stubGlobal("fetch", vi.fn((url: string) => Promise.resolve({
    ok: !(url.endsWith("/chat") && error), status: error && url.endsWith("/chat") ? 400 : 200,
    json: async () => url.endsWith("/chat")
      ? error ? { detail: "Generation failed" } : {
        // Identical question/answer text for all paths ensures display uses metadata.
        answer: "Reply text", sources: empty ? [] : sources, model: "mock", provider: "mock",
        ...(answer_path === undefined ? {} : { answer_path }),
      } : [],
  })));
  render(<ProjectPage user={makeUser()} project={makeProject()} onBack={() => undefined} onProjectUpdated={() => undefined} />);
  await userEvent.type(screen.getByPlaceholderText("Ask your expert team..."), "Summarize a.md{Enter}");
  await waitFor(() => expect(screen.getByText(error ? "Generation failed" : "Reply text")).toBeInTheDocument());
  if (full) {
    expect(screen.getByText(fullDocumentLabel)).toBeInTheDocument();
  } else {
    expect(screen.queryByText(fullDocumentLabel)).not.toBeInTheDocument();
  }
  if (empty || error) {
    expect(screen.queryByRole("button", { name: /sources?$/ })).not.toBeInTheDocument();
  } else {
    const toggle = screen.getByRole("button", { name: /2 sources/ });
    expect(screen.queryByText("Evidence 0")).not.toBeInTheDocument();
    await userEvent.click(toggle);
    expect(screen.getByText("Evidence 0")).toBeInTheDocument();
    expect(screen.getByText("Evidence 1")).toBeInTheDocument();
    expect(screen.getAllByText("a.md")).toHaveLength(2);
    await userEvent.click(toggle);
    expect(screen.queryByText("Evidence 0")).not.toBeInTheDocument();
  }
});

it("distinguishes retrieval scores from unscored evidence", async () => {
  render(<SourcesAccordion sources={[
    { ...sources[0], score: 0.0164 }, { ...sources[1], score: null },
  ]} answerPath="agent" />);
  await userEvent.click(screen.getByRole("button", { name: /2 sources/ }));
  expect(screen.getByText("Chunk #0 · retrieval score 0.0164")).toBeInTheDocument();
  expect(screen.getByText("Chunk #1 · not retrieval-scored")).toBeInTheDocument();
});
