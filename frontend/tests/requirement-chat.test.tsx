import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ProjectPage } from "../src/main";
import { makeProject, makeUser, mockApi } from "./helpers";

afterEach(() => vi.unstubAllGlobals());

const requirement = {
  id: 1,
  project_id: 2,
  document_id: 1,
  source: "document" as const,
  status: "active" as const,
  superseded_by: null,
  filename: "payments.md",
  code: "FR1",
  title: "Card payment",
  text: "The system shall let a customer pay an order with a credit card.",
  kind: "functional" as const,
  priority: "High",
  feature: "Checkout",
  position: 0,
  chunk_ids: [11],
  created_at: "2026-10-13T08:00:00Z",
};
const documents = [{ document_id: 1, filename: "payments.md", status: "ready", processing_stage: "completed", error_message: null, count: 1 }];

function renderRequirementProject(answer: unknown) {
  Object.defineProperty(HTMLElement.prototype, "scrollIntoView", { configurable: true, value: vi.fn() });
  const api = mockApi({
    extra: [
      { method: "GET", path: "/api/projects/2/documents", body: [] },
      { method: "GET", path: "/api/projects/2/requirements", body: { requirements: [requirement], documents } },
      { method: "GET", path: "/api/projects/2/requirements/links", body: { links: [], pending: 0, running: false, error: "" } },
      { method: "POST", path: "/api/projects/2/requirements/ask", body: answer },
    ],
  });
  render(
    <ProjectPage user={makeUser()} project={makeProject({ id: 2, title: "Specs", expert: "requirement" })} onBack={() => undefined} onProjectUpdated={() => undefined} />
  );
  return api;
}

describe("requirement chat", () => {
  it("asks the requirement expert and links the answer to the requirements it cites", async () => {
    const api = renderRequirementProject({
      answer: "Card payment is covered by [FR1].",
      answer_path: "requirements",
      sources: [],
      requirements: [{ id: 1, code: "FR1", title: "Card payment", kind: "functional", feature: "Checkout", filename: "payments.md" }],
      model: "m",
      provider: "p",
    });
    await screen.findByRole("region", { name: "payments.md" });

    await userEvent.type(screen.getByPlaceholderText("Ask your expert team..."), "How do customers pay?{Enter}");

    await waitFor(() => expect(screen.getByText("Card payment is covered by [FR1].")).toBeInTheDocument());
    const call = api.calls.find((entry) => entry.path === "/api/projects/2/requirements/ask");
    expect(call?.body).toMatchObject({ question: "How do customers pay?" });
    const refs = screen.getByRole("list", { name: "Requirements used" });
    expect(within(refs).getByRole("button", { name: "FR1 Card payment" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /sources?$/ })).not.toBeInTheDocument();

    await userEvent.click(within(refs).getByRole("button", { name: "FR1 Card payment" }));

    const panel = screen.getByRole("region", { name: "Requirements" });
    expect(within(panel).getByText("The system shall let a customer pay an order with a credit card.")).toBeInTheDocument();
  });

  it("falls back to the document chat answer with its sources", async () => {
    renderRequirementProject({
      answer: "The specification describes a payments platform.",
      answer_path: "rag",
      sources: [{ document_id: 1, filename: "payments.md", chunk_index: 0, content: "Payments platform overview", score: 0.4 }],
      requirements: [],
      model: "m",
      provider: "p",
    });
    await screen.findByRole("region", { name: "payments.md" });

    await userEvent.type(screen.getByPlaceholderText("Ask your expert team..."), "What is this about?{Enter}");

    await waitFor(() => expect(screen.getByText("The specification describes a payments platform.")).toBeInTheDocument());
    expect(screen.getByRole("button", { name: /1 source/ })).toBeInTheDocument();
    expect(screen.queryByRole("list", { name: "Requirements used" })).not.toBeInTheDocument();
  });

  it("fills the composer from a feature", async () => {
    renderRequirementProject({});
    await screen.findByRole("region", { name: "payments.md" });

    await userEvent.click(screen.getByRole("tab", { name: "Features" }));
    await userEvent.click(screen.getByRole("button", { name: /^Checkout/ }));
    await userEvent.click(screen.getByRole("button", { name: "Ask about Checkout" }));

    expect(screen.getByPlaceholderText("Ask your expert team...")).toHaveValue("What are the complete requirements for Checkout?");
  });
});
